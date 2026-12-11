"""Marking an order shipped without buying a label — and buying one without a sender email.

Two faults reported together on 2026-10-05, both of which left a tenant unable to tell a buyer their
parcel was on its way:

1. **"Mark shipped" was unreachable.** `MarkShippedModal.vue`, `submitShipped` and
   `POST /orders/{id}/ship` all existed and all worked. Nothing ever set `shipping` to an order, so the
   modal could not open — a complete feature with no door. A tenant who posts parcels themselves had
   nowhere to go, and neither did one whose label purchase failed.
2. **The label purchase failed** with Shippo's own words: `Attribute "address_from.email" must not be
   empty`. Shippo rejects a PURCHASE without a sender email and does not reject a RATE, so a tenant can
   price parcels all week and meet the gap only at the moment they try to post one.
"""
import pathlib
import unittest

from stripe_link.domain.shipping import sender_address

ROOT = pathlib.Path(__file__).resolve().parents[1]
ORDERS_VUE = (ROOT / "dashboard" / "src" / "components" / "Orders.vue").read_text()
MODAL_VUE = (ROOT / "dashboard" / "src" / "components" / "orders" / "MarkShippedModal.vue").read_text()
SHIPPING_PY = (ROOT / "src" / "handlers" / "shipping.py").read_text()


class TheManualPathHasADoorTests(unittest.TestCase):
    def test_something_opens_the_modal(self):
        """`shipping` was only ever assigned `null`. The modal, its handler and its endpoint were all
        reachable from each other and from nothing else."""
        self.assertIn('@click.stop="shipping = order"', ORDERS_VUE)

    def test_it_is_offered_only_while_something_is_left_to_ship(self):
        # The SERVER says so (Stage 4): a part-shipped order still has a part to record, and "no shipment
        # yet" would have hidden the button from exactly that order.
        self.assertIn('v-if="canMarkShipped(order)"', ORDERS_VUE)
        self.assertIn("can_mark_shipped", ORDERS_VUE)

    def test_it_sits_beside_the_label_button(self):
        # The tenant whose label just failed is looking at exactly this cell.
        label_at = ORDERS_VUE.index(">Label</button>")
        self.assertLess(abs(ORDERS_VUE.index('shipping = order') - label_at), 900)


class TheTenantCanExplainTests(unittest.TestCase):
    """The note reaches the buyer in the tenant's own words. The backend accepted one and the email
    carried it; the form had no box, so it could only be sent by calling the API directly."""

    def test_the_modal_offers_a_note(self):
        self.assertIn('v-model.trim="form.note"', MODAL_VUE)

    def test_it_travels_with_the_submission(self):
        self.assertIn('note: ""', MODAL_VUE)

    def test_it_is_capped_where_it_is_typed_too(self):
        # The handler caps at 400; a form that lets someone type 4000 and silently truncates is a worse
        # experience than one that stops them.
        self.assertIn('maxlength="400"', MODAL_VUE)

    def test_it_is_offered_whether_or_not_the_parcel_is_late(self):
        """A parcel going out early is worth a line too, and a box that appears only on bad news is a box
        nobody finds when they want it."""
        self.assertNotIn('v-if="late"', MODAL_VUE)


class ALabelNeedsASenderEmailTests(unittest.TestCase):
    def test_the_addresss_own_email_wins(self):
        out = sender_address({"name": "X", "email": "a@b.com"}, "me@d.com",
                             organization={"email": "hi@site.test", "email_verified": True})
        self.assertEqual(out["email"], "a@b.com")

    def test_then_the_SELLING_SITES_verified_address(self):
        """It was the account's business email here until §P4 deleted that field. A label's sender address
        is for the carrier to reach the seller, and the seller is the Site."""
        self.assertEqual(sender_address({"name": "X"}, "me@d.com",
                                        organization={"email": "hi@site.test",
                                                      "email_verified": True})["email"],
                         "hi@site.test")

    def test_then_the_account_they_sign_in_with(self):
        """All three are the seller, and a label's sender address is for the carrier to reach THEM."""
        self.assertEqual(sender_address({"name": "X"}, "me@d.com")["email"], "me@d.com")

    def test_with_none_it_adds_nothing_rather_than_a_blank(self):
        self.assertNotIn("email", sender_address({"name": "X"}, ""))

    def test_the_original_address_is_not_mutated(self):
        original = {"name": "X"}
        sender_address(original, "me@d.com")
        self.assertNotIn("email", original)

    def test_the_failure_is_named_where_it_can_be_FIXED(self):
        """Relaying "Attribute address_from.email must not be empty" tells a tenant what a carrier's API
        thinks, not what to do about it."""
        # To the end of the FUNCTION, not a fixed 4200 characters: the slice stopped covering the error
        # branch the first time `buy_label` grew, which is the same way a 1800-char window in
        # test_registration_confirmation quietly stopped watching its `except` clause.
        block = SHIPPING_PY.split("def buy_label", 1)[1].split("\ndef ", 1)[0]
        self.assertIn("ship_from_email_required", block)
        self.assertIn("Shipping screen", block)

    def test_a_missing_profile_never_raises(self):
        from handlers.shipping import _seller_email

        class Exploding:
            def get(self, *a, **k):
                raise RuntimeError("dynamo down")

        self.assertEqual(_seller_email("t1", Exploding()), "")


class TheEmailMustBeOnTheRATETests(unittest.TestCase):
    """The fix that looked right and changed nothing.

    `buy_label` names a `rate_id` and nothing else — the sender address the carrier sees was fixed when
    the RATE was created. Putting the email on the purchase left the rate unchanged, so Shippo kept
    rejecting with `address_from.email must not be empty` and the failure surfaced one click later, in
    the carrier's words, on a shipment row (2026-10-05).

    Every place that creates a rate has to carry it, because a rate that cannot be bought is a trap left
    for whoever reaches for it next.
    """

    def test_the_tenant_facing_rater_carries_it(self):
        """From `site_config`, not `config`, since plans/SHIPPING_PER_SITE.md §S3: the ship-from is the
        SELLING business's, resolved at the one point the config is loaded. With no per-Site override
        `config_for_site` returns the account's address, so this is the same value it always was."""
        block = SHIPPING_PY.split("def quote_rates", 1)[1].split("\ndef ", 1)[0]
        self.assertIn('sender_address(site_config.get("ship_from_address")', block)
        self.assertIn("organization=site.get(\"organization\")", block)

    def test_the_buyer_facing_rater_carries_it_too(self):
        block = SHIPPING_PY.split("def live_rates_for", 1)[1].split("\ndef ", 1)[0]
        self.assertIn("sender_address(", block)

    def test_no_rate_is_built_from_the_raw_stored_address(self):
        """The shape of the bug: `from_address=config.get("ship_from_address") or {}` handed straight to a
        provider. Every such site now goes through `sender_address` first."""
        import re

        raw = re.findall(r"from_address=\(?config[^,\n]*ship_from_address[^,\n]*", SHIPPING_PY)
        self.assertEqual(raw, [], f"a rate is still built from the unfixed address: {raw}")

    def test_the_purchase_only_names_a_rate(self):
        # Why the first attempt could not have worked, held so nobody re-adds an address argument here.
        block = SHIPPING_PY.split("purchase = provider_for(name, api_key).buy_label(", 1)[1][:200]
        self.assertIn("rate_id=rate_id", block)
        self.assertNotIn("from_address", block)
