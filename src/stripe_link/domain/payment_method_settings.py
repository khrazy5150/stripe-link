"""Payment Method Settings: which configuration a tenant edits, and the session that lets them
(plans/PAYMENT_METHOD_SETTINGS.md §4, §5, §10).

A connected Standard account carries (at least) two payment method configurations:

- the **platform child**: `application` is our Connect client ID and `parent` is set. Our checkouts use it, so it
  is the only one the embedded component may be pinned to;
- the tenant's **independent** configuration (`application: null`), which governs their own non-platform payments.

Discovery **fails closed**. Exactly one platform-child candidate yields its ID; anything else (none, several, a
Stripe error, a page we could not read to the end, a missing client ID) yields None. None is never replaced by the
independent configuration, the first entry, a default, or a remembered ID. Nothing is cached.

Stripe is reached only through the injected gateway (`*, gateway=None`); this module imports no SDK.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Protocol

MODES = ("live", "test")


class PaymentMethodSettingsGateway(Protocol):
    """The outside world this domain needs. Every method raises on a Stripe or transport failure."""

    def list_configurations(self, account_id: str, mode: str, application: str) -> dict[str, Any]:
        """`GET /v1/payment_method_configurations?application=…` on the connected account (one page, limit 100)."""

    def create_settings_session(self, account_id: str, mode: str) -> dict[str, Any]:
        """`POST /v1/account_sessions` enabling only the payment_method_settings component."""

    def publishable_key(self, mode: str) -> str | None:
        """The platform's publishable key for `mode`."""


def connect_client_id(mode: str) -> str:
    """Our Connect client ID (`ca_…`) for `mode`, or "" when this stack has none for it.

    Mode-specific only. The legacy `STRIPE_CLIENT_ID` is not consulted: a live discovery must never run against
    a client ID that might be the test one.
    """
    if mode == "live":
        return os.environ.get("STRIPE_CLIENT_ID_LIVE", "").strip()
    if mode == "test":
        return os.environ.get("STRIPE_CLIENT_ID_TEST", "").strip()
    return ""


def settings_enabled() -> bool:
    """The operational kill switch (`PAYMENT_METHOD_SETTINGS_ENABLED`, §5a). Fails closed: only the exact value
    "true" (case and surrounding space ignored) enables; missing, empty or anything else disables.

    Disabling stops NEW Account Sessions. It does not revoke one already issued, which stays usable by the
    browser holding it until it expires (Stripe gives no revoke call); Connect.js can no longer refresh it here.
    """
    return os.environ.get("PAYMENT_METHOD_SETTINGS_ENABLED", "").strip().lower() == "true"


def is_platform_child(config: Any, *, client_id: str, mode: str) -> bool:
    """True only for an active configuration created by our application in this mode, with a parent."""
    if not isinstance(config, dict) or not client_id:
        return False
    return (config.get("application") == client_id
            and config.get("active") is True
            and config.get("livemode") is (mode == "live")
            and bool(config.get("parent"))
            and bool(str(config.get("id") or "").strip()))


def resolve_platform_configuration(account_id: str, mode: str, *, client_id: str | None = None,
                                   gateway: PaymentMethodSettingsGateway | None = None) -> str | None:
    """The ID of the account's single platform-child configuration for `mode`, or None (fails closed)."""
    account_id = str(account_id or "").strip()
    if mode not in MODES or not account_id:
        return None
    client_id = connect_client_id(mode) if client_id is None else str(client_id or "").strip()
    if not client_id:
        return None
    gateway = gateway or _default_gateway()
    try:
        page = gateway.list_configurations(account_id, mode, client_id)
    except Exception:  # noqa: BLE001 - every failure means "we do not know", which is None
        return None
    if not isinstance(page, dict) or page.get("has_more") is not False or not isinstance(page.get("data"), list):
        # `has_more` must be explicitly False: a page we could not read to the end might hide a second candidate.
        return None
    candidates = [c for c in page["data"] if is_platform_child(c, client_id=client_id, mode=mode)]
    if len(candidates) != 1:
        return None
    return str(candidates[0]["id"]).strip()


class SettingsUnavailable(Exception):
    """A named refusal. `code` is safe to return and to log; no Stripe text is carried."""

    def __init__(self, code: str, *, request_id: str | None = None):
        super().__init__(code)
        self.code = code
        self.request_id = request_id


@dataclass(frozen=True)
class SettingsSession:
    client_secret: str
    expires_at: int
    configuration_id: str
    publishable_key: str

    def __repr__(self) -> str:  # the secret must not reach a log line through a stray %r
        return f"SettingsSession(configuration_id={self.configuration_id!r}, expires_at={self.expires_at})"


def open_settings_session(tenant_id: str, mode: str, *, stripe_repo, gateway: PaymentMethodSettingsGateway | None = None,
                          client_id: str | None = None) -> SettingsSession:
    """Use case: give the authenticated tenant a session for the embedded component, pinned server-side.

    Order matters (§5): the kill switch, live mode, then a connected account, then the platform key, then
    discovery, and only then an Account Session. A refusal at any step creates nothing at Stripe.
    """
    if not settings_enabled():
        raise SettingsUnavailable("settings_disabled")
    if mode != "live":
        raise SettingsUnavailable("test_mode_unavailable")
    keys = stripe_repo.get(tenant_id, mode="live") or {}
    account_id = str(keys.get("connect_account_id") or "").strip()
    if not account_id:
        raise SettingsUnavailable("stripe_not_connected")
    gateway = gateway or _default_gateway()
    publishable_key = str(gateway.publishable_key("live") or "").strip()
    if not publishable_key:
        raise SettingsUnavailable("settings_not_configured")
    configuration_id = resolve_platform_configuration(account_id, "live", client_id=client_id, gateway=gateway)
    if not configuration_id:
        raise SettingsUnavailable("configuration_unavailable")
    try:
        session = gateway.create_settings_session(account_id, "live")
    except Exception as exc:  # noqa: BLE001 - mapped to a code; the message is never carried
        raise SettingsUnavailable("session_unavailable", request_id=getattr(exc, "request_id", None)) from None
    client_secret = str((session or {}).get("client_secret") or "")
    if not client_secret:
        raise SettingsUnavailable("session_unavailable")
    return SettingsSession(client_secret=client_secret, expires_at=int((session or {}).get("expires_at") or 0),
                           configuration_id=configuration_id, publishable_key=publishable_key)


def settings_availability(mode: str, *, connected: bool) -> dict[str, Any]:
    """What the GET tells the screen. It never runs discovery or creates a session."""
    if not settings_enabled():
        return {"available": False, "reason": "settings_disabled"}
    if mode != "live":
        return {"available": False, "reason": "test_mode_unavailable"}
    if not connected:
        return {"available": False, "reason": "stripe_not_connected"}
    return {"available": True, "reason": ""}


def _default_gateway() -> PaymentMethodSettingsGateway:
    from stripe_link.repositories.payment_method_settings import StripePaymentMethodSettingsGateway

    return StripePaymentMethodSettingsGateway()
