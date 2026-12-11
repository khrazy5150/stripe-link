import os
import time

from stripe_link.common import (
    error_response,
    json_response,
    parse_json_body,
    resolve_stripe_mode,
    tenant_id_from_event,
)
from stripe_link.domain.documents import DocumentValidationError, validate_shipping_config
from stripe_link.domain import fulfilment as fulfilment_rules
from stripe_link.domain import label_purchase
from stripe_link.domain.fulfilment import PAYMENT_NOT_CONFIRMED, order_fulfilment_state, product_index
from stripe_link.domain.receipting.model import is_confirmed_order
from stripe_link.domain.handover import handover_groups
from stripe_link.domain.rate_policy import select_rate
from stripe_link.domain.returns import RETURN_STATES, return_deadline, return_label_expired
from stripe_link.domain.sites import is_site_id
from stripe_link.domain.shipping import (
    SITE_OVERRIDABLE,
    SITE_OVERRIDABLE_FLAGS,
    config_for_site,
    ShipmentError,
    build_shipment,
    dimensions_consequence,
    external_fallback_missing,
    label_readiness,
    mark_failed,
    mark_purchased,
    packable_items,
    external_fallback_gaps,
    product_readiness,
    return_address,
    unmeasured_products,
    shipment_id_for,
    tenant_boxes,
)
from stripe_link.domain.shipping_packing import box_shortfall, pack
from stripe_link.domain.shipping_rating import rate_parcels
from stripe_link.domain.opportunities import STAGE_CHECKOUT, stage_opportunities
from stripe_link.domain.carriers import carrier_options
from stripe_link.domain.shipping_providers import ProviderError, ProviderOutcomeUnknown, provider_for
from stripe_link.domain.tracking import register as register_tracking
from stripe_link.shippo_tracking import platform_tracker
from stripe_link.kms_secrets import KmsSecretCipher, is_encrypted_secret_ref
from stripe_link.domain.fulfilment_groups import group_parcels
from stripe_link.domain.shipment_notice import notify_buyer, revision_for
from stripe_link.domain.shipping import sender_address
from stripe_link.domain.shipping_promise import revised_sentence
from stripe_link.repositories.documents import (
    RepositoryError,
    offers_repository,
    orders_repository,
    products_repository,
    refund_requests_repository,
    shipments_repository,
    shipping_config_repository,
    user_profiles_repository,
)


REDACTED_SECRET = "********"
# Provider api_key_ref values that are already stored references, not a freshly-typed key.
KNOWN_SECRET_REF_PREFIXES = ("kms:v1:", "kms://", "secretsmanager://")
# Encryption context values binding a provider key ciphertext to this document/field.
SECRET_MODE = "shipping"


class ProviderKeyModeError(ValueError):
    """A carrier key whose own prefix contradicts the mode it is being saved under."""

SECRET_FIELD = "provider.api_key_ref"


def _action(event) -> str:
    """The trailing path segment: /shipping, /shipping/test, /shipping/rates."""
    path = str((event or {}).get("resource") or (event or {}).get("path") or "")
    return path.rstrip("/").rsplit("/", 1)[-1].lower()


def handler(event, context, repository=None, secret_cipher=None, products_repo=None, orders_repo=None,
            shipments_repo=None, user_profiles_repo=None, mailer_send=None,
            refund_requests_repo=None, offers_repo=None, now_fn=lambda: int(time.time())):
    repository = repository or shipping_config_repository()
    secret_cipher = secret_cipher or KmsSecretCipher()
    method = (event or {}).get("httpMethod", "").upper()
    if method == "OPTIONS":
        return json_response({})
    # /shipping/test BEFORE the save branch: it is a POST too, and a save would try to validate a body
    # that a connection test does not send.
    path = str((event or {}).get("path") or (event or {}).get("resource") or "")
    if method == "POST" and path.rstrip("/").endswith("/test"):
        return test_shipping_connection(event, repository, secret_cipher)
    if _action(event) in {"pickups", "manifests"} and method == "POST":
        return handover(event, repository, secret_cipher, _action(event),
                        shipments_repo=shipments_repo, now_fn=now_fn)
    if _action(event) == "return-labels" and method == "POST":
        return buy_return_label(event, repository, secret_cipher, orders_repo=orders_repo,
                                shipments_repo=shipments_repo, refund_requests_repo=refund_requests_repo,
                                now_fn=now_fn)
    if _action(event) == "labels" and method == "POST":
        return buy_label(event, repository, secret_cipher, products_repo=products_repo,
                         orders_repo=orders_repo, shipments_repo=shipments_repo,
                         user_profiles_repo=user_profiles_repo, mailer_send=mailer_send, now_fn=now_fn)
    if _action(event) == "rate-preview" and method == "POST":
        # TWO questions on ONE route, split by the body. They belong apart -- "what do carriers charge for
        # this parcel" and "what should this bump's surcharge be" have different inputs and different
        # shapes -- but a route of its own cannot be had: adding one took the transformed stack over
        # CloudFormation's hard 1,000,000-byte SAM limit, measured 2026-10-05. Until the template is
        # slimmed (derived table names, collapsed IAM), new endpoints have to ride existing routes.
        if parse_json_body(event).get("bump_postage_for"):
            return suggest_bump_postage(event, repository, secret_cipher, products_repo=products_repo,
                                        offers_repo=offers_repo)
        return preview_rates(event, repository, secret_cipher, products_repo=products_repo,
                             offers_repo=offers_repo)
    if _action(event) == "carriers" and method == "GET":
        return list_carriers(event, repository, secret_cipher)
    if _action(event) == "parcel-templates" and method == "GET":
        return list_parcel_templates(event, repository, secret_cipher)
    if _action(event) == "pack-preview" and method == "POST":
        return pack_preview(event, repository)
    if _action(event) == "measure" and method == "POST":
        return measure_products(event, repository, products_repo=products_repo)
    if _action(event) == "rates" and method == "POST":
        return quote_rates(event, repository, secret_cipher, products_repo=products_repo,
                           orders_repo=orders_repo, shipments_repo=shipments_repo, now_fn=now_fn)
    if method in {"POST", "PUT"}:
        return save_shipping_config(event, repository, secret_cipher, products_repo)
    if method == "GET":
        tenant_id = tenant_id_from_event(event)
        if not tenant_id:
            return error_response("tenant_id is required.", code="missing_tenant")
        config = config_for_mode(repository, tenant_id, event, secret_cipher)
        if not config:
            return error_response("Shipping config not found.", status_code=404, code="not_found")
        return json_response({
            "shipping_config": redact_shipping_config(config),
            "readiness": label_readiness(config, stripe_mode=resolve_stripe_mode(event)),
            # Separate from `readiness` on purpose: that one is about THIS document and blocks labels,
            # while this is about the catalogue and costs money without blocking anything.
            "product_readiness": catalogue_readiness(
                tenant_id, products_repo, resolve_stripe_mode(event)),
            # What an UNMEASURED product costs this tenant, given the zones they actually configured --
            # so the product form can say something true rather than one sentence that fits every case
            # (plans/SHIPPING_BEYOND_THE_FIRST_SALE.md P0b).
            "dimensions_consequence": dimensions_consequence(config),
            # For the product editor: which zones would refuse a product the moment it is switched to
            # "managed externally" (plans/SHIPPING_MANAGEMENT.md Stage 5).
            "external_fallback_missing": external_fallback_missing(config),
            # The same gap `product_readiness` states in prose, in a shape a screen can EDIT. The warning
            # becomes the fix (plans/SHIPPING_BEYOND_THE_FIRST_SALE.md P0d).
            "unmeasured_products": _unmeasured_catalogue(tenant_id, products_repo,
                                                         resolve_stripe_mode(event)),
            # Zones that cannot price a product shipped outside Junior Bay. Empty unless the tenant HAS
            # such a product (plans/SHIPPING_MANAGEMENT.md §4.5).
            "external_fallback_gaps": _external_fallback_gaps(
                tenant_id, config, products_repo, resolve_stripe_mode(event)),
        })
    return error_response(f"Unsupported method '{method}'.", status_code=405, code="method_not_allowed")


def _unmeasured_catalogue(tenant_id: str, products_repo=None, mode: str = "test") -> list[dict]:
    """`unmeasured_products` over the tenant's catalogue. Best-effort, like its prose sibling."""
    try:
        repo = products_repo or (products_repository(mode=mode) if os.environ.get("PRODUCTS_TABLE") else None)
        return unmeasured_products(repo.list_for_tenant(tenant_id)) if repo else []
    except Exception:  # noqa: BLE001 - advice must never cost the tenant their save
        return []


def _external_fallback_gaps(tenant_id: str, config, products_repo=None, mode: str = "test",
                            notifications_repo=None) -> list[dict]:
    """`external_fallback_gaps` over the tenant's catalogue. Best-effort, like its siblings.

    And the place the "an additional offer could not be sold" notice is WITHDRAWN: it was written because
    this gap turned a buyer away (`handlers.upsell`), so the moment this reads the catalogue and finds no
    gap, the notice has nothing left to say. Only on a read that SUCCEEDED -- a catalogue that would not
    answer is not a catalogue with no gaps, and a failed read must never become a delete.
    """
    try:
        repo = products_repo or (products_repository(mode=mode) if os.environ.get("PRODUCTS_TABLE") else None)
        if not repo:
            return []
        gaps = external_fallback_gaps(repo.list_for_tenant(tenant_id), config)
    except Exception:  # noqa: BLE001 - advice must never cost the tenant their save
        return []
    if not gaps:
        try:
            from stripe_link.domain.follow_on_shipping import NOTICE_ID
            from stripe_link.repositories.documents import notifications_repository

            notices = notifications_repo or (notifications_repository(mode=mode)
                                             if os.environ.get("NOTIFICATIONS_TABLE") else None)
            if notices is not None:
                notices.delete(tenant_id, NOTICE_ID)
        except Exception as exc:  # noqa: BLE001 - a notice that lingers is better than a save that fails
            print(f"[shipping] follow-on notice not withdrawn: {type(exc).__name__}: {exc}")
    return gaps


def catalogue_readiness(tenant_id: str, products_repo=None, mode: str = "test") -> list[str]:
    """What the PRODUCTS still need before an order can be packed into one box.

    Best-effort and never raises: this is advice on a settings screen, and a products table that will not
    read is not a reason to fail the shipping config the tenant came here to save. An empty list on
    failure under-reports, which is the right direction for a hint -- the packer itself still falls back
    to one parcel per item, so nothing is silently mis-shipped by the advice going missing.
    """
    try:
        repo = products_repo or (products_repository(mode=mode) if os.environ.get("PRODUCTS_TABLE") else None)
        if repo is None:
            return []
        return product_readiness(repo.list_for_tenant(tenant_id))
    except Exception:  # noqa: BLE001 - a hint must never cost the tenant their save
        return []


def save_site_override(event, repository, products_repo=None):
    """Save (or clear) ONE Site's shipping overrides (plans/SHIPPING_PER_SITE.md §S4).

    Rides `POST /shipping`, split by the body, because this handler's own note says so: adding a route
    took the transformed stack over CloudFormation's 1,000,000-byte limit once already, so "new endpoints
    have to ride existing routes".

    **Read to VALIDATE, write TARGETED.** The override is shape-checked against the stored document --
    zones need the account's boxes to validate against -- but the write touches only `sites.<site_id>`.
    Validating against a read that is a moment old can only mean validating against slightly older boxes;
    SAVING from one would mean restoring every other Site's override as it looked a moment ago.

    An empty override REMOVES the Site's entry, which is how a tenant goes back to inheriting.
    """
    body = parse_json_body(event)
    tenant_id = tenant_id_from_event(event) or str(body.get("tenant_id") or "").strip()
    site_id = str(body.get("site_id") or "").strip()
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    if not is_site_id(site_id):
        return error_response("A site_id is required.", code="missing_site")

    config = repository.get(tenant_id)
    if not config:
        return error_response(
            "Set up shipping for your account before overriding it for one site.",
            status_code=404, code="not_found")

    raw = body.get("site_override") if isinstance(body.get("site_override"), dict) else {}
    # Only the fields a Site may state, and only the ones it actually stated. A key present but empty is
    # "inherit", exactly as `config_for_site` reads it, so the stored shape and the resolver agree.
    override = {field: raw[field] for field in SITE_OVERRIDABLE if raw.get(field)}
    # A FLAG is kept when it is an actual boolean, `False` included: "this shop ships even though the
    # account turned shipping off" is a decision, and the truthiness filter above would drop it (§S5).
    override.update({flag: raw[flag] for flag in SITE_OVERRIDABLE_FLAGS
                     if isinstance(raw.get(flag), bool)})
    try:
        # Validated as part of the WHOLE document, so an override cannot store a shape the account could
        # not -- the override must never be the softer path.
        validate_shipping_config({**config, "sites": {**(config.get("sites") or {}),
                                                      site_id: override}})
    except (DocumentValidationError, ValueError) as exc:
        return error_response(str(exc), code="invalid_shipping_config")

    try:
        if not repository.set_nested(tenant_id, "sites", site_id, override or None,
                                     container_exists=isinstance(config.get("sites"), dict)):
            return error_response("Shipping config not found.", status_code=404, code="not_found")
    except RepositoryError as exc:
        return error_response(str(exc), code="invalid_shipping_config")

    resolved = config_for_site({**config, "sites": {**(config.get("sites") or {}), site_id: override}},
                               site_id)
    return json_response({
        "site_id": site_id,
        "site_override": override,
        # The RESOLVED view, so the screen shows what this Site will actually ship with rather than
        # re-deriving inheritance in JavaScript and disagreeing with the server about it.
        "resolved": redact_shipping_config(resolved),
        "inherited": sorted(set(SITE_OVERRIDABLE) - set(override)),
    }, status_code=201)


def save_shipping_config(event, repository, secret_cipher, products_repo=None):
    # A per-Site override is a different write with a different safety rule -- targeted, so two shipping
    # screens cannot overwrite each other's Sites. Split on the body, not a route (see above).
    if str(parse_json_body(event).get("site_id") or "").strip():
        return save_site_override(event, repository, products_repo)
    try:
        document = parse_json_body(event)
        tenant_id = str(document.get("tenant_id") or "").strip()
        existing = repository.get(tenant_id) if tenant_id else None
        # THE MODE THE DASHBOARD IS IN. A save writes only that mode's carrier key, so flipping to test
        # and pasting a test key can no longer destroy a live one (domain/shipping_keys.py).
        document = prepare_provider_secret(document, existing, secret_cipher,
                                           stripe_mode=resolve_stripe_mode(event))
        document = record_shipping_opt_out(document, existing)
        document = drop_retired_fields(document)
        validate_shipping_config(document)
        saved = repository.put(document)
        # Readiness travels with every response so the screen never has to compute it from unsaved form
        # state -- which is how it came to say "Ready to buy labels" about boxes a failed save had dropped.
        return json_response({
            "shipping_config": redact_shipping_config(saved),
            "readiness": label_readiness(saved, stripe_mode=resolve_stripe_mode(event)),
            "product_readiness": catalogue_readiness(
                tenant_id, products_repo, resolve_stripe_mode(event)),
            "dimensions_consequence": dimensions_consequence(saved),
            "external_fallback_gaps": _external_fallback_gaps(
                tenant_id, saved, products_repo, resolve_stripe_mode(event)),
        }, status_code=201)
    except ProviderKeyModeError as exc:
        # Its own code so the screen can point at the mode toggle rather than the key field: the key is
        # probably fine, it is the window it was pasted into that is wrong.
        return error_response(str(exc), code="provider_key_mode_mismatch")
    except (DocumentValidationError, ValueError, RepositoryError) as exc:
        return error_response(str(exc), code="invalid_shipping_config")




# Controls that were saved, displayed, and read by NOTHING. Audited out 2026-10-11, after three of them
# turned up one screenshot at a time on the Shipping screen.
#
#   test_mode  -- claimed to select "the provider's test environment". Shippo has one base URL and
#                 decides from the key's own prefix, so there was no environment to select. Replaced by
#                 per-mode keys (domain/shipping_keys.py).
#   auto_fulfill_after_label_purchase -- claimed to make fulfilment optional. It is not: fulfilment is
#                 DERIVED from the shipment, and `fulfilment_overdue.SHIPPED_STATUSES` counts
#                 "purchased" as shipped. Unticked, it told a tenant the opposite of what happens.
#
# Dropped on save rather than migrated, so stored documents heal the next time a tenant touches the
# screen and nothing has to be run against the tables.
RETIRED_FIELDS = ("test_mode", "auto_fulfill_after_label_purchase")


def drop_retired_fields(document):
    for field in RETIRED_FIELDS:
        document.pop(field, None)
    return document


def record_shipping_opt_out(document, existing):
    """Remember that the tenant turned shipping OFF, so a later connection test does not turn it back on.

    Only a TRANSITION from on to off counts. A config that has always been off has never been decided
    about -- the checkbox gated nothing until 2026-10-11, so every existing config carries `false` by
    accident -- and treating that as a choice would freeze shipping off for everyone the moment this
    shipped.

    Ticking it back clears the opt-out, which is what makes the switch a switch rather than a trapdoor.
    """
    was_on = bool((existing or {}).get("enabled"))
    now_on = bool((document or {}).get("enabled"))
    if now_on:
        document.pop("enabled_opt_out", None)
    elif was_on:
        document["enabled_opt_out"] = True
    elif (existing or {}).get("enabled_opt_out"):
        document["enabled_opt_out"] = True
    return document


def _looks_like_secret_ref(value: str) -> bool:
    return is_encrypted_secret_ref(value) or value.startswith(KNOWN_SECRET_REF_PREFIXES)


def prepare_provider_secret(document, existing, secret_cipher, stripe_mode="test"):
    """Encrypt a newly-entered provider API key, or preserve/clear the stored one.

    The provider key is saved as a unit with its provider name: an unchanged key is
    preserved only while the provider is unchanged; selecting a different provider without
    entering a new key clears the old key so a key never lingers on the wrong provider.
    """
    provider = dict(document.get("provider") or {})
    existing_provider = dict((existing or {}).get("provider") or {})
    tenant_id = str(document.get("tenant_id") or "").strip()

    from stripe_link.domain import shipping_keys

    submitted = str(provider.get("api_key_ref") or "").strip()
    new_name = provider.get("name")
    old_name = existing_provider.get("name")
    mode = shipping_keys.normalize_mode(stripe_mode)

    # PER MODE. A save only ever touches the slot for the mode being saved, which is the whole fix: a
    # tenant who has shipped live for months and tries test mode must not lose the credential their real
    # shipping depends on (author, 2026-10-11). The other slot is carried across untouched.
    existing_slot = shipping_keys.key_slot(existing_provider, mode)
    # CARRY THE OTHER MODE'S KEY ACROSS, which is the entire purpose of this change and which the first
    # version of it did not do. The dashboard submits the whole config and its `provider` has no `keys`
    # map -- it never sees other modes' secrets, and should not -- so building the map from the SUBMITTED
    # provider silently dropped whichever mode was not being saved. That is precisely the tragedy this
    # was written to prevent: a tenant live for months pastes a test key and loses their live one.
    provider["keys"] = dict(existing_provider.get("keys") or {})
    slot = {}

    if submitted and submitted != REDACTED_SECRET and not _looks_like_secret_ref(submitted):
        # REFUSED when the key's own prefix contradicts the mode. Shippo and EasyPost both say which
        # environment a key is for, so a mismatch is catchable now rather than when a real label is
        # bought in a window marked TEST.
        mismatch = shipping_keys.key_mismatch(new_name, submitted, mode)
        if mismatch:
            raise ProviderKeyModeError(mismatch)
        slot = {
            "api_key_ref": secret_cipher.encrypt(
                submitted, tenant_id=tenant_id, mode=SECRET_MODE, field=SECRET_FIELD),
            "connection_status": "untested",
        }
    elif submitted and _looks_like_secret_ref(submitted):
        # An already-stored reference (a seeded fixture, or a re-save). Its status comes from what is
        # already known about that key -- the submitted document first, because seeding is the only way
        # a config arrives pre-connected, then the existing slot. Resetting it to "untested" here would
        # tell a seeded tenant to test a connection that was never theirs to test.
        slot = {"api_key_ref": submitted,
                "connection_status": (provider.get("connection_status")
                                      or existing_slot.get("connection_status") or "untested")}
    elif existing_slot.get("api_key_ref") and new_name == old_name:
        # No new key and the same provider: keep this mode's key and what we knew about it.
        slot = dict(existing_slot)
    elif new_name == old_name and shipping_keys.legacy_ref(existing_provider):
        # A pre-split config being re-saved. The legacy key is left where it is rather than copied into
        # a slot: only a decrypt can say which mode it belongs to, and `provider_credentials` does that
        # on read, where the plaintext is already in hand.
        slot = {}
    else:
        slot = {}

    provider = shipping_keys.with_key_slot(provider, mode, slot)
    provider.pop("api_key_ref", None)
    if old_name and new_name != old_name:
        # The provider CHANGED: no key from the old one may linger, in either mode. Guarded on
        # `old_name` because a FIRST save has none -- without that, `None != "shippo"` is true and the
        # slot written three lines earlier is wiped on the way out.
        provider["keys"] = {}
        provider.pop("api_key_ref", None)
    # The status shown is this mode's status, so a tenant is never told "Connected" about a key the mode
    # they are looking at does not have.
    provider["connection_status"] = (slot.get("connection_status")
                                     if slot else ("not_configured" if old_name and new_name != old_name
                                                   else provider.get("connection_status") or "not_configured"))
    if slot.get("last_tested_at") is not None:
        provider["last_tested_at"] = slot["last_tested_at"]
    else:
        provider.pop("last_tested_at", None)

    document["provider"] = provider
    return document



def provider_credentials(config, tenant_id, mode, secret_cipher):
    """`(provider_name, api_key, error)` for ONE Stripe mode. `error` is a message or `""`.

    The single place the carrier key is resolved. There were six copies of
    `provider_config.get("api_key_ref")` + decrypt, which is exactly why there was nowhere to put the
    mode: adding it in one of six places would have been worse than not adding it at all
    (plans/SHIPPING_PROVIDERS.md, and domain/shipping_keys.py for why the split exists).

    Falls back to a pre-split config's single key ONLY when that key's own prefix says it belongs to the
    mode being asked for. A live key therefore stays invisible in test mode, which is the entire point;
    an unrecognisable prefix is adopted by neither, because the safe answer to "which mode is this?" is
    to ask rather than assume.
    """
    from stripe_link.domain import shipping_keys

    provider_config = dict((config or {}).get("provider") or {})
    name = str(provider_config.get("name") or "")
    mode = shipping_keys.normalize_mode(mode)
    if not name:
        return "", "", "Connect a shipping provider first."
    if name == "mock":
        return name, "", ""

    slot = shipping_keys.key_slot(provider_config, mode)
    ref = str(slot.get("api_key_ref") or "")
    if ref:
        try:
            return name, secret_cipher.decrypt(ref, tenant_id=tenant_id, mode=SECRET_MODE,
                                               field=SECRET_FIELD), ""
        except Exception as exc:  # noqa: BLE001 - an unreadable key is an answer, never a 500
            return name, "", f"Could not read the saved {mode} key: {type(exc).__name__}"

    legacy = shipping_keys.legacy_ref(provider_config)
    if legacy:
        try:
            plaintext = secret_cipher.decrypt(legacy, tenant_id=tenant_id, mode=SECRET_MODE,
                                              field=SECRET_FIELD)
        except Exception as exc:  # noqa: BLE001
            return name, "", f"Could not read the saved key: {type(exc).__name__}"
        if shipping_keys.adopt_legacy(provider_config, mode, plaintext):
            return name, plaintext, ""
        found = shipping_keys.mode_of_key(name, plaintext)
        if found:
            return name, "", (f"Your saved key is a {found} key and this is {mode} mode. "
                              f"Add a {mode} key on the Shipping screen.")
        return name, "", f"Add a {mode} key on the Shipping screen."
    return name, "", f"Add a {mode} key on the Shipping screen."



def config_for_mode(repository, tenant_id, event, secret_cipher):
    """The tenant's shipping config with the carrier key resolved FOR THIS REQUEST'S MODE.

    **The one seam.** Twelve places decrypt `provider.api_key_ref`, each with its own error handling, so
    adding the mode to each would have been twelve chances to miss one -- and the one missed would be a
    live label bought in a window marked TEST. Resolving at the single point the config is LOADED makes
    every downstream reader mode-correct without touching any of them.

    The returned document carries a flat `api_key_ref` for exactly that reason: it is the shape all
    twelve already read. It is never written back.

    A pre-split config is decrypted here to classify it by prefix, which means a legacy tenant pays two
    decrypts until their next save migrates the key into a slot. One extra KMS call on an un-migrated
    config is a cheap price for not guessing which environment their only key belongs to.
    """
    from stripe_link.domain import shipping_keys

    # The RAW read, then the DOMAIN resolver -- which is shared with handlers/checkout.py and
    # handlers/orders.py, because this module was never the only place a carrier key is opened.
    config = repository.get(tenant_id)
    if not config:
        return config
    return shipping_keys.resolve_for_mode(
        config, tenant_id, resolve_stripe_mode(event), secret_cipher)


def redact_shipping_config(config):
    """The config as the browser may see it: every stored key reference replaced.

    **Both shapes.** The per-mode slots were added without this and the refs went straight out in the
    response -- the flat field was redacted and the thing that replaced it was not. A KMS reference is
    not a usable key, but it has been treated as a secret since this module was written and the moment
    to stop is not a refactor nobody flagged.

    The dashboard also needs to know WHICH modes have a key, so it can say "live configured, test not"
    rather than leaving a tenant to discover it at the rate screen. `has_key` carries that without
    carrying the reference.
    """
    if not config:
        return config
    redacted = dict(config)
    provider = dict(redacted.get("provider") or {})
    if provider.get("api_key_ref"):
        provider["api_key_ref"] = REDACTED_SECRET
    keys = {}
    for mode, slot in (provider.get("keys") or {}).items():
        slot = dict(slot or {})
        if slot.get("api_key_ref"):
            slot["api_key_ref"] = REDACTED_SECRET
            slot["has_key"] = True
        keys[mode] = slot
    if keys:
        provider["keys"] = keys
    redacted["provider"] = provider
    return redacted


def test_shipping_connection(event, repository, secret_cipher, now_fn=lambda: int(time.time())):
    """Prove the saved key actually works, and record the answer on the config.

    `connection_status` has existed since the schema was written and could only ever say "untested": nothing
    tested it, and there was no endpoint to. The dashboard has been displaying a field that nothing could
    advance.

    The key is decrypted here and never leaves: it is not returned, not logged, and not put in an error.
    A provider's own error text is passed through because it is how a tenant learns what is wrong -- and
    the adapters build those messages from the response BODY, never from the request, whose headers carry
    the key.
    """
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    config = config_for_mode(repository, tenant_id, event, secret_cipher)
    if not config:
        return error_response("Shipping config not found.", status_code=404, code="not_found")

    provider_config = dict(config.get("provider") or {})
    name = str(provider_config.get("name") or "")
    secret_ref = str(provider_config.get("api_key_ref") or "")
    if not secret_ref and name != "mock":
        return error_response("Save a provider API key before testing the connection.",
                              code="missing_api_key")
    try:
        api_key = secret_cipher.decrypt(
            secret_ref, tenant_id=tenant_id, mode=SECRET_MODE, field=SECRET_FIELD,
        ) if secret_ref else ""
        result = provider_for(name, api_key).test_connection()
        status, message, carriers = "connected", str(result.get("message") or "Connected."), result.get("carriers") or []
    except ProviderError as exc:
        status, message, carriers = "failed", str(exc), []
    except Exception as exc:  # noqa: BLE001 - a failed test is an ANSWER, never a 500
        status, message, carriers = "failed", f"Could not test the connection: {type(exc).__name__}", []

    # WRITE INTO THE SLOT, AND WRITE TO THE RAW DOCUMENT.
    #
    # `config` here came from `config_for_mode`, which FLATTENS the resolved key onto
    # `provider.api_key_ref` so the twelve readers can stay as they are. That shape is for reading only.
    # Writing it back did two things, both found on live data within minutes of shipping: it
    # re-introduced the flat field the split exists to remove, and it recorded the result at provider
    # level where the OTHER mode reads it -- so testing live left both slots saying "untested" and the
    # dashboard asked for a key that was sitting right there.
    from stripe_link.domain import shipping_keys

    mode = shipping_keys.normalize_mode(resolve_stripe_mode(event))
    raw = repository.get(tenant_id) or {}
    raw_provider = dict(raw.get("provider") or {})
    slot = shipping_keys.key_slot(raw_provider, mode)
    if not slot.get("api_key_ref") and shipping_keys.legacy_ref(raw_provider):
        # A pre-split key, proven to work for THIS mode: migrate it into its slot now, which is the
        # cheapest moment to do it and the last one where the plaintext is in hand.
        slot = {"api_key_ref": shipping_keys.legacy_ref(raw_provider)}
        if shipping_keys.mode_of_key(name, api_key) == mode:
            raw_provider.pop("api_key_ref", None)
    slot = {**slot, "connection_status": status, "last_tested_at": now_fn()}
    raw_provider = shipping_keys.with_key_slot(raw_provider, mode, slot)
    # Once BOTH modes have their own key the pre-split field has no reader left, and a stale secret
    # reference sitting in a field that a cleared slot would fall back to is worth retiring on sight.
    if all(shipping_keys.key_slot(raw_provider, m).get("api_key_ref") for m in shipping_keys.MODES):
        raw_provider.pop("api_key_ref", None)
    # Kept at provider level too: it is what the current mode's screen reads, and `label_readiness`
    # still asks the provider rather than the slot.
    raw_provider["connection_status"] = status
    raw_provider["last_tested_at"] = now_fn()
    updated = {**raw, "provider": raw_provider}
    # AUTO-ENABLE on a proven key. A tenant who has connected a carrier wants to ship; making them find
    # a second checkbox to say so is a step that exists only because the software could not infer it.
    # Skipped when they have deliberately turned it off -- that choice outranks the inference, and
    # ticking it back is what clears it.
    from stripe_link.domain.shipping import shipping_opted_out

    if status == "connected" and not shipping_opted_out(updated):
        updated["enabled"] = True
    saved = repository.put(updated)
    return json_response({
        "shipping_config": redact_shipping_config(saved),
        "connection": {"status": status, "message": message, "carriers": carriers},
        "readiness": label_readiness(saved, stripe_mode=resolve_stripe_mode(event)),
    }, status_code=200 if status == "connected" else 502)


# Real, public addresses used purely as a RATING SAMPLE. A carrier will not quote a postcode that does not
# exist, and -- found by calling the live API -- Shippo refuses outright when the origin and destination are
# identical ("From and To Addresses are identical"), which is what defaulting to the tenant's own ship-from
# produced. So the sample is a genuine metro address in the tenant's own country, far enough from anywhere to
# be a representative domestic rate. The tenant can type their own instead.
SAMPLE_DESTINATIONS = {
    "US": [
        {"name": "Sample", "street1": "350 5th Ave", "city": "New York", "state": "NY",
         "postal_code": "10001", "country": "US"},
        {"name": "Sample", "street1": "1 Dr Carlton B Goodlett Pl", "city": "San Francisco", "state": "CA",
         "postal_code": "94102", "country": "US"},
    ],
    "CA": [
        {"name": "Sample", "street1": "290 Bremner Blvd", "city": "Toronto", "state": "ON",
         "postal_code": "M5V 3L9", "country": "CA"},
        {"name": "Sample", "street1": "1055 Canada Pl", "city": "Vancouver", "state": "BC",
         "postal_code": "V6C 0C3", "country": "CA"},
    ],
    "GB": [
        {"name": "Sample", "street1": "10 Downing St", "city": "London", "state": "",
         "postal_code": "SW1A 2AA", "country": "GB"},
        {"name": "Sample", "street1": "1 St Peter's Sq", "city": "Manchester", "state": "",
         "postal_code": "M2 3AE", "country": "GB"},
    ],
}


def _sample_destination(from_address: dict, typed: dict) -> dict:
    """Where to rate TO. The tenant's own words first, then a real sample in their country.

    **Never the origin itself.** Found by calling the live API: Shippo refuses outright when the addresses
    match ("From and To Addresses are identical"), and that refusal reads like our bug rather than their rule.
    Defaulting to the tenant's own ship-from -- which seemed the most helpful thing -- guaranteed it.

    TWO samples per country, because one is not enough: a tenant whose warehouse IS in the sample city would
    hit the same refusal. The first whose postcode differs from the origin wins.
    """
    typed = {k: v for k, v in (typed or {}).items() if v}
    country = str(typed.get("country") or from_address.get("country") or "US").strip().upper()[:2]
    samples = SAMPLE_DESTINATIONS.get(country) or SAMPLE_DESTINATIONS["US"]
    origin = str(from_address.get("postal_code") or "").strip().lower()

    if typed.get("postal_code"):
        # They asked for somewhere specific. Honoured even if it is their own address -- the carrier's refusal
        # is then an answer to a question they actually asked, and it is translated into plain words.
        return {**samples[0], **typed}
    chosen = next((s for s in samples if str(s["postal_code"]).strip().lower() != origin), samples[0])
    return {**chosen, **typed}


def record_return_shipping_cost_entry(order, shipment, *, now, ledger_repo=None):
    """Append what the carrier charged for a RETURN label.

    `buy_return_label` wrote no ledger entry at all (found 2026-10-11), so every return label a tenant
    bought was money out that the books never saw -- understating postage and overstating profit by
    exactly that spend. It did not matter while `profit` was structurally wrong; it matters now that P2
    made profit a figure a tenant reads (plans/MONEY_ACROSS_SILOS.md P3).

    Recorded as `cost_adjustment` against the `shipping_cost` component, so `profit` counts it and
    `shipping_margin` does not -- see `return_shipping_cost_entry` for why that split is the honest one.

    Returns True when written. **Never raises** -- the label is bought and the parcel is moving; a
    bookkeeping append must not read to the tenant as a failed label.
    """
    from stripe_link.domain.ledger import return_shipping_cost_entry_from_shipment

    return _append_shipping_cost(order, shipment, now=now, ledger_repo=ledger_repo,
                                 build=return_shipping_cost_entry_from_shipment, label="return shipping")


def record_shipping_cost_entry(order, shipment, *, now, ledger_repo=None):
    """Append what the carrier charged to the transaction ledger.

    Its own entry rather than an edit to the sale: the ledger is append-only, and the label is bought after
    the sale -- sometimes days after. Keyed on the shipment, so a retried purchase cannot double-count
    postage the tenant only bought once.

    Returns True when written. **Never raises** -- a bookkeeping append must not read as a failed label.
    """
    from stripe_link.domain.ledger import shipping_cost_entry_from_shipment

    return _append_shipping_cost(order, shipment, now=now, ledger_repo=ledger_repo,
                                 build=shipping_cost_entry_from_shipment, label="shipping")


def _append_shipping_cost(order, shipment, *, now, ledger_repo, build, label):
    """The shared append. ONE body for outbound and return labels.

    Extracted rather than copied: the original is twenty lines of repository resolution and
    never-raise handling, and two copies of that would drift in the ways that matter -- the
    `LEDGER_TABLE` guard, the mode the repository is constructed for, and the promise never to turn a
    bought label into an error. Only the builder and the log noun differ.
    """
    try:
        entry = build(shipment, order, now_epoch=now)
        if not entry:
            return False
        repo = ledger_repo
        if repo is None:
            if not os.environ.get("LEDGER_TABLE"):
                return False
            from stripe_link.repositories.documents import ledger_repository

            repo = ledger_repository(mode=entry.get("mode"))
        repo.append(entry)
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[shipping] {label} cost not recorded for order "
              f"{(order or {}).get('order_id')}: {type(exc).__name__}: {exc}")
        return False


def record_shipping_cost_metadata(order, shipment, tenant_id, *, mode, returning=False,
                                  secret_cipher=None, stripe_repo=None, stripe_post=None):
    """Mirror this label's cost onto the order's PaymentIntent, so Stripe carries all six components.

    `plans/MONEY_ACROSS_SILOS.md` P3, the deferred half. P2 stamped COGS at checkout; shipping cost
    cannot be stamped there because it is not known until the carrier is paid, which is after the charge.
    So it arrives here, as a metadata update on a path that is already waiting on a carrier anyway.

    **This is the one thing in this module that talks to Stripe,** which the plan treated as the reason to
    defer it -- `handlers/shipping.py` had no Stripe dependency at all, and the measured IAM cost was a
    fifth of the transform headroom that existed at the time. The env-var work since
    (`plans/TRANSFORM_BUDGET.md`) took headroom from 6,047 bytes to ~130,000, which is the condition that
    plan named for picking this up.

    **Never raises, and never retried.** The label is bought and the parcel is going; a bookkeeping
    mirror must not turn a successful purchase into an error a tenant thinks they should repeat. The
    LEDGER is canonical -- `record_shipping_cost_entry` has already run -- so a failure here costs
    cross-silo reconstruction, not the tenant's books.

    Returns True when a key was written, so "the mirror is silently never happening" is visible in a log
    line rather than inferable from its absence.
    """
    from stripe_link.domain import shipping_cost_metadata

    order = order if isinstance(order, dict) else {}
    try:
        # A SUBSCRIPTION ORDER HAS NO PaymentIntent FIELD AT ALL -- `order_record_from_invoice` keys on the
        # invoice, which is exactly what made the orphan sweep read every renewal as lost money
        # (P4 defect 1). There is nothing to mirror onto, and that is a skip rather than a failure.
        payment_intent = str(order.get("payment_intent_id") or "").strip()
        if not payment_intent:
            return False
        keys = shipping_cost_metadata.stamp(
            str((shipment or {}).get("shipment_id") or ""),
            int(((shipment or {}).get("cost") or {}).get("amount") or 0),
            returning=returning,
        )
        if not keys:
            return False

        repo = stripe_repo
        if repo is None:
            if not os.environ.get("STRIPE_KEYS_TABLE"):
                return False
            from stripe_link.repositories.documents import stripe_keys_repository

            repo = stripe_keys_repository()
        from stripe_link.stripe_platform_secrets import checkout_credentials

        api_key, stripe_account = checkout_credentials(
            tenant_id, mode, repo.get(tenant_id, mode=mode) or {},
            secret_cipher or KmsSecretCipher())
        if not api_key:
            return False

        post = stripe_post
        if post is None:
            from stripe_link.stripe_client import stripe_request

            post = stripe_request
        # FLAT keys rather than a nested dict: Stripe's form encoding wants `metadata[sc_5e6f7a8b]`, and
        # writing it out is one less layer to be wrong about. The update MERGES, which is what makes one
        # key per label idempotent -- a repeated purchase of the same shipment rewrites its own key
        # instead of adding to a running total.
        post("POST", f"/payment_intents/{payment_intent}",
             api_key=api_key, stripe_account=stripe_account,
             data={f"metadata[{name}]": value for name, value in keys.items()})
        return True
    except Exception as exc:  # noqa: BLE001 - see docstring: the ledger already holds the real record
        print(f"[shipping] {'return ' if returning else ''}cost not mirrored to Stripe for order "
              f"{order.get('order_id')}: {type(exc).__name__}: {exc}")
        return False


def record_shipping_variance(order, shipment, tenant_id, *, mode, now, actuals_repo=None):
    """Compare the label's real cost with the quote the buyer agreed to, and keep both.

    plans/LIVE_SHIPPING_RATES.md phase 5. Writes a `shipping_actual` row, keyed per ORDER because two
    buyers can share one quote but never share a label.

    **It does NOT write back to the order**, deliberately. This function holds read-only access to orders,
    and a `{**order, ...}` put from here would race the webhook's own updates and silently clobber
    whichever lost -- a bookkeeping note is not worth corrupting an order over. The Orders view reads the
    variance from its own record instead.

    Returns the variance, or `{}` when there is nothing to compare -- an order with no quote, or a label
    with no cost. **Never raises.** The label is bought and the parcel is going; a bookkeeping failure
    must not read as a failed purchase.

    Flagging is ONE-DIRECTIONAL by the author's rule: a label cheaper than the quote is recorded as a
    saving and raises nothing.
    """
    from stripe_link.domain.shipping_quotes import build_actual

    agreed = (order or {}).get("shipping_quote") or {}
    cost = (shipment or {}).get("cost") or {}
    if not agreed.get("quote_id") or cost.get("amount") is None:
        return {}
    try:
        record = build_actual(
            quote_id=agreed.get("quote_id", ""),
            order_id=str((order or {}).get("order_id") or ""),
            service_token=str(shipment.get("service") or agreed.get("service_token") or ""),
            amount=cost.get("amount"), quoted_amount=agreed.get("quoted_amount"),
            destination={"postal_code": agreed.get("actual_postal_code"),
                         "country": ((order or {}).get("shipping_address") or {}).get("country")},
            quoted_destination={"postal_code": agreed.get("quoted_postal_code"),
                                "country": ((order or {}).get("shipping_address") or {}).get("country")},
            carrier=str(shipment.get("carrier") or ""),
            currency=str(cost.get("currency") or "usd"), now=now)
        # The ORIGINAL service, kept beside what actually shipped. A carrier that could not carry the
        # quoted service is a different exception from a price that moved, and conflating them would tell
        # the tenant their postage went up when in fact the buyer's chosen speed was never available.
        record["quoted_service_token"] = str(agreed.get("service_token") or "")
        record["service_substituted"] = bool(
            record["quoted_service_token"] and record["service_token"] != record["quoted_service_token"])
        # tenant_id lives ON the document: `put` takes one argument and keys from it.
        record["tenant_id"] = tenant_id
        (actuals_repo or _shipping_actuals_repo(mode)).put(record)
    except Exception as exc:  # noqa: BLE001
        print(f"[shipping] variance not recorded for order "
              f"{(order or {}).get('order_id')}: {type(exc).__name__}: {exc}")
        return {}
    return record


def _shipping_actuals_repo(mode):
    from stripe_link.repositories.documents import shipping_actuals_repository

    return shipping_actuals_repository(mode=mode)


# A rating failure the TENANT has to fix, as opposed to one the carrier is having. The distinction is
# the whole of it: a tenant who has not finished setting shipping up should show the buyer nothing and
# post for free, while a carrier having a bad minute must still say so -- hiding that would silently ship
# a real order for nothing on the strength of a timeout.
SETUP_RATE_ERRORS = ("no_provider", "no_ship_from", "key_unreadable")


def is_setup_error(error: str) -> bool:
    """Whether this `live_rates_for` error means "not set up yet" rather than "not available now"."""
    reason = str(error or "")
    return any(reason == known or reason.startswith(f"{known}:") for known in SETUP_RATE_ERRORS)


def live_rates_for(config, tenant_id, *, parcels, destination, secret_cipher):
    """Live carrier rates for a BUYER's parcels, to a BUYER's address.

    plans/LIVE_SHIPPING_RATES.md phase 2. Lives here rather than in `handlers/checkout` because this is
    where the provider key is named and decrypted (`SECRET_MODE` / `SECRET_FIELD`), and a second place that
    knows how to open a carrier credential is a second place to get it wrong.

    Returns `{options, error}` and **never raises**. Every failure -- no provider, no key, no ship-from
    address, a carrier having a bad minute -- comes back as a reason, because the caller is a landing page
    and the honest answer there is "we could not get rates", never a 500 and never a silent zero.
    """
    from stripe_link.domain.shipping import shipping_opted_out
    from stripe_link.domain.shipping_rating import rate_parcels

    # FIRST, ahead of every "not configured yet" reason. The BUYER path never calls `label_readiness`,
    # so this is the one place the off switch bites for them -- and a tenant who turned shipping off is
    # not missing a provider, they made a decision. Reporting the decision is the truthful answer.
    if shipping_opted_out(config):
        return {"options": [], "error": "shipping_off"}

    provider_config = dict((config or {}).get("provider") or {})
    name = str(provider_config.get("name") or "")
    secret_ref = str(provider_config.get("api_key_ref") or "")
    if not name or not secret_ref:
        return {"options": [], "error": "no_provider"}
    from_address = sender_address((config or {}).get("ship_from_address") or {},
                                  _seller_email(tenant_id, None))
    if not from_address.get("postal_code"):
        # A carrier prices a JOURNEY. Without an origin there is nothing to price, and Shippo rejects the
        # request rather than guessing -- so this is caught here where it can be named.
        return {"options": [], "error": "no_ship_from"}
    try:
        api_key = secret_cipher.decrypt(
            secret_ref, tenant_id=tenant_id, mode=SECRET_MODE, field=SECRET_FIELD,
        )
    except Exception as exc:  # noqa: BLE001 - an unreadable key is one answer, not a broken page
        return {"options": [], "error": f"key_unreadable: {type(exc).__name__}"}
    return rate_parcels(provider_for(name, api_key), from_address=from_address,
                        to_address=destination, parcels=parcels)


def preview_rates(event, repository, secret_cipher, *, products_repo=None, offers_repo=None):
    """What the carriers would charge for a sample parcel, so a tenant can DISCOVER real services.

    plans/SHIPPING_ELEMENT.md. The author, 2026-09-30: let a tenant pick products and a box, ask for rates, and
    adopt one as a Service.

    **What this is for is the service IDENTITY, not the price.** A `service_code` a tenant invents never matches
    a real rate -- Shippo's token for USPS ground is `usps_ground_advantage`, and "ground" can never be quoted,
    with nothing to say so until a buyer sees no options. The amounts here are CONTEXT: they tell a tenant what
    a flat rate should be set to. They are deliberately not written into a zone, because a rate is
    destination-specific and stale within days while `usps_ground_advantage` is stable and is exactly what a
    later live quote has to match.

    The destination defaults to the tenant's OWN ship-from address -- a real domestic sample needs no typing,
    and carriers refuse to quote a made-up one.
    """
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    body = parse_json_body(event)
    offer_id = str(body.get("offer_id") or "").strip()
    product_ids = [str(pid).strip() for pid in (body.get("product_ids") or []) if str(pid).strip()]
    if not offer_id and not product_ids:
        return error_response("Choose an offer or at least one product to rate.", code="missing_subject")

    config = config_for_mode(repository, tenant_id, event, secret_cipher) or {}
    from_address = config.get("ship_from_address") or {}
    if not from_address.get("postal_code"):
        return error_response("Add your ship-from address before previewing rates.",
                              code="missing_ship_from")
    destination = _sample_destination(from_address, body.get("to_address") or {})

    mode = resolve_stripe_mode(event)
    products_repo = products_repo or products_repository(mode=mode)
    quantities = body.get("quantities") or {}

    if offer_id:
        offer = (offers_repo or offers_repository(mode=mode)).get(tenant_id, offer_id)
        if not offer:
            return error_response("Offer not found.", status_code=404, code="offer_not_found")
        lines = [{"product_id": str(item.get("product_id") or ""),
                  "quantity": max(1, int(item.get("quantity") or 1))}
                 for item in (offer.get("items") or []) if item.get("product_id")]
        bump_lines = [{"product_id": str(bump.get("product_id") or ""), "quantity": 1}
                      for bump in stage_opportunities(offer, STAGE_CHECKOUT) if bump.get("product_id")]
    else:
        lines = [{"product_id": pid, "quantity": max(1, int(quantities.get(pid) or 1))}
                 for pid in product_ids]
        bump_lines = []
    if not lines:
        return error_response("That offer has nothing to ship.", code="nothing_to_ship")

    products = {}
    for line in lines + bump_lines:
        pid = line["product_id"]
        if pid in products:
            continue
        product = products_repo.get(tenant_id, pid)
        if not product:
            return error_response(f"Product '{pid}' was not found.", status_code=404,
                                  code="product_not_found")
        products[pid] = product

    boxes = tenant_boxes(config)
    wanted_box = str(body.get("box") or "").strip()
    if wanted_box:
        # A tenant comparing boxes wants THIS box rated, not the one the packer prefers.
        boxes = [box for box in boxes if str(box.get("name") or "") == wanted_box] or boxes
    parcels = pack(packable_items(lines, products), boxes)
    if not parcels:
        # NOT an error. This is the P0a answer said in the estimator's own terms: nothing measurable, so
        # nothing to charge, so the offer ships free. Refusing with a 400 told a tenant their request was
        # malformed when the truth was that their catalogue is.
        return json_response({
            "rates": [], "parcels": [], "parcel_count": 0, "ships_free": True,
            "unmeasured": _unmeasured_names(lines, products),
            "destination": {"country": destination.get("country", ""),
                            "postal_code": destination.get("postal_code", "")},
        })

    provider_config = dict(config.get("provider") or {})
    name = str(provider_config.get("name") or "")
    secret_ref = str(provider_config.get("api_key_ref") or "")
    if not name or not secret_ref:
        return error_response("Connect a shipping provider to preview live rates.",
                              code="missing_provider")
    try:
        api_key = secret_cipher.decrypt(
            secret_ref, tenant_id=tenant_id, mode=SECRET_MODE, field=SECRET_FIELD,
        )
        provider = provider_for(name, api_key)
        # EVERY parcel, summed -- the same `rate_parcels` a buyer's quote runs, so the preview cannot
        # disagree with checkout. It used to rate `parcels[0]` only, which is right when a tenant is
        # comparing boxes and wrong the moment the subject is an ORDER: a three-parcel bundle was shown one
        # parcel's price (plans/SHIPPING_BEYOND_THE_FIRST_SALE.md P0e).
        rated = rate_parcels(provider, from_address=from_address, to_address=destination, parcels=parcels)
        if rated["error"]:
            raise ProviderError(rated["error"])
        rates = rated["options"]
    except ProviderError as exc:
        message = str(exc)
        if "identical" in message.lower():
            # Carrier-speak turned into something actionable. Reached when a tenant types their OWN postcode
            # as the destination, which is a reasonable thing to try.
            message = ("Rate to somewhere other than your own address — carriers will not quote a shipment "
                       "that starts and ends at the same place.")
        return error_response(message, status_code=502, code="provider_error")
    except Exception as exc:  # noqa: BLE001 - a failed preview is an ANSWER, never a 500
        return error_response(f"Could not reach the carrier: {type(exc).__name__}", status_code=502,
                              code="provider_error")

    return json_response({
        "rates": sorted(rates, key=lambda rate: int(rate.get("amount") or 0)),
        "parcel": parcels[0],
        # THE BREAKDOWN, not just a price. "3 parcels: Small x2, Medium x1" tells a tenant their products
        # are unmeasured far more plainly than a readiness list does, because it shows the consequence.
        "parcels": [{"box_name": pp.get("box_name") or pp.get("box") or "",
                     "length": pp.get("length"), "width": pp.get("width"), "height": pp.get("height"),
                     "weight": pp.get("weight"), "strategy": pp.get("strategy")} for pp in parcels],
        "parcel_count": len(parcels),
        "ships_free": False,
        "unmeasured": _unmeasured_names(lines, products),
        # WHY THAT BOX, when a smaller one looks like it should have done. A correct answer can read
        # exactly like a bug: one protein shaker bottle rated as a 14x11x8 Large box was reported as
        # broken, and the packer was right -- the bottle is 10.2in and the Medium box's longest side is
        # 10in, so it misses by two tenths of an inch (2026-10-05). Nothing on screen could say that.
        **_box_reason(lines, products, parcels, boxes),
        # WHAT AN ORDER BUMP WOULD ADD. Computed here because this is where a tenant is already looking at
        # shipping, and because a bump taken on Stripe's hosted page can never be priced at checkout --
        # `optional_items` are chosen after `shipping_options` is fixed. Disclosure is the whole remedy
        # available (plans/SHIPPING_BEYOND_THE_FIRST_SALE.md P2).
        **_bump_exposure(lines, bump_lines, products, boxes),
        # ...and what it costs, when asked for. This is the figure that goes in the bump price's
        # "Extra postage" field, so it is computed from the same pack-and-rate the buyer's quote runs.
        **(_bump_postage_delta(provider, from_address=from_address, destination=destination, lines=lines,
                               bump_lines=bump_lines, products=products, boxes=boxes, base_rates=rates)
           if body.get("price_bump_postage") and bump_lines else {}),
        "destination": {"country": destination.get("country", ""),
                        "postal_code": destination.get("postal_code", "")},
    })


def _box_reason(lines, products, parcels, boxes):
    """`{box_reason: {...}}` naming the item that ruled out the next box down, or `{}`.

    Single-parcel only, deliberately. With several parcels "which box and why" has several answers and a
    one-line explanation would have to pick one, which is how a helpful note becomes a misleading one.
    """
    if len(parcels or []) != 1:
        return {}
    chosen = str(parcels[0].get("box_name") or parcels[0].get("box") or "")
    shortfall = box_shortfall(packable_items(lines, products), boxes, chosen)
    if not shortfall:
        return {}
    product = (products or {}).get(shortfall["product_id"]) or {}
    return {"box_reason": {**shortfall,
                           "product_name": str(product.get("name") or shortfall["product_id"])}}


def _unmeasured_names(lines, products):
    """Which of these products have no size of their own -- named, because "2 of 3" is not actionable."""
    names = []
    for line in lines or []:
        product = (products or {}).get(line.get("product_id")) or {}
        own = ((product.get("fulfillment") or {}).get("item_dimensions") or {})
        if not all(float(own.get(f) or 0) > 0 for f in ("length_in", "width_in", "height_in")):
            names.append(str(product.get("name") or line.get("product_id") or "a product"))
    return names


# WHERE TO SAMPLE a bump's postage. The surcharge is one flat number but the cost it covers is not: the
# same bump on the same offer, measured 2026-10-05 from a Cheyenne WY origin, cost 49c to Denver, 105c to
# New York and Miami, 108c to Chicago and Los Angeles, and 452c to Anchorage. A figure taken from one
# destination -- especially the tenant's own area, which is what the rate screen sits next to -- is the
# cheapest zone there is and under-collects on everything else.
#
# So the suggestion is sampled across a SPREAD and the widest contiguous result wins. Alaska and Hawaii
# are deliberately out: one 452c outlier would triple the surcharge for every mainland buyer, which is a
# worse trade than absorbing the rare non-contiguous order. The response says so rather than hiding it.
BUMP_POSTAGE_SAMPLES = {
    "US": [
        {"name": "Sample", "street1": "350 5th Ave", "city": "New York", "state": "NY",
         "postal_code": "10001", "country": "US"},
        {"name": "Sample", "street1": "200 N Spring St", "city": "Los Angeles", "state": "CA",
         "postal_code": "90012", "country": "US"},
        {"name": "Sample", "street1": "121 N LaSalle St", "city": "Chicago", "state": "IL",
         "postal_code": "60602", "country": "US"},
        {"name": "Sample", "street1": "3500 Pan American Dr", "city": "Miami", "state": "FL",
         "postal_code": "33133", "country": "US"},
    ],
}

# Said in the response so the tenant knows what the number does NOT cover.
BUMP_POSTAGE_EXCLUDED = {"US": "Alaska and Hawaii are not included — they cost far more than the mainland."}


def _bump_offer_for(offers, product_id, price_id):
    """The offer to rate this bump against: one that actually offers it at checkout.

    A bump's postage is meaningless on its own. What it costs is how much bigger the box of the order it
    rides in has to be, so the question needs a cart -- and the honest cart is an offer that really sells
    this product as a bump. Where several do, the one with the MOST landing items wins: the biggest cart
    is the one closest to needing a bigger box, which is the case worth covering.
    """
    candidates = []
    for offer in offers or []:
        for bump in stage_opportunities(offer, STAGE_CHECKOUT):
            if str(bump.get("product_id") or "") != product_id:
                continue
            if price_id and str(bump.get("price_id") or "") not in ("", price_id):
                continue
            candidates.append(offer)
            break
    if not candidates:
        return None
    return max(candidates, key=lambda offer: len(offer.get("items") or []))


def suggest_bump_postage(event, repository, secret_cipher, *, products_repo=None, offers_repo=None):
    """What to charge for an order bump's postage, worked out rather than typed from memory.

    plans/SHIPPING_BEYOND_THE_FIRST_SALE.md P2b. The field it fills exists because Stripe fixes a
    session's shipping options before the buyer ever sees the bump, so a bump's parcel cost can only be
    charged inside its own price. Asking a tenant to guess that number was the weakest part of the
    remedy: it is the difference between two carrier quotes on two different box sizes, which is not
    something anyone can estimate.

    Rates the offer's cart WITH and WITHOUT the bump at each sampled destination, in parallel, and
    suggests the widest result. Returns the whole spread, because one number cannot be right everywhere
    and a tenant deciding what to charge should see the range they are deciding over.
    """
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    subject = parse_json_body(event).get("bump_postage_for")
    subject = subject if isinstance(subject, dict) else {}
    product_id = str(subject.get("product_id") or "").strip()
    price_id = str(subject.get("price_id") or "").strip()
    if not product_id:
        return error_response("bump_postage_for.product_id is required.", code="missing_product")

    config = config_for_mode(repository, tenant_id, event, secret_cipher) or {}
    from_address = config.get("ship_from_address") or {}
    if not from_address.get("postal_code"):
        return error_response("Add your ship-from address before working out shipping.",
                              code="missing_ship_from")

    mode = resolve_stripe_mode(event)
    offers_repo = offers_repo or offers_repository(mode=mode)
    offer = _bump_offer_for(offers_repo.list_for_tenant(tenant_id), product_id, price_id)
    if not offer:
        return error_response(
            "This price is not offered as an order bump yet. Add it to an offer's order bumps first — "
            "what the shipping costs depends on the order it rides in.",
            code="no_bump_offer")

    products_repo = products_repo or products_repository(mode=mode)
    lines = [{"product_id": str(item.get("product_id") or ""),
              "quantity": max(1, int(item.get("quantity") or 1))}
             for item in (offer.get("items") or []) if item.get("product_id")]
    bump_lines = [{"product_id": product_id, "quantity": 1}]
    if not lines:
        return error_response("That offer has nothing to ship.", code="nothing_to_ship")

    products = {}
    for line in lines + bump_lines:
        product = products_repo.get(tenant_id, line["product_id"])
        if not product:
            return error_response(f"Product '{line['product_id']}' was not found.", status_code=404,
                                  code="product_not_found")
        products[line["product_id"]] = product

    boxes = tenant_boxes(config)
    base_parcels = pack(packable_items(lines, products), boxes)
    with_parcels = pack(packable_items(lines + bump_lines, products), boxes)
    if not base_parcels or not with_parcels:
        # Nothing measurable, so nothing to charge -- the same answer P0a gives everywhere else, and far
        # more useful than a zero with no reason.
        return json_response({"suggested": 0, "samples": [], "ships_free": True,
                              "unmeasured": _unmeasured_names(lines + bump_lines, products),
                              "offer": {"offer_id": offer.get("offer_id"), "name": offer.get("name") or ""}})

    provider_config = dict(config.get("provider") or {})
    name = str(provider_config.get("name") or "")
    secret_ref = str(provider_config.get("api_key_ref") or "")
    if not name or not secret_ref:
        return error_response("Connect a shipping provider to work out shipping.", code="missing_provider")
    try:
        api_key = secret_cipher.decrypt(secret_ref, tenant_id=tenant_id, mode=SECRET_MODE,
                                        field=SECRET_FIELD)
        provider = provider_for(name, api_key)
    except Exception as exc:  # noqa: BLE001
        return error_response(f"Could not reach the carrier: {type(exc).__name__}", status_code=502,
                              code="provider_error")

    country = str(from_address.get("country") or "US").strip().upper()[:2]
    samples = BUMP_POSTAGE_SAMPLES.get(country) or SAMPLE_DESTINATIONS.get(country) or []
    origin_zip = str(from_address.get("postal_code") or "").strip().lower()
    # Never the origin itself: carriers refuse an identical pair, and a quote to your own door is the
    # cheapest zone there is anyway.
    samples = [s for s in samples if str(s["postal_code"]).strip().lower() != origin_zip]
    if not samples:
        return error_response("No sample destination to rate against in your country.",
                              code="no_samples")

    def sample_delta(destination):
        """`(postal_code, delta, without, with)` or None. One destination's answer, rated both ways."""
        try:
            base = rate_parcels(provider, from_address=from_address, to_address=destination,
                                parcels=base_parcels)
            withbump = rate_parcels(provider, from_address=from_address, to_address=destination,
                                    parcels=with_parcels)
        except Exception as exc:  # noqa: BLE001 - one unreachable sample must not lose the others
            print(f"[shipping] bump postage sample {destination.get('postal_code')} failed: "
                  f"{type(exc).__name__}: {exc}")
            return None
        if base["error"] or withbump["error"] or not base["options"] or not withbump["options"]:
            return None
        # The CHEAPEST on both sides, compared like with like: a delta taken between two service levels
        # would be measuring the service, not the bump.
        cheap_base = min(int(o.get("amount") or 0) for o in base["options"])
        cheap_with = min(int(o.get("amount") or 0) for o in withbump["options"])
        return {"postal_code": str(destination.get("postal_code") or ""),
                "city": str(destination.get("city") or ""),
                "amount": max(0, cheap_with - cheap_base),
                "without_bump": cheap_base, "with_bump": cheap_with}

    # In PARALLEL, because this is a button a tenant is waiting on: four destinations rated two ways is
    # eight carrier round-trips, which is half a minute end to end if they queue.
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=len(samples)) as pool:
        results = [row for row in pool.map(sample_delta, samples) if row]

    if not results:
        return error_response("The carrier would not quote any of the sample destinations.",
                              status_code=502, code="provider_error")

    amounts = [row["amount"] for row in results]
    return json_response({
        # The WIDEST, so the surcharge covers the sampled range rather than the luckiest corner of it.
        # A tenant who would rather average can see every sample and type their own.
        "suggested": max(amounts),
        "lowest": min(amounts),
        "samples": sorted(results, key=lambda row: row["amount"]),
        "currency": "usd",
        "boxes": {"without": _box_names(base_parcels), "with": _box_names(with_parcels)},
        "offer": {"offer_id": offer.get("offer_id"), "name": offer.get("name") or ""},
        **({"excluded": BUMP_POSTAGE_EXCLUDED[country]} if country in BUMP_POSTAGE_EXCLUDED else {}),
    })


def _box_names(parcels):
    return [str(parcel.get("box_name") or parcel.get("box") or "") for parcel in parcels or []]


def _bump_exposure(lines, bump_lines, products, boxes):
    """What an order bump adds to the parcel, which is postage the tenant will never be paid for.

    Returns `{}` when the offer has no bump.

    **Parcel count was not enough.** This reported only how many EXTRA parcels a bump forces, on the
    reasoning that a bump adding no parcel is free to ship. That reasoning has a hole, and a real order
    fell through it on 2026-10-05: the bump added no parcel and still cost 49c, because the same single
    parcel had to become a bigger BOX (Medium 10x8x6 -> Large 14x11x8). The count said zero exposure for
    the exact case that produced the loss, and the same cart with five bump units cost 734c more while
    still packing into one parcel.

    So the box itself is reported too. Both are packing facts -- local, no carrier call -- so this stays
    the cheap half of the answer; `_bump_postage_delta` prices it when a tenant asks for the number.
    """
    if not bump_lines:
        return {}
    base = pack(packable_items(lines, products), boxes)
    withbump = pack(packable_items(list(lines) + list(bump_lines), products), boxes)
    exposure = {
        "bump_parcel_delta": max(0, len(withbump) - len(base)),
        "bump_products": [str((products.get(b["product_id"]) or {}).get("name") or b["product_id"])
                          for b in bump_lines],
    }
    before, after = _box_names(base), _box_names(withbump)
    if before != after:
        # The signal that a surcharge is needed even when the parcel count did not move.
        exposure["bump_box_change"] = {"from": before, "to": after}
    return exposure


def _bump_postage_delta(provider, *, from_address, destination, lines, bump_lines, products, boxes,
                        base_rates):
    """What the bump actually adds in money: rate the parcel WITH it, minus the cheapest rate without.

    `{}` when it cannot be priced, because a suggestion that might be wrong must not look like a quote.

    This is the number the tenant types into `price.shipping_surcharge`, and nothing else can produce it:
    the cost of a bump is not the cost of shipping the bump, it is how much bigger the box it forces has
    to be, which is only visible by packing and rating the whole order twice. Opt-in (`price_bump_postage`)
    because it costs a second carrier call, and the preview's usual job needs only one.

    The CHEAPEST on both sides, compared like with like -- a delta taken between two different service
    levels would be measuring the service, not the bump.
    """
    if not bump_lines or not base_rates:
        return {}
    parcels = pack(packable_items(list(lines) + list(bump_lines), products), boxes)
    if not parcels:
        return {}
    rated = rate_parcels(provider, from_address=from_address, to_address=destination, parcels=parcels)
    if rated["error"] or not rated["options"]:
        return {}
    base = min(int(rate.get("amount") or 0) for rate in base_rates)
    withbump = min(int(option.get("amount") or 0) for option in rated["options"])
    origin_zip = str((from_address or {}).get("postal_code") or "").strip().lower()
    to_zip = str((destination or {}).get("postal_code") or "").strip().lower()
    return {"bump_postage": {
        "amount": max(0, withbump - base),
        "without_bump": base,
        "with_bump": withbump,
        "currency": str((base_rates[0] or {}).get("currency") or "usd"),
        # WHERE this figure is for, because it is strongly destination-dependent and a flat surcharge is
        # not. One real offer, measured across US zones 2026-10-05: 49c to Denver, 105c to New York and
        # Miami, 108c to Chicago and Los Angeles, 452c to Anchorage. A tenant handed a bare number would
        # reasonably assume it was THE number.
        "postal_code": str((destination or {}).get("postal_code") or ""),
        # ...and a warning when they rated to their own doorstep, which is the cheapest zone there is and
        # therefore the smallest this figure can ever be. Setting the surcharge from it under-collects on
        # every real order.
        **({"rated_to_origin": True} if origin_zip and to_zip == origin_zip else {}),
    }}


def measure_products(event, repository, *, products_repo=None):
    """Write item dimensions for several products at once.

    plans/SHIPPING_BEYOND_THE_FIRST_SALE.md P0d. `product_readiness` has named the unmeasured products
    since 2026-09-24 and the count has not moved: 2 of 15 dev, 0 of 4 prod. A better warning will not move
    it either -- **fourteen empty forms is the obstacle, not one form**. So the warning becomes the fix:
    the tenant measures everything from the screen already telling them it is missing, instead of opening
    a modal per product.

    It lives on the shipping handler rather than the products one because there is no general product
    update endpoint, and adding one to write four fields would be a much larger door than the job needs.
    Writes ONLY `fulfillment.item_dimensions` and the bare weight; everything else on the product is
    carried through untouched.
    """
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    rows = parse_json_body(event).get("measurements") or []
    if not rows:
        return error_response("Nothing to measure.", code="missing_measurements")

    repo = products_repo or products_repository(mode=resolve_stripe_mode(event))
    saved, skipped = [], []
    for row in rows:
        if not isinstance(row, dict):
            continue
        product_id = str(row.get("product_id") or "").strip()
        dims = {field: row.get(field) for field in ("length_in", "width_in", "height_in", "weight_lb")}
        if not product_id or not all(_positive_number(dims[f])
                                     for f in ("length_in", "width_in", "height_in", "weight_lb")):
            # A partial row is not a measurement. Writing three of four sides would produce a product that
            # still cannot be rated while looking like it can -- worse than leaving it blank.
            skipped.append(product_id or "(no id)")
            continue
        product = repo.get(tenant_id, product_id)
        if not product:
            skipped.append(product_id)
            continue
        fulfillment = dict(product.get("fulfillment") or {})
        fulfillment["item_dimensions"] = {
            "length_in": float(dims["length_in"]), "width_in": float(dims["width_in"]),
            "height_in": float(dims["height_in"]), "weight_lb": float(dims["weight_lb"]),
        }
        try:
            repo.put({**product, "fulfillment": fulfillment})
            saved.append(product_id)
        except RepositoryError:
            skipped.append(product_id)

    products = repo.list_for_tenant(tenant_id) or []
    return json_response({
        "saved": saved, "skipped": skipped,
        "product_readiness": product_readiness(products),
        "unmeasured_products": unmeasured_products(products),
    })


def _positive_number(value) -> bool:
    try:
        return float(value or 0) > 0
    except (TypeError, ValueError):
        return False


def pack_preview(event, repository):
    """Which of the tenant's own boxes this product ships in, and what the parcel weighs. No carrier call.

    plans/SHIPPING_BEYOND_THE_FIRST_SALE.md P0c. The product form's own copy already promises this --
    *"Normally we work the box out from the sizes above"* -- and then never showed what was worked out, so
    a tenant overriding it was guessing against an answer they could not see.

    Takes dimensions INLINE rather than a product id, because the wizard asks before anything is saved: a
    preview that only worked for existing products would be absent exactly where the decision is made.

    Deliberately no rating. A price needs a destination this form has no business asking for, and the BOX
    is the answer that matters here -- it is what tells a tenant their override is unnecessary, or that
    three unmeasured items are about to ship as three parcels.
    """
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    body = parse_json_body(event)
    items = []
    for index, raw in enumerate(body.get("items") or []):
        if not isinstance(raw, dict):
            continue
        item = {"product_id": str(raw.get("product_id") or f"item_{index}"),
                "quantity": max(1, int(raw.get("quantity") or 1)),
                "weight": raw.get("weight"), "item_weight": raw.get("weight"),
                "compressible": bool(raw.get("compressible")),
                "ships_alone": bool(raw.get("ships_alone"))}
        for field in ("length", "width", "height"):
            if raw.get(field):
                item[field] = raw[field]
        package = raw.get("package") or {}
        if all(package.get(f) for f in ("length", "width", "height")):
            item["package"] = {f: package[f] for f in ("length", "width", "height")}
            item["package"]["weight"] = package.get("weight") or raw.get("weight")
        items.append(item)
    if not items:
        return json_response({"parcels": [], "reason": "no_items"})

    # The RAW config: packing reads box definitions, which are the same in both modes and never touch
    # the carrier key. Resolving a key here would mean giving this endpoint a cipher it has no use for.
    config = repository.get(tenant_id) or {}
    parcels = pack(items, tenant_boxes(config))
    return json_response({
        "parcels": [{"box_name": p.get("box_name") or p.get("box") or "",
                     "length": p.get("length"), "width": p.get("width"), "height": p.get("height"),
                     "weight": p.get("weight"), "strategy": p.get("strategy")}
                    for p in parcels],
        # Empty parcels is the P0a case, said in the form's own terms: nothing to pack, so nothing to
        # charge. The consequence banner beside it already explains what that costs this tenant.
        "reason": "" if parcels else "no_dimensions",
        "box_count": len(tenant_boxes(config)),
    })


def list_parcel_templates(event, repository, secret_cipher):
    """Carrier-supplied packaging the tenant can adopt as a box.

    plans/LIVE_SHIPPING_RATES.md phase 7. The rating path already forwards a box's `template` to the
    provider (`_shippo_parcel`), so this is the missing half: nothing ever told a tenant WHICH templates
    exist, which made the feature unreachable.

    Why it matters beside live rates rather than instead of them: a carrier flat-rate container is the one
    package whose price really is destination-independent, because the carrier says so. **A tenant's own
    carton never is**, whatever its dimensions -- it is rated on size, weight and distance like anything
    else, which is what the live path is for.
    """
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    config = config_for_mode(repository, tenant_id, event, secret_cipher) or {}
    provider = config.get("provider") or {}
    name = str(provider.get("name") or "").strip()
    key_ref = str(provider.get("api_key_ref") or "").strip()
    if not name or not key_ref:
        # An empty list with a reason, not an error: a tenant with no carrier has no carrier packaging,
        # and a 4xx here would read as "something is broken" rather than "connect a carrier first".
        return json_response({"templates": [], "reason": "no_provider"})
    try:
        api_key = secret_cipher.decrypt(
            key_ref, tenant_id=tenant_id, mode=SECRET_MODE, field=SECRET_FIELD,
        )
        templates = provider_for(name, api_key).parcel_templates()
    except ProviderError as exc:
        return json_response({"templates": [], "reason": str(exc)[:200]})
    except Exception as exc:  # noqa: BLE001 - a picker that cannot populate is not a broken screen
        return json_response({"templates": [], "reason": f"{type(exc).__name__}"})
    return json_response({"templates": templates, "reason": ""})


def list_carriers(event, repository, secret_cipher):
    """Which carriers this tenant may pick from. Their CONNECTED ones when we can ask, else the registry.

    plans/SHIPPING_ELEMENT.md. The Services and Allowed-Carriers fields were free text, which invites typos --
    and worse, invites a service code no carrier recognises. A picker cannot fix the second problem on its own
    (that is what the rate viewer is for) but it removes the first entirely.

    Asking the provider beats the static list because it is the tenant's OWN answer: someone with no UPS
    account should not be offered UPS. When there is no provider, no key, or the provider is unreachable, the
    registry still gives a picker -- which is the whole point, since a field that falls back to free text
    falls back to the bug.
    """
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")

    registry = carrier_options()
    payload = {"carriers": registry, "source": "registry", "connected": []}
    config = config_for_mode(repository, tenant_id, event, secret_cipher) or {}
    provider = config.get("provider") or {}
    name = str(provider.get("name") or "").strip()
    key_ref = str(provider.get("api_key_ref") or "").strip()
    if not name or not key_ref:
        # SAY WHY when we know. The registry fallback is the right answer either way, but "we could not
        # read your key" and "you have not added one" are different problems and a tenant can only act
        # on the one they are told about.
        if provider.get("key_error"):
            payload["message"] = f"Could not read the saved key: {provider['key_error']}"
        return json_response(payload)

    try:
        # Same call shape as `test_shipping_connection` -- decrypt needs the tenant/mode/field, and omitting
        # them raises rather than returning a wrong key.
        api_key = secret_cipher.decrypt(
            key_ref, tenant_id=tenant_id, mode=SECRET_MODE, field=SECRET_FIELD,
        )
        connected = provider_for(name, api_key, base_url=str(provider.get("base_url") or "")) \
            .test_connection().get("carriers") or []
    except Exception as exc:  # noqa: BLE001 - follows test_shipping_connection: a failed lookup is an ANSWER
        # NOT fatal: a picker backed by the registry is still a picker, and the whole point is that this field
        # never falls back to free text. The reason is reported so a tenant whose list looks short is not left
        # guessing, rather than silently getting the generic set.
        payload["message"] = f"Showing the standard carriers: {type(exc).__name__}"
        return json_response(payload)

    known = {str(option.get("key") or "").lower(): option for option in registry}
    # Their connected carriers first, each enriched with the registry's label and services where we know them.
    # A carrier the registry has never heard of is still offered -- the provider is the authority on what this
    # account can quote, and dropping it would hide a carrier the tenant actually has.
    carriers = []
    for code in connected:
        slug = str(code or "").strip().lower()
        if not slug:
            continue
        carriers.append(known.get(slug) or {"key": slug, "label": slug.upper(), "services": []})
    payload.update({"carriers": carriers or registry,
                    "source": "provider" if carriers else "registry",
                    "connected": [str(code).lower() for code in connected]})
    return json_response(payload)


def _fulfilment_group_for(order, tenant_id, orders_repo):
    """Every order that ships in the same box as this one, parent first.

    Reads the tenant's orders to find the siblings. Falls back to the order alone, because a group of one
    is the common case and an unreadable list must not stop a tenant buying a label.
    """
    try:
        from stripe_link.domain.fulfilment_groups import group_key, group_orders

        key = group_key(order)
        siblings = [o for o in (orders_repo.list_for_tenant(tenant_id) or [])
                    if group_key(o) == key]
        for members in group_orders(siblings):
            if any(str(o.get("order_id")) == str(order.get("order_id")) for o in members):
                return members
    except Exception as exc:  # noqa: BLE001
        print(f"[fulfilment] group lookup failed for {order.get('order_id')}: {type(exc).__name__}: {exc}")
    return [order]


def _is_label_row(shipment) -> bool:
    """A row the label endpoints own: a quote, a purchase in flight, a bought label -- anything but a
    shipment the tenant recorded by hand, which older orders keep under the first label's id."""
    return str(((shipment or {}).get("provider") or {}).get("name") or "") != "manual"


def _label_context(event, repository, secret_cipher, *, products_repo=None, orders_repo=None,
                   shipments_repo=None, order_id=""):
    """Everything a rate request and a label purchase both have to establish, established ONCE and the
    same way. Returns `(context, None)` or `(None, error_response)`.

    Two endpoints that each decided for themselves whether an order could be labelled are two endpoints
    that can disagree, and the one that spends money was the laxer of the two (plans/SHIPPING_MANAGEMENT.md
    D1). Both now stand on the same server-side answer: the order, the orders that ship with it, every
    shipment already recorded for them, the full fulfilment state, and the parcels the server itself packs.
    """
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return None, error_response("tenant_id is required.", code="missing_tenant")
    if not order_id:
        return None, error_response("An order id is required.", code="missing_order")

    config = config_for_mode(repository, tenant_id, event, secret_cipher)
    if not config:
        return None, error_response("Shipping config not found.", status_code=404, code="not_found")
    mode = resolve_stripe_mode(event)
    blockers = label_readiness(config, stripe_mode=mode)
    if blockers:
        return None, error_response(" ".join(blockers), code="not_ready")

    orders = orders_repo or orders_repository(mode=mode)
    order = orders.get(tenant_id, order_id)
    if not order or str(order.get("tenant_id") or tenant_id) != tenant_id:
        return None, error_response("Order not found.", status_code=404, code="order_not_found")

    products = (products_repo or products_repository(mode=mode)).list_for_tenant(tenant_id) or []
    products_by_id = {str(p.get("product_id") or ""): p for p in products if p.get("product_id")}
    index = product_index(products)

    # THE WHOLE GROUP, not just this order. An upsell is its own order because it is its own charge, and
    # rating them separately is how a funnel that collected $6.20 of postage was offered $18.20 of labels
    # -- three boxes to one address (plans/FULFILMENT_GROUPS.md).
    whole_group = _fulfilment_group_for(order, tenant_id, orders)
    # THE PARENT KEYS THE SHIPMENT, whichever member was named. Keyed on the order in the request, the same
    # parcel could be bought once under the order's id and again under its follow-on purchase's.
    whole_ids = {str(o.get("order_id") or "") for o in whole_group}

    shipments = shipments_repo or shipments_repository(mode=mode)
    try:
        recorded = [row for row in (shipments.list_for_tenant(tenant_id) or [])
                    if str(row.get("order_id") or "") in whole_ids
                    and str(row.get("tenant_id") or tenant_id) == tenant_id]
    except RepositoryError as exc:
        return None, error_response(str(exc), code="shipments_unreadable")
    # EACH ORDER ON ITS OWN MONEY. Only the orders that pass the payment and cancellation test themselves
    # are packed; the named order stands alone (and is refused) when it does not.
    group = fulfilment_rules.shipping_together(order, whole_group, recorded)
    parent = group[0]
    parent_id = str(parent.get("order_id") or order_id)
    member_ids = {str(o.get("order_id") or "") for o in group}
    recorded = [row for row in recorded
                if any(fulfilment_rules.shipment_applies(row, member) for member in member_ids)]

    parcels = group_parcels(group, products_by_id=products_by_id, boxes=tenant_boxes(config), index=index)
    parcel_ids = {shipment_id_for(parent_id, sequence=n + 1) for n in range(len(parcels))}
    # ONE LABEL PER PARCEL, so a label already bought for parcel 1 must not make parcel 2 "already
    # shipped". The state below is therefore asked about everything EXCEPT this group's own label rows:
    # what the tenant recorded by hand, and nothing else. Each parcel's own row answers for that parcel.
    by_hand = [row for row in recorded
               if not (str(row.get("shipment_id") or "") in parcel_ids and _is_label_row(row))]
    state = order_fulfilment_state(parent, products_by_id=products_by_id, index=index,
                                   shipments=by_hand, group=group)
    site = selling_site(parent, mode)
    return {
        "tenant_id": tenant_id, "mode": mode, "config": config, "orders": orders, "order": parent,
        "order_id": parent_id, "group": group, "products_by_id": products_by_id, "index": index,
        "shipments": shipments, "recorded": recorded, "state": state, "parcels": parcels,
        "site": site, "site_config": config_for_site(config, str(site.get("site_id") or "")),
    }, None


def _label_refusal(context):
    """Why no label can be rated or bought for this order, as a response; `None` when one can.

    The row's own answer, enforced at the endpoint: an order shipped entirely outside Junior Bay has no
    parcel of ours, and a direct API call is told so exactly as the screen is (§5.2).
    """
    state = context["state"]
    if not is_confirmed_order(context["order"]):
        # A label is money spent on a parcel, and the parcel is the goods. Neither goes out on a payment
        # Stripe has not confirmed (plans/PAYMENT_METHOD_SETTINGS.md §8a).
        return error_response(PAYMENT_NOT_CONFIRMED, status_code=409, code="payment_not_confirmed")
    parts = state.get("parts") or {}
    if fulfilment_rules.EXTERNAL in parts and fulfilment_rules.PLATFORM not in parts:
        return error_response(
            "Everything in this order ships outside Junior Bay, so there is no label to buy. "
            "Mark it shipped when it has gone.", status_code=409, code="external_fulfilment")
    if not state.get("eligible"):
        code = {"order": "order_not_eligible", "product": "needs_measurement"}.get(
            str(state.get("gate") or ""), "not_eligible")
        if state.get("status") == fulfilment_rules.SHIPPED or (
                state.get("status") == fulfilment_rules.PARTIALLY_SHIPPED
                and fulfilment_rules.PLATFORM not in (state.get("outstanding") or [])):
            code = "already_shipped"
        return error_response(" ".join(state.get("reasons") or []) or "This order cannot be shipped.",
                              status_code=409, code=code)
    return None


def _provider(config, tenant_id, secret_cipher):
    provider_config = dict(config.get("provider") or {})
    name = str(provider_config.get("name") or "")
    secret_ref = str(provider_config.get("api_key_ref") or "")
    api_key = secret_cipher.decrypt(
        secret_ref, tenant_id=tenant_id, mode=SECRET_MODE, field=SECRET_FIELD,
    ) if secret_ref else ""
    return name, provider_for(name, api_key)


def quote_rates(event, repository, secret_cipher, *, products_repo=None, orders_repo=None,
                shipments_repo=None, now_fn=lambda: int(time.time())):
    """Rates for ONE parcel of one order, packed by the same `pack()` every other caller uses.

    Rated on demand -- when a row is selected or expanded -- and never for a whole page at once. Every
    lookup is a provider shipment creation: a network call per order, rate-limited and slow, and rating
    forty rows nobody has acted on is waste that makes the screen feel broken.

    **The rates are KEPT, on the shipment row, as a `draft`** (plans/SHIPPING_MANAGEMENT.md §5.5). They used
    to be display only, and the purchase then believed whatever rate id and price the browser sent back.
    The purchase now buys only a rate this request stored, for the parcel and the address it stored it
    against.
    """
    payload = parse_json_body(event)
    context, refused = _label_context(
        event, repository, secret_cipher, products_repo=products_repo, orders_repo=orders_repo,
        shipments_repo=shipments_repo, order_id=str(payload.get("order_id") or "").strip())
    if refused:
        return refused
    tenant_id, order, config = context["tenant_id"], context["order"], context["config"]
    order_id, group, parcels = context["order_id"], context["group"], context["parcels"]
    # The same gate the row showed. Rating an ineligible order would let the screen and this endpoint
    # disagree about eligibility, which is the disagreement the server-side gates exist to prevent.
    refused = _label_refusal(context)
    if refused:
        return refused
    if not parcels:
        return error_response("Nothing in this order needs a parcel.", code="nothing_to_pack")
    # ONE LINE, ONE LABEL. A group needing three boxes is three rates and three labels, each asked for by
    # index -- which `shipment_id_for(..., sequence=N)` was already built to key.
    try:
        parcel_index = int(payload.get("parcel_index") or 0)
    except (TypeError, ValueError):
        parcel_index = -1
    parcel_count = len(parcels)
    if not 0 <= parcel_index < parcel_count:
        return error_response(f"This group has {parcel_count} parcel(s).", code="no_such_parcel")
    parcel = parcels[parcel_index]

    shipment_id = shipment_id_for(order_id, sequence=parcel_index + 1)
    existing = next((row for row in context["recorded"]
                     if str(row.get("shipment_id") or "") == shipment_id), None)
    held = str((existing or {}).get("status") or "")
    if held in fulfilment_rules.SHIPPED_STATUSES:
        return error_response("A label has already been bought for this parcel.", status_code=409,
                              code="already_bought")
    if held == "purchasing":
        return error_response(PURCHASE_IN_PROGRESS, status_code=409, code="purchase_in_progress")

    site, site_config = context["site"], context["site_config"]
    # THE EMAIL HAS TO BE ON THE RATE, not on the purchase. `buy_label` names a `rate_id` and nothing
    # else, so the sender address the carrier sees was fixed when this ran -- a rate created without an
    # email produces a rate id that cannot be bought, and the failure surfaces one click later with the
    # carrier's wording. Fixing only the purchase looked right and changed nothing (2026-10-05).
    from_address = sender_address(site_config.get("ship_from_address") or {},
                                  _seller_email(tenant_id, None),
                                  organization=site.get("organization"))
    try:
        _, provider = _provider(config, tenant_id, secret_cipher)
        rates = provider.rates(from_address=from_address, to_address=order.get("shipping_address") or {},
                               parcel=parcel)
    except ProviderError as exc:
        return error_response(str(exc), status_code=502, code="provider_error")

    now = int(now_fn())
    draft = label_purchase.build_draft(
        order=order, shipment_id=shipment_id, sequence=parcel_index + 1, from_address=from_address,
        parcel=parcel, rates=rates, now=now,
        order_ids=[str(member.get("order_id") or "") for member in group],
        items=label_purchase.parcel_items(
            parcel, [line for member in group
                     for line in fulfilment_rules.resolve_order_lines(member, context["index"])]))
    review = label_purchase.shipping_review(
        order, rates, group=group, products_by_id=context["products_by_id"], index=context["index"],
        parcel_count=parcel_count, now=now)
    if review:
        draft["shipping_review"] = review
    try:
        # Only over nothing, an earlier quote, or a purchase that did not happen. A purchase in flight and
        # a bought label are never overwritten by someone asking for prices.
        kept = context["shipments"].put_if_status(draft, allowed=label_purchase.REQUOTABLE, allow_absent=True)
    except RepositoryError as exc:
        return error_response(str(exc), code="shipment_not_saved")
    if not kept:
        return error_response(PURCHASE_IN_PROGRESS, status_code=409, code="purchase_in_progress")

    # The policy lives on `rate_options` -- the object that was already about rates and that nothing had
    # ever written to -- rather than in a second, overlapping object beside it.
    selection = select_rate(rates, config.get("rate_options"))
    return json_response({
        "order_id": order_id,
        "parcel": parcel,
        # WHICH BOX OF HOW MANY, so the screen can draw a line per parcel and the tenant can see what goes
        # in each. `parcel_index` rides back to the label purchase, where it becomes the shipment sequence.
        "parcel_index": parcel_index,
        "parcel_count": parcel_count,
        "ships_with": [str(o.get("order_id") or "") for o in group],
        "rates": selection["candidates"],
        "selected": selection["rate"],
        "selection_reason": selection["reason"],
        "withheld": selection["withheld"],
        "rates_expire_at": draft["quote"]["expires_at"],
        # WHAT THE BUYER WAS SOLD, beside what the carrier will now actually carry
        # (plans/LIVE_SHIPPING_RATES.md phase 5, the author's fourth decision). A service the carrier
        # cannot quote for the real address is NOT a price variance and must not be silently substituted:
        # the tenant sees the alternatives and their costs, and is told the original delivery estimate no
        # longer applies -- a buyer promised four days by UPS Ground Saver did not agree to whatever else
        # happens to be going.
        **quoted_service_status(order, rates),
        **({"shipping_review": review} if review else {}),
    })


PURCHASE_IN_PROGRESS = ("A label purchase for this parcel is already in progress. Give it a moment, then "
                        "refresh — nothing has been bought twice.")
PURCHASE_HELD = ("The carrier did not confirm whether this label was bought, so it has been held and not "
                 "retried. Try again in a couple of minutes; if it stays held, check your carrier account "
                 "before buying this label anywhere else.")
PURCHASE_UNRESOLVED = ("We could not establish whether this label was bought, so it stays held and will not "
                       "be bought again automatically. Check your carrier account for a label for this "
                       "order, then contact Junior Bay support to have the hold reviewed.")


def destination_review_status(order, rates, *, parcel_count=1, now=0, group=None, products_by_id=None,
                              index=None):
    """What a changed postcode costs, now that the carrier has rated the address the parcel is going to.

    `{}` unless the buyer paid a carrier quote for one postcode and gave Stripe another. The rule itself is
    `label_purchase.shipping_review`; this is the shape the rate response carries it in.
    """
    review = label_purchase.shipping_review(order, rates, group=group, products_by_id=products_by_id,
                                            index=index, parcel_count=parcel_count, now=now)
    return {"shipping_review": review} if review else {}


def quoted_service_status(order, rates):
    """Whether the service the buyer actually paid for is still available for this address.

    Returns `{}` when no quote priced the order -- most orders, and nothing to say about them. Otherwise
    `{"quoted_service": {...}}` carrying the token, whether it is still offered, and its price now.
    """
    agreed = (order or {}).get("shipping_quote") or {}
    token = str(agreed.get("service_token") or "")
    if not token:
        return {}
    match = next((r for r in rates or [] if str(r.get("service_token") or "") == token), None)
    return {"quoted_service": {
        "service_token": token,
        "quoted_amount": int(agreed.get("quoted_amount") or 0),
        "available": match is not None,
        "amount_now": int(match.get("amount") or 0) if match else None,
        # Said explicitly rather than left to inference. The buyer saw a delivery promise attached to the
        # service they chose; if that service cannot carry this parcel, the promise is void and the tenant
        # is the one who has to decide what to tell them.
        "estimate_still_applies": match is not None,
    }}


def selling_site(order, mode):
    """The Site that sold this order, or `{}`. ONE read, two uses.

    Its `site_id` selects the per-Site shipping overrides (§S3) and its `organization` supplies the
    label's sender email (§S2) — the same question asked once rather than twice, because two reads could
    disagree and put one business's warehouse on another's label.

    Reached through the `site_id` edge on the page the order names, the same walk the sender identity and
    the delivery estimate use. Never raises: an unreadable Site costs the override, not the label. An
    order from before pages carried a Site resolves to `{}` and the account answers, which is exactly the
    behaviour those orders have today.
    """
    from stripe_link.domain.sites import find_site_for_page
    from stripe_link.repositories.documents import pages_repository, sites_repository

    tenant_id = str((order or {}).get("tenant_id") or "")
    page_id = str(((order or {}).get("attribution") or {}).get("page_id") or "")
    if not tenant_id or not page_id or not os.environ.get("SITES_TABLE"):
        return {}
    try:
        page = {}
        if os.environ.get("PAGES_TABLE"):
            page = pages_repository(mode=mode).get(tenant_id, page_id) or {}
        return find_site_for_page(sites_repository(mode=mode), tenant_id, page_id, page=page) or {}
    except Exception as exc:  # noqa: BLE001 - branding and overrides are worth less than the label
        print(f"[shipping] selling site unresolved for {page_id}: {type(exc).__name__}: {exc}")
        return {}


def _seller_email(tenant_id, user_profiles_repo):
    """The tenant's sign-in address, or `""`. Never raises: a missing profile means the ship-from address
    has to carry its own email, which is the next thing checked anyway.

    It returned `(business, owner_email)` until §P4 deleted the account-level business email -- the only
    consumer was `sender_address`, and the `business` half had no reader left.
    """
    try:
        repo = user_profiles_repo or (user_profiles_repository()
                                      if os.environ.get("USER_PROFILES_TABLE") else None)
        if repo is None:
            return ""
        owner = repo.get(tenant_id, tenant_id) or {}
        return str(owner.get("email") or "")
    except Exception:  # noqa: BLE001
        return ""


def _purchase_record(purchase, *, name, rate, shipment_id):
    """The adapter's flat answer, in the shape Shipment.schema.json declares: `provider` is an OBJECT
    carrying the ids needed to reconcile a label. THE COST IS THE STORED RATE'S -- never a number the
    request carried (plans/SHIPPING_MANAGEMENT.md D4) -- because it goes on to the ledger."""
    return {
        **{k: v for k, v in purchase.items()
           if k not in ("provider", "state") and not k.startswith("provider_")},
        "provider": {
            "name": str(purchase.get("provider") or name),
            "rate_id": str(rate.get("rate_id") or ""),
            "transaction_id": str(purchase.get("provider_transaction_id") or ""),
            "idempotency_key": shipment_id,
        },
        "cost": {"amount": int(rate.get("amount") or 0), "currency": str(rate.get("currency") or "usd")},
    }


def _recover_purchase(context, claim, *, secret_cipher, now):
    """A row left at `purchasing`: find out what the carrier holds before anything else happens.

    Returns `(shipment, None)` when the label turns out to have been bought, else `(None, response)`.
    **Nothing is ever bought here**, and no new id is ever minted for the parcel (§5.5):

      - the carrier has the label        -> it is recorded, and returned as the label it always was;
      - the carrier is still working     -> "in progress";
      - the carrier has the attempt on record as FAILED
                                         -> the claim is released, and the tenant quotes again;
      - the carrier lists nothing        -> UNRESOLVED, and kept. An empty listing is not proof that
                                            nothing was bought; only a person may release it;
      - the carrier cannot be asked      -> held for reconciliation. Not knowing is not permission.
    """
    tenant_id, shipments = context["tenant_id"], context["shipments"]
    shipment_id = str(claim.get("shipment_id") or "")
    rate = claim.get("chosen_rate") if isinstance(claim.get("chosen_rate"), dict) else {}
    rate_id = str(rate.get("rate_id") or (claim.get("provider") or {}).get("rate_id") or "")
    try:
        if not rate_id:
            raise ProviderError("The claim does not say which rate was being bought.")
        name, provider = _provider(context["config"], tenant_id, secret_cipher)
        held = provider.find_label(rate_id=rate_id, reference=shipment_id)
    except Exception as exc:  # noqa: BLE001 - whatever stopped the lookup, the answer is still "unknown"
        print(f"[labels] {shipment_id} held for reconciliation: {type(exc).__name__}: {exc}")
        flagged = {**claim, "reconciliation": {"needed": True, "since": int(
            (claim.get("reconciliation") or {}).get("since") or now), "checked_at": now,
            "reason": str(exc)[:300]}, "updated_at": now}
        try:
            shipments.put_if_status(flagged, allowed=("purchasing",))
        except RepositoryError:
            pass
        return None, error_response(PURCHASE_HELD, status_code=409, code="purchase_held",
                                    extra={"shipment_id": shipment_id})
    state = str(held.get("state") or "")
    if state == "bought":
        purchased = mark_purchased(
            {k: v for k, v in claim.items() if k != "reconciliation"},
            purchase=_purchase_record(held, name=name, rate=rate, shipment_id=shipment_id), now=now)
        purchased["recovered_at"] = now
        try:
            if not shipments.put_if_status(purchased, allowed=("purchasing",)):
                # Another request recorded it first, and has told the buyer. Hand back its record only.
                return None, json_response({"shipment": shipments.get(tenant_id, shipment_id) or purchased,
                                            "already_bought": True})
        except RepositoryError as exc:
            return None, error_response(str(exc), code="shipment_not_saved")
        return purchased, None
    if state == "failed":
        # DEFINITE: the carrier has the attempt on record and it failed. Only this releases a claim.
        released = mark_failed(
            claim, str(held.get("detail") or "") or "The carrier reports that this purchase failed.", now=now)
        try:
            shipments.put_if_status(released, allowed=("purchasing",))
        except RepositoryError:
            pass
        return None, error_response(
            "The earlier attempt to buy this label failed at the carrier, and nothing was bought. "
            + label_purchase.REQUOTE, status_code=409, code="purchase_not_completed")
    flagged_before = bool((claim.get("reconciliation") or {}).get("needed"))
    if state == "pending" or not (flagged_before or label_purchase.stale_claim(claim, now)):
        # Still being made -- or a request that may simply not have finished yet.
        return None, error_response(PURCHASE_IN_PROGRESS, status_code=409, code="purchase_in_progress")
    # UNRESOLVED. The carrier lists nothing for this rate, and that is not proof nothing was bought: a
    # listing can lag a purchase. The claim is KEPT. Every later attempt asks again, and adopts the label
    # if it appears. Where no answer ever comes, a person decides (`scripts/reconcile_label_purchase.py`);
    # this code never does, because being wrong here is a second label.
    previous = claim.get("reconciliation") if isinstance(claim.get("reconciliation"), dict) else {}
    unresolved = {**claim, "updated_at": now, "reconciliation": {
        "needed": True, "state": "unresolved", "since": int(previous.get("since") or now),
        "checked_at": now, "checks": int(previous.get("checks") or 0) + 1,
        "reason": "The carrier lists no transaction for this rate."}}
    try:
        shipments.put_if_status(unresolved, allowed=("purchasing",))
    except RepositoryError:
        pass
    manual = label_purchase.stale_claim(claim, now)
    return None, error_response(PURCHASE_UNRESOLVED if manual else PURCHASE_HELD, status_code=409,
                                code="purchase_unresolved" if manual else "purchase_held",
                                extra={"shipment_id": shipment_id})


def buy_label(event, repository, secret_cipher, *, products_repo=None, orders_repo=None,
              shipments_repo=None, user_profiles_repo=None, mailer_send=None,
              now_fn=lambda: int(time.time())):
    """Buy ONE label. A label is money that cannot be un-spent, so nothing the browser says is believed
    beyond WHICH order, WHICH parcel and WHICH of the rates this server quoted (§5.5).

    Bulk is the CLIENT driving this endpoint with limited concurrency: twenty purchases cannot happen
    inside one API Gateway request, and a timeout mid-batch would leave the tenant not knowing which
    labels were bought -- the worst possible failure for an action that spends money.

    The shipment row is claimed BEFORE the provider is called, by a conditional write that only one of two
    simultaneous requests can win. A crash between the two leaves a row saying "we were buying this", and
    the next request asks the carrier what happened instead of buying again.
    """
    body = parse_json_body(event)
    order_id = str(body.get("order_id") or "").strip()
    rate_id = str(body.get("rate_id") or "").strip()
    if not tenant_id_from_event(event):
        return error_response("tenant_id is required.", code="missing_tenant")
    if not order_id or not rate_id:
        return error_response("An order id and a rate id are required.", code="missing_rate")
    context, refused = _label_context(
        event, repository, secret_cipher, products_repo=products_repo, orders_repo=orders_repo,
        shipments_repo=shipments_repo, order_id=order_id)
    if refused:
        return refused
    tenant_id, config = context["tenant_id"], context["config"]
    order, group, parcels = context["order"], context["group"], context["parcels"]
    order_id, shipments = context["order_id"], context["shipments"]
    now = int(now_fn())

    # WHICH PARCEL, bounded by the parcels the server packed. Any number used to be accepted, and each new
    # one minted a fresh shipment id -- which stepped straight around the double-buy check (D2).
    try:
        parcel_index = int(body.get("parcel_index") or 0)
    except (TypeError, ValueError):
        parcel_index = -1
    if not 0 <= parcel_index < max(1, len(parcels)):
        return error_response(f"This order has {len(parcels)} parcel(s).", status_code=409,
                              code="no_such_parcel")
    shipment_id = shipment_id_for(order_id, sequence=parcel_index + 1)
    existing = next((row for row in context["recorded"]
                     if str(row.get("shipment_id") or "") == shipment_id), None)
    if existing and existing.get("status") in fulfilment_rules.SHIPPED_STATUSES:
        # The second click, or the retry. Hand back the label that was already bought rather than buying
        # a second one at the carrier.
        return json_response({"shipment": existing, "already_bought": True})
    if existing and existing.get("status") == "purchasing":
        recovered, response = _recover_purchase(context, existing, secret_cipher=secret_cipher, now=now)
        if response:
            return response
        _after_purchase(context, recovered, now=now, secret_cipher=secret_cipher,
                        user_profiles_repo=user_profiles_repo, mailer_send=mailer_send)
        return json_response({"shipment": recovered, "already_bought": True})

    # THE ROW'S OWN GATE, in full: payment, refund and cancellation, the address, the product gate, and
    # whether there is a parcel of ours at all. The endpoint used to check the first two and trust the
    # screen for the rest (D1).
    refused = _label_refusal(context)
    if refused:
        return refused
    if not parcels:
        return error_response("Nothing in this order needs a parcel.", status_code=409, code="nothing_to_pack")
    parcel = parcels[parcel_index]

    try:
        rate = label_purchase.bound_rate(
            existing, tenant_id=tenant_id, order_id=order_id, shipment_id=shipment_id, parcel=parcel,
            to_address=order.get("shipping_address") or {}, rate_id=rate_id, now=now)
    except label_purchase.RateRefused as exc:
        return error_response(exc.message, status_code=409, code=exc.code)

    # A CHANGED POSTCODE (plans/ORDER_BUMP_PLATFORM_FEE.md B1.12). The buyer paid a carrier quote for one
    # postcode and shipped to another. Now that the rates are the server's own, the difference is a number
    # this endpoint can trust: cheaper, or dearer within the greater of $2.00 and 25% of the comparable
    # parcel rate, buys without asking. Beyond that, or where the re-rate cannot be verified, the LABEL is
    # held until the tenant says they have seen it. The payment, the receipt and Mark shipped never are.
    review = label_purchase.shipping_review(
        order, (existing.get("quote") or {}).get("rates"), group=group,
        products_by_id=context["products_by_id"], index=context["index"],
        parcel_count=len(parcels), now=now)
    if review.get("review_required") and not body.get("accept_shipping_review"):
        requote = review.get("requote") or {}
        return error_response(
            f"Shipping was quoted for {requote.get('quoted_postal_code') or 'another postal code'} and this "
            f"order ships to {requote.get('postal_code') or 'a different address'}. Review the new rate "
            "before buying the label.", status_code=409, code="shipping_review_required",
            extra={"shipping_review": review})

    if not str((existing.get("from_address") or {}).get("email") or "").strip():
        # Named where it can be fixed, rather than relayed in the carrier's words. The sender is the one
        # the rates were fetched with: the carrier fixed it then, and a purchase cannot change it.
        return error_response(
            "Add an email address to your ship-from address on the Shipping screen — carriers will not "
            "issue a label without one.", code="ship_from_email_required")
    try:
        claim = build_shipment(order=order, from_address=existing.get("from_address") or {}, parcel=parcel,
                               sequence=parcel_index + 1, packed_from=parcel.get("packed_from"), now=now)
    except ShipmentError as exc:
        return error_response(str(exc), code="invalid_shipment")
    claim.update({
        "covers": fulfilment_rules.PLATFORM,
        "items": existing.get("items") or [],
        # The orders packed NOW (the parcel was just re-packed from them and matched the quote's).
        "order_ids": [str(member.get("order_id") or "") for member in context["group"]],
        "chosen_rate": rate,
        "claimed_at": now,
        "created_at": int(existing.get("created_at") or now),
        "provider": {"rate_id": str(rate.get("rate_id") or ""), "idempotency_key": shipment_id},
    })
    if review:
        claim["shipping_review"] = review
        if review.get("review_required"):
            # WHO AGREED, on the record that spent the money. Both postcodes and the quote travel with it.
            claim["shipping_review_accepted"] = {**label_purchase.destination_changed(order),
                                                 **(review.get("requote") or {}), "accepted_at": now}
    try:
        # draft -> purchasing, or not at all. Of two simultaneous requests exactly one gets True (D9).
        won = shipments.put_if_status(claim, allowed=("draft",))
    except RepositoryError as exc:
        return error_response(str(exc), code="shipment_not_saved")
    if not won:
        current = shipments.get(tenant_id, shipment_id) or {}
        if current.get("status") in fulfilment_rules.SHIPPED_STATUSES:
            return json_response({"shipment": current, "already_bought": True})
        return error_response(PURCHASE_IN_PROGRESS, status_code=409, code="purchase_in_progress")

    label_format = str((config.get("label_options") or {}).get("format") or "pdf")
    try:
        name, provider = _provider(config, tenant_id, secret_cipher)
        purchase = provider.buy_label(rate_id=str(rate["rate_id"]), label_format=label_format,
                                      idempotency_key=shipment_id)
    except ProviderOutcomeUnknown as exc:
        # SENT, AND NOT HEARD. The row stays `purchasing` under the same id. It is not marked failed --
        # the label may exist -- and it is not retried: the next request asks the carrier what it holds.
        print(f"[labels] {shipment_id} outcome unknown: {exc}")
        try:
            shipments.put_if_status(
                {**claim, "reconciliation": {"needed": True, "since": now, "reason": str(exc)[:300]}},
                allowed=("purchasing",))
        except RepositoryError:
            pass
        return error_response(PURCHASE_HELD, status_code=409, code="purchase_held",
                              extra={"shipment_id": shipment_id})
    except ProviderError as exc:
        failed = mark_failed(claim, str(exc), now=now)
        try:
            shipments.put_if_status(failed, allowed=("purchasing",))
        except RepositoryError:
            pass
        return error_response(str(exc), status_code=502, code="provider_error")

    purchased = mark_purchased(claim, purchase=_purchase_record(
        purchase, name=name, rate=rate, shipment_id=shipment_id), now=now)
    try:
        if not shipments.put_if_status(purchased, allowed=("purchasing",)):
            return error_response(PURCHASE_HELD, status_code=409, code="purchase_held",
                                  extra={"shipment_id": shipment_id})
    except RepositoryError as exc:
        # Bought and not recorded. The row is still `purchasing`, so the next request recovers it from the
        # carrier rather than buying again.
        print(f"[labels] {shipment_id} bought but not saved: {exc}")
        return error_response(PURCHASE_HELD, status_code=409, code="purchase_held",
                              extra={"shipment_id": shipment_id})

    notified = _after_purchase(context, purchased, now=now, secret_cipher=secret_cipher,
                               user_profiles_repo=user_profiles_repo, mailer_send=mailer_send)
    return json_response({"shipment": purchased, "notification": notified}, status_code=201)


def _after_purchase(context, saved, *, now, secret_cipher, user_profiles_repo=None, mailer_send=None):
    """Everything that follows a bought label, for a purchase heard at once and for one recovered later.

    Every step is best-effort: the postage is paid and the parcel is going, so a bookkeeping write or a
    bounced address must never turn a successful purchase into an error the tenant thinks they should retry.
    Returns the buyer notification's result.
    """
    order, tenant_id, mode, shipments = context["order"], context["tenant_id"], context["mode"], context["shipments"]
    # WHAT THE CARRIER CHARGED, against what the buyer was quoted. The second half of the audit pair, and
    # the moment `ledger.shipping_margin` stops being None (plans/LIVE_SHIPPING_RATES.md phase 5).
    record_shipping_variance(order, saved, tenant_id, mode=mode, now=now)
    # THE OTHER HALF OF SHIPPING MARGIN. `shipping_cost` sat in the ledger's AMOUNT_COMPONENTS with no
    # builder and no writer, so `summarize`'s `shipping_margin` could only ever be None and a tenant could
    # never learn whether their postage pricing made or lost money.
    record_shipping_cost_entry(order, saved, now=now)
    # AND THE SAME NUMBER INTO STRIPE, so a silo that cannot read this table can still reconstruct the
    # sixth component (plans/MONEY_ACROSS_SILOS.md P3). The ledger above stays canonical; this is the
    # portable copy.
    record_shipping_cost_metadata(order, saved, tenant_id, mode=mode, secret_cipher=secret_cipher)

    # AND ASK THE CARRIER TO TELL US WHAT BECOMES OF IT. Registered explicitly even though Shippo makes its
    # own tracker for a bought label: that one carries no `metadata`, so its events cannot be matched to a
    # shipment without indexing a number that is not ours.
    #
    # THE PLATFORM'S KEY, not the tenant's. A tracker registered with their key reports to a webhook on
    # THEIR Shippo account, which is not ours and which no tenant is going to configure -- and it would
    # still register, so `guarantee_due.observable` would count the parcel as visible while no delivery
    # ever arrived (src/stripe_link/shippo_tracking.py). Built inside the guard because anything that
    # throws here must not fail a label that has already been paid for.
    shipment_id = str(saved.get("shipment_id") or "")
    try:
        tracking_fields = register_tracking(platform_tracker(mode), saved, now=now)
        if tracking_fields:
            saved.update(tracking_fields)
            shipments.update_tracking(tenant_id, shipment_id, tracking_fields)
    except Exception as exc:  # noqa: BLE001 - never fails a bought label; logged, never guessed at
        print(f"[tracking] registration skipped for {shipment_id}: {type(exc).__name__}: {exc}")

    # The buyer is told the same way the manual path tells them -- one builder, one mailer -- with the
    # same corrected arrival date (plans/THANK_YOU_PAGE.md P4).
    notified = {}
    try:
        revised = revision_for(order, saved, tenant_id, mode)
        extra = {}
        if revised:
            saved["delivery_revision"] = extra["delivery_revision"] = revised
        notified = notify_buyer(order, saved, tenant_id, has_tracking=True,
                                user_profiles_repo=user_profiles_repo, mailer_send=mailer_send,
                                arrival_line=revised_sentence(revised))
        if notified.get("sent"):
            saved["notified_at"] = extra["notified_at"] = now
        if extra:
            # By name, onto the row that exists: a whole-document write here could land on top of a
            # tracking reading the carrier's webhook delivered a moment ago.
            shipments.update_tracking(tenant_id, shipment_id, extra)
    except Exception as exc:  # noqa: BLE001 - the label is bought; telling the buyer is best-effort
        print(f"[labels] buyer notice skipped for {shipment_id}: {type(exc).__name__}: {exc}")
    return notified


def buy_return_label(event, repository, secret_cipher, *, orders_repo=None, shipments_repo=None,
                     refund_requests_repo=None, now_fn=lambda: int(time.time())):
    """A label for the parcel coming BACK. The reverse of buy_label on the same primitive.

    Two things differ, and both are about money:

    1. **It is bought against a refund request that is already waiting for goods.** Issuing a return label
       for a refund nobody approved gives away postage for a parcel the tenant never asked for.
    2. **It expires.** The buyer has a short window to actually post it (the tenant's
       `return_window_days`, default 3). A label left open indefinitely holds the tenant's money hostage
       while the refund window -- which is finite, and shorter still for BNPL -- runs down.

    Return labels are commonly PAY-ON-SCAN, so an unused one usually costs nothing. That is what makes a
    short expiry safe rather than punitive, and it must be verified per carrier before it is relied on.
    """
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    body = parse_json_body(event)
    request_id = str(body.get("refund_request_id") or "").strip()
    rate_id = str(body.get("rate_id") or "").strip()
    parcel = body.get("parcel") if isinstance(body.get("parcel"), dict) else None
    if not request_id or not rate_id or not parcel:
        return error_response("A refund request, a rate and a parcel are required.",
                              code="missing_return_label")

    requests_repo = refund_requests_repo or refund_requests_repository()
    refund_request = requests_repo.get(tenant_id, request_id)
    if not refund_request:
        return error_response("Refund request not found.", status_code=404, code="not_found")
    if str(refund_request.get("status") or "") not in RETURN_STATES:
        return error_response("This refund request is not waiting on a return.", code="not_returning")
    # The forfeit. A second free label after the window lapsed is the tenant paying twice for a buyer who
    # did not post it the first time.
    if return_label_expired(refund_request, now=int(now_fn())):
        return error_response(
            "The return window for this refund has passed, so free return shipping no longer applies.",
            code="return_window_passed")

    config = config_for_mode(repository, tenant_id, event, secret_cipher)
    if not config:
        return error_response("Shipping config not found.", status_code=404, code="not_found")
    blockers = label_readiness(config, stripe_mode=resolve_stripe_mode(event))
    if blockers:
        return error_response(" ".join(blockers), code="not_ready")

    mode = resolve_stripe_mode(event)
    orders = orders_repo or orders_repository(mode=mode)
    order = orders.get(tenant_id, str(refund_request.get("order_id") or ""))
    if not order:
        return error_response("Order for this refund request was not found.", status_code=404,
                              code="order_not_found")

    shipments = shipments_repo or shipments_repository(mode=mode)
    shipment_id = shipment_id_for(str(order.get("order_id") or ""), "return")
    existing = shipments.get(tenant_id, shipment_id)
    if existing and existing.get("status") in {"purchased", "shipped"}:
        return json_response({"shipment": existing, "already_bought": True})

    now = int(now_fn())
    # Reversed: the parcel travels from the BUYER back to the tenant's return address.
    from_address = order.get("shipping_address") or {}
    to_address = return_address(config)
    try:
        claim = build_shipment(
            order={**order, "shipping_address": to_address},
            from_address=from_address, parcel=parcel, kind="return", now=now)
    except ShipmentError as exc:
        return error_response(str(exc), code="invalid_shipment")
    claim["refund_request_id"] = request_id
    claim["expires_at"] = return_deadline(refund_request, now=now)
    try:
        shipments.put(claim)
    except RepositoryError as exc:
        return error_response(str(exc), code="shipment_not_saved")

    provider_config = dict(config.get("provider") or {})
    name = str(provider_config.get("name") or "")
    secret_ref = str(provider_config.get("api_key_ref") or "")
    try:
        api_key = secret_cipher.decrypt(
            secret_ref, tenant_id=tenant_id, mode=SECRET_MODE, field=SECRET_FIELD,
        ) if secret_ref else ""
        purchase = provider_for(name, api_key).buy_label(
            rate_id=rate_id,
            label_format=str((config.get("label_options") or {}).get("format") or "pdf"),
            idempotency_key=shipment_id)
    except ProviderError as exc:
        failed = mark_failed(claim, str(exc), now=now)
        try:
            shipments.put(failed)
        except RepositoryError:
            pass
        return error_response(str(exc), status_code=502, code="provider_error")

    purchase_record = {
        **{k: v for k, v in purchase.items() if k != "provider" and not k.startswith("provider_")},
        "provider": {"name": str(purchase.get("provider") or name), "rate_id": rate_id,
                     "transaction_id": str(purchase.get("provider_transaction_id") or ""),
                     "idempotency_key": shipment_id},
    }
    amount = body.get("amount")
    if amount is not None:
        purchase_record["cost"] = {"amount": int(amount), "currency": str(body.get("currency") or "usd")}
    purchased = mark_purchased(claim, purchase=purchase_record, now=now)
    purchased["refund_request_id"] = request_id
    purchased["expires_at"] = claim["expires_at"]
    try:
        saved = shipments.put(purchased)
    except RepositoryError as exc:
        return error_response(str(exc), code="shipment_not_saved")

    # WHAT THE RETURN COST. Nothing recorded this until 2026-10-11: the outbound path has appended a
    # ledger entry since labels existed, and this path -- the same `mark_purchased`, the same `cost`
    # block, the same carrier charge -- appended nothing, so return postage was money out the books never
    # saw. Best-effort, like every write after a label is bought.
    record_return_shipping_cost_entry(order, saved, now=now)
    # Mirrored to Stripe under its OWN key prefix, so a reconstruction can keep returns out of shipping
    # margin exactly as `summarize` does -- a return has no postage revenue beside it.
    record_shipping_cost_metadata(order, saved, tenant_id, mode=mode, returning=True,
                                  secret_cipher=secret_cipher)

    # The request remembers its label, so the screen can show the buyer's tracking without a second lookup.
    refund_request["return_shipment_id"] = shipment_id
    refund_request["return_label_expires_at"] = saved["expires_at"]
    try:
        requests_repo.put(refund_request)
    except RepositoryError:
        pass

    return json_response({"shipment": saved, "refund_request": refund_request,
                          "expires_at": saved["expires_at"]}, status_code=201)


def handover(event, repository, secret_cipher, kind, *, shipments_repo=None,
             now_fn=lambda: int(time.time())):
    """Schedule a pickup, or create a manifest, for ONE carrier's labels from ONE day.

    That constraint is the carrier's: a manifest lists the labels a driver will scan, and a driver scans
    one carrier's parcels from one address on one day. Sending a mixed batch fails at the carrier, so the
    batch is validated here before a request is made rather than after it is refused.

    Only labels WE bought can be handed over. A parcel the tenant marked shipped themselves has no
    provider transaction, so there is nothing for the carrier to scan -- it is excluded by `manifestable`,
    not rejected with an error, because the tenant did nothing wrong.
    """
    tenant_id = tenant_id_from_event(event)
    if not tenant_id:
        return error_response("tenant_id is required.", code="missing_tenant")
    body = parse_json_body(event)
    carrier = str(body.get("carrier") or "").strip().lower()
    day = str(body.get("ship_date") or "").strip()
    if not carrier or not day:
        return error_response("A carrier and a ship date are required.", code="missing_batch")

    config = config_for_mode(repository, tenant_id, event, secret_cipher)
    if not config:
        return error_response("Shipping config not found.", status_code=404, code="not_found")
    blockers = label_readiness(config, stripe_mode=resolve_stripe_mode(event))
    if blockers:
        return error_response(" ".join(blockers), code="not_ready")

    shipments = shipments_repo or shipments_repository(mode=resolve_stripe_mode(event))
    groups = handover_groups(shipments.list_for_tenant(tenant_id) or [])
    group = next((g for g in groups if g["carrier"] == carrier and g["ship_date"] == day), None)
    if not group:
        return error_response(
            f"No {carrier.upper()} labels bought on {day} are waiting to be handed over.",
            code="nothing_to_hand_over")

    provider_config = dict(config.get("provider") or {})
    name = str(provider_config.get("name") or "")
    secret_ref = str(provider_config.get("api_key_ref") or "")
    ship_from = config.get("ship_from_address") or {}
    try:
        api_key = secret_cipher.decrypt(
            secret_ref, tenant_id=tenant_id, mode=SECRET_MODE, field=SECRET_FIELD,
        ) if secret_ref else ""
        provider = provider_for(name, api_key)
        account = _carrier_account_for(provider, carrier)
        if not account:
            return error_response(
                f"Your {name} account has no active {carrier.upper()} carrier account to hand these to.",
                code="no_carrier_account")
        if kind == "pickups":
            result = provider.schedule_pickup(
                carrier_account=account,
                location={"address": ship_from,
                          "building_location_type": str(body.get("building_location_type") or "Front Door")},
                transactions=group["transactions"],
                start_time=str(body.get("start_time") or ""),
                end_time=str(body.get("end_time") or ""))
        else:
            result = provider.create_manifest(
                carrier_account=account,
                ship_date=day,
                address_from=provider.create_address(ship_from),
                transactions=group["transactions"])
    except ProviderError as exc:
        return error_response(str(exc), status_code=502, code="provider_error")

    now = int(now_fn())
    stamped = []
    for shipment in group["shipments"]:
        updated = dict(shipment)
        if kind == "manifests":
            # Recorded so the same labels are never manifested twice -- a carrier refuses the second, and
            # the tenant would have no way to tell which document their parcels are actually on.
            updated["manifest_id"] = str(result.get("manifest_id") or "")
        else:
            updated["pickup_id"] = str(result.get("pickup_id") or "")
            updated["pickup_confirmation"] = str(result.get("confirmation_code") or "")
        updated["updated_at"] = now
        try:
            stamped.append(shipments.put(updated))
        except RepositoryError:
            stamped.append(updated)

    return json_response({kind[:-1]: result, "shipments": len(stamped),
                          "carrier": carrier, "ship_date": day}, status_code=201)


def _carrier_account_for(provider, carrier: str) -> str:
    """The provider's account id for this carrier, which a pickup and a manifest both have to name."""
    try:
        accounts = provider.carrier_accounts() or []
    except ProviderError:
        return ""
    for account in accounts:
        if str(account.get("carrier") or "").lower() == carrier and account.get("active"):
            return str(account.get("account_id") or "")
    return ""
