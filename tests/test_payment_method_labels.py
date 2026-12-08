"""How a payment was made, as the buyer reads it (plans/POST_PURCHASE_PAYMENT_PATHS.md §3)."""
import unittest

from stripe_link.domain.payment_methods import label, summarize
from stripe_link.domain.receipts import snapshot_receipt_content


def card(brand="visa", last4="4242", wallet=None):
    return {"type": "card", "card": {"brand": brand, "last4": last4,
                                     "wallet": {"type": wallet} if wallet else None}}


class LabelTests(unittest.TestCase):
    def test_a_card_is_its_brand_and_last_four(self):
        self.assertEqual(label(summarize(card())), "Visa •••• 4242")
        self.assertEqual(label(summarize(card("amex", "0005"))), "American Express •••• 0005")

    def test_a_wallet_card_names_the_wallet_then_the_card(self):
        self.assertEqual(label(summarize(card("mastercard", "4444", "apple_pay"))), "Apple Pay · Mastercard •••• 4444")

    def test_pay_later_and_other_methods_by_name(self):
        for kind, name in (("klarna", "Klarna"), ("affirm", "Affirm"), ("zip", "Zip"),
                           ("cashapp", "Cash App Pay")):
            self.assertEqual(label(summarize({"type": kind, kind: {}})), name)

    def test_the_three_shapes_of_a_link_payment(self):
        """The conventions agreed 2026-12-08, from the objects Stripe really returned on dev."""
        # Direct card.
        self.assertEqual(label(summarize(card())), "Visa •••• 4242")
        # Link as a card wallet: the card is confirmed, so it is named.
        self.assertEqual(label(summarize(card(wallet="link"))), "Link · Visa •••• 4242")
        # Link as its own method (dynamic payment methods): Stripe hides the card from everyone.
        self.assertEqual(label(summarize({"type": "link", "link": {"country": "US",
                                                                    "funding_source_group": "lfsg_000"}})),
                         "Stripe Link")
        # A Link card-wallet payment funded by something that is not a card: brand "link", nothing to name.
        self.assertEqual(label(summarize(card(brand="link", last4="", wallet="link"))), "Stripe Link")

    def test_afterpay_is_clearpay_in_the_uk(self):
        method = summarize({"type": "afterpay_clearpay"})
        self.assertEqual(label(method, currency="usd"), "Afterpay")
        self.assertEqual(label(method, currency="gbp"), "Clearpay")

    def test_an_unknown_or_missing_method_is_left_unnamed_not_guessed(self):
        self.assertEqual(label(summarize({"type": "some_new_method"})), "")
        self.assertEqual(label(summarize(None)), "")
        self.assertEqual(summarize({}), {})

    def test_a_saved_payment_method_object_summarizes_like_a_charge(self):
        pm = {"id": "pm_1", "object": "payment_method", **card("visa", "1881")}
        self.assertEqual(summarize(pm), {"type": "card", "brand": "visa", "last4": "1881"})


def payment(order_id, amount, method=None, paid_at=1_796_762_218, lines=None):
    return {"order_id": order_id, "amount": amount, "paid_at": paid_at, "kind": "checkout",
            "lines": lines or [{"name": "Whey Protein", "quantity": 1, "amount": amount, "kind": "item"}],
            **({"method": method} if method else {})}


class ReceiptMethodTests(unittest.TestCase):
    def render(self, payments, kind="update"):
        total = sum(p["amount"] for p in payments)
        snapshot = {"kind": kind, "order_id": "order_cs_test_a0hCRUi8zJgn", "currency": "usd",
                    "customer": {"name": "Ada"}, "payments": payments,
                    "totals": {"previously_paid": payments[0]["amount"], "additional": total - payments[0]["amount"],
                               "total": total}}
        return snapshot_receipt_content({"snapshot": snapshot}, business_name="Sun Core",
                                        timezone_name="America/New_York")

    def test_mixed_methods_name_each_payment(self):
        klarna = payment("order_cs_test_a0hCRUi8zJgn", 5905, {"type": "klarna"})
        visa = dict(payment("order_cs_test_a0hCRUi8zJgn_upsell_1", 2531,
                            {"type": "card", "brand": "visa", "last4": "4242"}, paid_at=1_796_762_338), new=True)
        content = self.render([klarna, visa])
        self.assertIn("Klarna: USD 59.05", content["text"])
        self.assertIn("Visa •••• 4242: USD 25.31", content["text"])
        self.assertIn("Visa •••• 4242", content["html"])
        self.assertIn("Reference: a0hCRUi8-U1", content["text"])

    def test_a_payment_recorded_before_methods_keeps_its_date_as_the_title(self):
        content = self.render([payment("order_cs_test_a0hCRUi8zJgn", 5905)], kind="checkout")
        self.assertIn("8 Dec 2026", content["text"])
        self.assertNotIn("Unknown", content["text"])
        self.assertNotIn("Card", content["text"])


class RecordedMethodTests(unittest.TestCase):
    def test_the_checkout_order_and_receipt_carry_the_charge_method(self):
        from receipt_fakes import InMemoryReceiptStore
        from test_receipt_wiring import LINES, T, Mail, _Table, deps, session_event
        from handlers.stripe_webhook import persist_checkout_session_completed

        store, mail = InMemoryReceiptStore(), Mail()
        persist_checkout_session_completed(
            session_event(), tenant_id=T, mode="test", checkout_sessions_table=_Table(), orders_table=_Table(),
            line_items=LINES, receipts=store, receipt_deps=deps(mail), now_fn=lambda: 1_765_000_000,
            actual_fees={"stripe_fee": 144, "net": 3791, "payment_method": {"type": "klarna"}})
        order = store.order(T, "test", "order_cs_test_wire")
        self.assertEqual(order["payment_method"], {"type": "klarna"})
        self.assertNotIn("payment_method", order["fees"])  # a method is not a fee
        self.assertIn("Klarna: USD 39.35", mail.sent[0]["text"])

    def test_the_fee_fetch_reads_the_method_off_the_same_charge(self):
        from handlers.stripe_webhook import payment_facts_from_payment_intent

        facts = payment_facts_from_payment_intent({"latest_charge": {
            "payment_method_details": card("visa", "4242", "google_pay"), "balance_transaction": None}})
        self.assertEqual(facts, {"payment_method": {"type": "card", "brand": "visa", "last4": "4242",
                                                    "wallet": "google_pay"}})
