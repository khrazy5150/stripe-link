"""A shipping quote belongs to the rules that priced it (plans/SHIPPING_MANAGEMENT.md §9.15).

The quote row doubles as a cache, keyed by a fingerprint of the cart, its parcels and the destination. The
rules that turn those into a price were not in it, so the same offer on two Sites with different shipping
rules shared one row for half an hour: on DEV a carrier-rated Site handed back a per-item Site's $2.99 for
every service, and checkout would have charged it. These tests pin the correction: the effective Site and
config, the offer's own shipping settings and the platform/external split are part of the fingerprint, at
the quote endpoint AND where checkout decides whether a quote may price a session.
"""
import copy
import hashlib
import json
import time
import unittest
from decimal import Decimal
from unittest.mock import patch

from handlers import checkout
from handlers.checkout import build_checkout_payload, shipping_quote
from stripe_link.domain.shipping_quotes import (
    FINGERPRINT_VERSION,
    build_quote,
    cache_id,
    fingerprint,
    normalize_destination,
    pricing_context,
)

DIMS = {"requires_shipping": True,
        "item_dimensions": {"length_in": 6, "width_in": 4, "height_in": 3, "weight_lb": 1.0}}
PRODUCTS = {
    "flask": {"product_id": "flask", "name": "Flask", "product_type": "physical", "status": "active",
              "stripe_mode": "test", "fulfillment": DIMS,
              "prices": [{"price_id": "pr_flask", "unit_amount": 2000, "currency": "usd"}]},
    "gadget": {"product_id": "gadget", "name": "Gadget", "product_type": "physical", "status": "active",
               "stripe_mode": "test",
               "fulfillment": {"requires_shipping": True, "shipping_management": "external"},
               "prices": [{"price_id": "pr_gadget", "unit_amount": 900, "currency": "usd",
                           "context": "order_bump", "stripe_price_id": "price_synced_gadget"}]},
}
OFFER = {"offer_id": "o1", "stripe_mode": "test", "checkout": {"mode": "payment"},
         "items": [{"product_id": "flask", "price_id": "pr_flask", "quantity": 1}]}
TO = {"country": "US", "postal_code": "80202", "region": "CO"}
US = [{"country": "US"}]
SERVICES = [{"service_token": "ups_ground", "label": "UPS Ground"}]

# One account, four businesses, one offer sold on all of them.
ACCOUNT = {
    "enabled_services": SERVICES,
    "boxes": [{"name": "Medium", "length": 12, "width": 10, "height": 8, "empty_weight": 0.35}],
    "ship_from_address": {"postal_code": "80301", "country": "US", "street1": "1 Main", "city": "Boulder",
                          "state": "CO"},
    "provider": {"name": "mock", "api_key_ref": "ref_1"},
    "zones": [{"destinations": US, "rule": {"type": "live"}}],
    "updated_at": 1,
    "sites": {
        "site_item": {"zones": [{"destinations": US, "rule": {"type": "per_item", "amount": 299}}]},
        "site_flat": {"zones": [{"destinations": US, "rule": {"type": "flat", "amount": 700}}]},
        "site_live": {"zones": [{"destinations": US, "rule": {"type": "live"}}]},
        "site_live_fallback": {"zones": [{"destinations": US, "rule": {"type": "live"},
                                          "external_shipping_fallback": {"kind": "flat", "amount": 500}}]},
    },
}
SITE_OF = {"page_item": "site_item", "page_flat": "site_flat", "page_live": "site_live",
           "page_live_fallback": "site_live_fallback", "page_account": ""}


class Store:
    def __init__(self):
        self.rows = {}
        self.puts = 0

    def get(self, tenant_id, quote_id):
        return self.rows.get((tenant_id, quote_id))

    def put(self, record):
        self.puts += 1
        self.rows[(str(record["tenant_id"]), record["quote_id"])] = record


class Repo:
    def __init__(self, docs):
        self.docs = docs

    def get(self, tenant_id, doc_id):
        return self.docs.get(doc_id)


class Cipher:
    def decrypt(self, ref, **_kwargs):
        return "mock_key"


class Sites(unittest.TestCase):
    """Runs every call as a page of one of the Sites above."""

    def setUp(self):
        self.account = copy.deepcopy(ACCOUNT)
        self.store = Store()
        for target, value in (
                ("handlers.checkout._tenant_shipping_config", lambda tenant_id: self.account),
                ("stripe_link.domain.sites.site_id_of_page", lambda repo, tenant, page: SITE_OF[page]),
                ("stripe_link.repositories.documents.pages_repository", lambda mode=None: object())):
            patcher = patch(target, side_effect=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def quote(self, page, *, postal="80202", offer=None):
        response = shipping_quote(
            tenant_id="t1", offer_id="o1", product_id="flask", price_id="pr_flask", quantity="1",
            country="US", postal_code=postal, region="CO", mode="test", page_id=page,
            offers_repo=Repo({"o1": offer or OFFER}), products_repo=Repo(PRODUCTS),
            quotes_repo=self.store, secret_cipher=Cipher())
        return json.loads(response["body"])

    def config(self, page):
        return checkout._site_scoped(self.account, "t1", page, "test")

    def session(self, page, quoted, *, offer=None):
        """What Stripe would be told for this page's checkout, given the quote the buyer holds."""
        option = min(quoted["options"], key=lambda o: o["amount"])
        return build_checkout_payload(
            tenant_id="t1", offer=offer or OFFER, products_by_id=PRODUCTS,
            resolved={"items": [{"product_id": "flask", "price_id": "pr_flask", "quantity": 1,
                                 "unit_amount": 2000, "line_amount": 2000, "currency": "usd"}],
                      "subtotal": 2000, "currency": "usd"},
            success_url="https://x/s", cancel_url="https://x/c", shipping_config=self.config(page),
            ship_to_country="US", shipping_quote_id=quoted["quote_id"],
            shipping_service=option["service_token"], secret_cipher=Cipher(), quotes_repo=self.store)

    @staticmethod
    def charged(built):
        return [int(v) for k, v in sorted(built.items()) if k.endswith("[fixed_amount][amount]")]

    @staticmethod
    def amounts(quoted):
        return sorted({o["amount"] for o in quoted["options"]})


class TheSameCartOnDifferentSites(Sites):
    def test_each_site_gets_its_own_price_whatever_order_they_are_asked_in(self):
        carrier = self.amounts(self.quote("page_live"))
        self.assertNotIn(299, carrier)
        self.assertNotIn(700, carrier)
        for order in (("page_item", "page_flat", "page_live"), ("page_flat", "page_live", "page_item"),
                      ("page_live", "page_item", "page_flat", "page_live", "page_item")):
            self.store.rows.clear()
            seen = {page: self.amounts(self.quote(page)) for page in order}
            self.assertEqual(seen["page_item"], [299], order)
            self.assertEqual(seen["page_flat"], [700], order)
            self.assertEqual(seen["page_live"], carrier, order)

    def test_each_site_keeps_its_own_row(self):
        ids = {page: self.quote(page)["quote_id"] for page in SITE_OF}
        self.assertEqual(len(set(ids.values())), len(ids), ids)

    def test_the_reported_case_a_per_item_quote_is_not_served_as_carrier_rates(self):
        self.quote("page_item")
        live = self.quote("page_live")
        self.assertNotEqual(self.amounts(live), [299])

    def test_stripe_is_told_each_sites_own_amount(self):
        carrier = self.amounts(self.quote("page_live"))[0]
        for page, expected in (("page_item", 299), ("page_flat", 700), ("page_live", carrier)):
            self.assertEqual(self.charged(self.session(page, self.quote(page))), [expected], page)

    def test_a_site_with_no_rules_of_its_own_prices_as_the_account(self):
        # Nothing distinguishes them: same rules, same carrier, same warehouse, same answer.
        self.assertEqual(self.amounts(self.quote("page_account")), self.amounts(self.quote("page_live")))


class AQuoteFromAnotherSiteAtCheckout(Sites):
    def test_it_is_priced_again_under_this_sites_rules(self):
        from_item = self.quote("page_item")
        for page, expected in (("page_flat", 700),
                               ("page_live", self.amounts(self.quote("page_live"))[0])):
            built = self.session(page, from_item)
            self.assertEqual(self.charged(built), [expected], page)
            self.assertNotEqual(built.get("metadata[shipping_quote_id]"), from_item["quote_id"], page)

    def test_a_carrier_quote_is_not_charged_on_a_flat_site(self):
        self.assertEqual(self.charged(self.session("page_item", self.quote("page_live"))), [299])


class TheRulesChangeUnderAQuote(Sites):
    def edited(self, change):
        before = self.quote("page_live")
        change(self.account)
        return before, self.quote("page_live")

    def test_a_changed_zone_rule_is_a_new_quote(self):
        def to_flat(account):
            account["sites"]["site_live"]["zones"][0]["rule"] = {"type": "flat", "amount": 450}
        before, after = self.edited(to_flat)
        self.assertNotEqual(before["quote_id"], after["quote_id"])
        self.assertEqual(self.amounts(after), [450])
        self.assertEqual(self.charged(self.session("page_live", before)), [450], "the stale quote is not charged")

    def test_a_flat_rate_made_carrier_rated_is_rated(self):
        flat = self.quote("page_flat")
        self.account["sites"]["site_flat"]["zones"][0]["rule"] = {"type": "live"}
        after = self.quote("page_flat")
        self.assertNotEqual(self.amounts(after), [700])
        self.assertNotEqual(self.charged(self.session("page_flat", flat)), [700])

    def test_everything_a_price_is_made_from_is_a_new_quote(self):
        changes = {
            "ship-from address": lambda a: a["ship_from_address"].update(postal_code="10001", state="NY"),
            "boxes": lambda a: a["boxes"].append({"name": "Small", "length": 7, "width": 5, "height": 4}),
            "enabled services": lambda a: a["enabled_services"].append(
                {"service_token": "ups_3day", "label": "UPS 3 Day"}),
            "carrier account": lambda a: a["provider"].update(api_key_ref="ref_2"),
            "external fallback": lambda a: a["sites"]["site_live"]["zones"][0].update(
                external_shipping_fallback={"kind": "flat", "amount": 500}),
        }
        for name, change in changes.items():
            self.account = copy.deepcopy(ACCOUNT)
            before, after = self.edited(change)
            self.assertNotEqual(before["quote_id"], after["quote_id"], name)

    def test_the_offers_own_shipping_setting_is_a_new_quote(self):
        before = self.quote("page_live")
        free = dict(OFFER, shipping={"override": {"type": "flat", "amount": 100}})
        after = self.quote("page_live", offer=free)
        self.assertNotEqual(before["quote_id"], after["quote_id"])
        self.assertEqual(self.charged(self.session("page_live", before, offer=free)), [100])

    def test_what_does_not_price_a_parcel_keeps_the_quote(self):
        def touch(account):
            account["updated_at"] = 999
            account["provider"].update(connection_status="ok", last_tested_at=123)
            account["return_address"] = {"postal_code": "99999"}
            account["sites"]["site_item"]["zones"][0]["rule"]["amount"] = 1   # another Site's rule
        before, after = self.edited(touch)
        self.assertEqual(before["quote_id"], after["quote_id"])

    def test_the_same_settings_read_back_as_other_number_types_keep_the_quote(self):
        before = self.quote("page_flat")
        self.account["sites"]["site_flat"]["zones"][0]["rule"]["amount"] = Decimal("700")
        self.account["boxes"][0].update(length=Decimal("12"), empty_weight=Decimal("0.35"))
        self.assertEqual(self.quote("page_flat")["quote_id"], before["quote_id"])
        self.account["sites"]["site_flat"]["zones"][0]["rule"]["amount"] = 700.0
        self.assertEqual(self.quote("page_flat")["quote_id"], before["quote_id"])


class EntriesFromBeforeTheCorrection(Sites):
    def old_fingerprint(self, items, parcels):
        """The definition this replaces, reproduced: cart, parcels and destination only."""
        payload = {"offer": "o1",
                   "items": sorted([i["product_id"], i["price_id"], int(i["quantity"])] for i in items),
                   "parcels": sorted([f"{Decimal(str(p[k])):.2f}" for k in ("length", "width", "height", "weight")]
                                     + [str(p.get("template") or "")] for p in parcels),
                   "to": normalize_destination(TO)}
        return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def old_row(self, amount=299):
        items = [{"product_id": "flask", "price_id": "pr_flask", "quantity": 1}]
        parcels = checkout._quote_parcels(items, PRODUCTS, self.config("page_live"))
        fp = self.old_fingerprint(items, parcels)
        row = build_quote(quote_id=cache_id(tenant_id="t1", mode="test", cart_fingerprint=fp), tenant_id="t1",
                          mode="test", offer_id="o1", destination=TO, parcels=parcels, items=items,
                          options=[{"service_token": "ups_ground", "label": "UPS Ground", "amount": amount}],
                          source="zone", now=int(time.time()))
        row["fingerprint"] = fp
        row.pop("fingerprint_version", None)
        self.store.put(row)
        return row

    def test_the_version_is_part_of_the_fingerprint(self):
        self.assertEqual(FINGERPRINT_VERSION, 2)
        items = [{"product_id": "flask", "price_id": "pr_flask", "quantity": 1}]
        parcels = checkout._quote_parcels(items, PRODUCTS, self.config("page_live"))
        self.assertNotEqual(fingerprint(offer_id="o1", items=items, parcels=parcels, destination=TO),
                            self.old_fingerprint(items, parcels))

    def test_the_quote_endpoint_does_not_find_an_old_row(self):
        old = self.old_row()
        fresh = self.quote("page_live")
        self.assertNotEqual(fresh["quote_id"], old["quote_id"])
        self.assertNotEqual(self.amounts(fresh), [299])

    def test_a_buyer_still_holding_an_old_quote_is_priced_again(self):
        old = self.old_row()
        held = {"quote_id": old["quote_id"], "options": old["options"]}
        built = self.session("page_live", held)
        self.assertNotEqual(self.charged(built), [299])
        self.assertNotEqual(built.get("metadata[shipping_quote_id]"), old["quote_id"])

    def test_a_row_at_the_right_key_with_the_wrong_fingerprint_is_not_read_as_carrier_rates(self):
        fresh = self.quote("page_live")
        row = self.store.rows[("t1", fresh["quote_id"])]
        row["fingerprint"] = "something else"
        row["options"] = [dict(row["options"][0], amount=1)]
        self.assertEqual(self.amounts(self.quote("page_live")), self.amounts(fresh))


class WhatThePricingContextCovers(unittest.TestCase):
    def context(self, config=None, offer=None, units=None):
        return pricing_context(offer=offer or OFFER, config=config if config is not None else ACCOUNT,
                               units=units or {"platform": 1, "external": 0})

    def test_the_site_whose_rules_these_are(self):
        self.assertNotEqual(self.context(dict(ACCOUNT, effective_site="a")),
                            self.context(dict(ACCOUNT, effective_site="b")))

    def test_who_ships_how_many(self):
        self.assertNotEqual(self.context(units={"platform": 1, "external": 1}),
                            self.context(units={"platform": 2, "external": 0}))

    def test_no_config_and_no_offer_still_answer(self):
        self.assertEqual(pricing_context(offer=None, config=None), pricing_context(offer={}, config={}))

    def test_key_order_does_not_matter(self):
        self.assertEqual(self.context(dict(reversed(list(ACCOUNT.items())))), self.context())


class MixedSalesStayApart(Sites):
    def test_an_external_add_on_prices_by_this_sites_fallback_only(self):
        offer = dict(OFFER, funnel={"order_bumps": [{"product_id": "gadget", "price_id": "pr_gadget"}]})

        def ask(page):
            response = shipping_quote(
                tenant_id="t1", offer_id="o1", product_id="flask", price_id="pr_flask", quantity="1",
                country="US", postal_code="80202", region="CO", mode="test", page_id=page, bumps="pr_gadget",
                offers_repo=Repo({"o1": offer}), products_repo=Repo(PRODUCTS), quotes_repo=self.store,
                secret_cipher=Cipher())
            return json.loads(response["body"])

        with_fallback = ask("page_live_fallback")
        without = ask("page_live")
        self.assertEqual(without["needs"], "external_fallback")
        self.assertTrue(with_fallback["options"])
        self.assertEqual(ask("page_item")["options"][0]["amount"], 598)   # two things at $2.99
        self.assertEqual(ask("page_live_fallback")["options"], with_fallback["options"])


if __name__ == "__main__":
    unittest.main()
