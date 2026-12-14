"""Shipping Management, Stage 4 (plans/SHIPPING_MANAGEMENT.md §5.2-§5.5, §9.12): fulfilment.

1. TWO PARTS. An order's physical lines are the parcel we pack and the items shipped outside Junior Bay.
   A shipment says which it covers; the order is shipped when every part it has is covered.
2. EXTERNAL-ONLY orders wait for Mark shipped. Nothing asks for their size and no label can be bought.
3. THE LABEL ENDPOINT BELIEVES NOTHING but the order, the parcel number and the rate id. The parcel is
   re-packed, the rate must be one this server quoted for that parcel and that address, the cost is the
   stored rate's, and two requests cannot both reach the carrier.
4. AN UNHEARD PURCHASE is never retried blind. The carrier is asked what it holds.
5. MARK SHIPPED is guarded, records the part it covers under its own id, and cannot overwrite a label.
6. THE POSTCODE TOLERANCE: the greater of $2.00 or 25% of the comparable parcel rate.
7. A FOLLOW-ON PURCHASE whose shipping cannot be priced is refused before payment, never charged $0.
8. EVERY physical line of a renewal records who ships it, from the product as it is that day.
"""
import io
import json
import unittest
from contextlib import contextmanager
from datetime import date
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import handlers.shipping as shipping_module
import handlers.upsell as upsell_module
from handlers.orders import handler as orders_handler
from handlers.shipping import handler as shipping_handler
from handlers.stripe_webhook import catalog_shipping_by_stripe_id, order_line_items_from_invoice
from stripe_link.domain import follow_on_shipping, fulfilment, fulfilment_overdue, label_purchase
from stripe_link.domain.fulfilment_groups import group_parcels
from stripe_link.domain.shipping import manual_shipment_id, shipment_id_for
from stripe_link.domain.shipping_providers import (ProviderError, ProviderOutcomeUnknown, provider_for)
from stripe_link.repositories.documents import DynamoDocumentRepository

from tests.fakes import RowRepository
from tests.test_upsell_handler import (FakeCipher, FakeRepository, FakeStripeKeysRepository,
                                       FakeStripeOpener, load_fixture)

NOW = 1_800_000_000
ADDRESS = {"name": "Ada", "street1": "1 Main", "city": "Denver", "state": "CO", "postal_code": "80204",
           "country": "US"}
CONFIG = {
    "tenant_id": "t1", "enabled": True,
    "provider": {"name": "mock", "api_key_ref": "", "connection_status": "connected"},
    "ship_from_address": {"name": "Shop", "street1": "9 Elm", "city": "Denver", "state": "CO",
                          "postal_code": "80204", "country": "US", "email": "shop@example.com"},
    "boxes": [{"name": "Small", "length": 8, "width": 6, "height": 4, "empty_weight": 0.2}],
}


def product(product_id, name, *, management="platform", measured=True, kind="physical", ships=True):
    fulfillment = {"requires_shipping": ships}
    if management == "external":
        fulfillment["shipping_management"] = "external"       # and NO measurements: it must never need them
    elif measured:
        fulfillment.update(weight_lb=1, item_dimensions={"length_in": 4, "width_in": 3, "height_in": 2,
                                                         "weight_lb": 1})
    return {"product_id": product_id, "name": name, "stripe_product_id": f"prod_{product_id}",
            "product_type": kind, "fulfillment": fulfillment,
            "prices": [{"price_id": f"pr_{product_id}", "stripe_price_id": f"price_{product_id}"}]}


FLASK = product("flask", "Flask")
GADGET = product("gadget", "Gadget", management="external")
BARE = product("bare", "Unmeasured Mug", measured=False)
EBOOK = product("ebook", "Ebook", kind="digital", ships=False)
PRODUCTS = [FLASK, GADGET, BARE, EBOOK]
BY_ID = {p["product_id"]: p for p in PRODUCTS}
INDEX = fulfilment.product_index(PRODUCTS)


def line(product_id, quantity=1, **extra):
    return {"name": BY_ID[product_id]["name"], "quantity": quantity, "product_id": product_id,
            "stripe_product_id": f"prod_{product_id}", "price_id": f"pr_{product_id}", **extra}


def order(*lines, order_id="order_1", **over):
    return {"order_id": order_id, "tenant_id": "t1", "stripe_mode": "test", "payment_status": "paid",
            "status": "paid", "customer": {"name": "Ada", "email": "ada@example.com"},
            "shipping_address": dict(ADDRESS), "line_items": list(lines), **over}


MIXED = order(line("flask"), line("gadget", 2))
PLATFORM_ONLY = order(line("flask"))
EXTERNAL_ONLY = order(line("gadget"))


def state(an_order, shipments=None, group=None, products=None):
    products = products if products is not None else PRODUCTS
    return fulfilment.order_fulfilment_state(
        an_order, products_by_id={p["product_id"]: p for p in products},
        index=fulfilment.product_index(products), shipments=shipments or [], group=group)


def label(order_id="order_1", status="purchased", covers="platform", sequence=1, **extra):
    return {"shipment_id": shipment_id_for(order_id, sequence=sequence), "order_id": order_id,
            "tenant_id": "t1", "kind": "outbound", "status": status, "provider": {"name": "mock"},
            "updated_at": NOW, **({"covers": covers} if covers else {}), **extra}


def manual(order_id="order_1", covers="external", **extra):
    return {"shipment_id": manual_shipment_id(order_id, covers), "order_id": order_id, "tenant_id": "t1",
            "kind": "outbound", "status": "shipped", "provider": {"name": "manual"}, "covers": covers,
            "updated_at": NOW + 5, **extra}


# ------------------------------------------------------------------------------------------ the parts --

class TwoParts(unittest.TestCase):
    def test_an_external_only_order_awaits_shipment_and_asks_for_nothing(self):
        got = state(EXTERNAL_ONLY)
        self.assertEqual(got["status"], fulfilment.AWAITING_SHIPMENT)
        self.assertFalse(got["eligible"], "there is no label to buy")
        self.assertEqual(got["needs_measurement"], [], "an external product never needs a size")
        self.assertTrue(got["can_mark_shipped"])
        self.assertEqual(list(got["parts"]), ["external"])
        self.assertEqual(fulfilment.delivery_status(EXTERNAL_ONLY, got)["label"], "Awaiting shipment")

    def test_it_ships_anywhere_because_our_label_limits_are_not_its_supplier_s(self):
        canada = order(line("gadget"), shipping_address=dict(ADDRESS, country="CA"))
        self.assertEqual(state(canada)["status"], fulfilment.AWAITING_SHIPMENT)
        # ...where a parcel of ours to the same address still cannot be labelled.
        self.assertEqual(state(order(line("flask"), shipping_address=dict(ADDRESS, country="CA")))["status"],
                         fulfilment.NOT_SHIPPABLE)

    def test_a_mixed_order_is_ready_and_says_what_will_not_be_in_the_parcel(self):
        got = state(MIXED)
        self.assertEqual(got["status"], fulfilment.READY)
        self.assertTrue(got["eligible"])
        self.assertEqual(sorted(got["parts"]), ["external", "platform"])
        self.assertIn("Gadget", " ".join(got["reasons"]))

    def test_only_the_platform_items_are_packed(self):
        parcels = group_parcels([MIXED], products_by_id=BY_ID, boxes=CONFIG["boxes"], index=INDEX)
        self.assertEqual([p["packed_from"] for p in parcels], [["flask"]])

    def test_missing_dimensions_on_the_external_line_do_not_block_the_label(self):
        self.assertNotIn("item_dimensions", GADGET["fulfillment"])
        self.assertTrue(state(MIXED)["eligible"])

    def test_missing_dimensions_on_a_platform_line_still_do(self):
        got = state(order(line("bare"), line("gadget")))
        self.assertEqual(got["status"], fulfilment.NEEDS_INFO)
        self.assertEqual([item["product_id"] for item in got["needs_measurement"]], ["bare"])
        self.assertFalse(got["eligible"])

    def test_a_label_never_marks_the_external_items_shipped(self):
        got = state(MIXED, [label()])
        self.assertEqual(got["status"], fulfilment.PARTIALLY_SHIPPED)
        self.assertEqual(got["outstanding"], ["external"])
        self.assertFalse(got["eligible"], "the parcel has gone; nothing is left to label")
        self.assertTrue(got["can_mark_shipped"])
        self.assertTrue(got["parts"]["platform"]["shipped"])
        self.assertFalse(got["parts"]["external"]["shipped"])
        shown = fulfilment.delivery_status(MIXED, got)
        self.assertEqual(shown["label"], "Partially shipped")
        self.assertIn("Gadget", shown["note"])

    def test_label_then_manual_ships_the_order(self):
        self.assertEqual(state(MIXED, [label(), manual()])["status"], fulfilment.SHIPPED)

    def test_manual_then_label_ships_the_order_too(self):
        after_manual = state(MIXED, [manual()])
        self.assertEqual(after_manual["status"], fulfilment.PARTIALLY_SHIPPED)
        self.assertEqual(after_manual["outstanding"], ["platform"])
        self.assertTrue(after_manual["eligible"], "the parcel can still be labelled")
        self.assertEqual(state(MIXED, [manual(), label()])["status"], fulfilment.SHIPPED)

    def test_marking_everything_by_hand_ships_it_in_one(self):
        self.assertEqual(state(MIXED, [manual(covers="all")])["status"], fulfilment.SHIPPED)

    def test_a_shipment_from_before_parts_existed_covers_everything(self):
        legacy = label(covers="")
        self.assertNotIn("covers", legacy)
        self.assertEqual(fulfilment.shipment_covers(legacy), "all")
        self.assertEqual(state(MIXED, [legacy])["status"], fulfilment.SHIPPED)
        self.assertEqual(state(PLATFORM_ONLY, [legacy])["status"], fulfilment.SHIPPED)

    def test_held_rates_are_not_a_shipment(self):
        got = state(PLATFORM_ONLY, [label(status="draft")])
        self.assertEqual(got["status"], fulfilment.READY)
        self.assertIsNone(got["shipment"])
        self.assertTrue(got["can_mark_shipped"])

    def test_a_return_label_does_not_ship_an_order(self):
        returned = dict(label(), kind="return")
        self.assertEqual(state(PLATFORM_ONLY, [returned])["status"], fulfilment.READY)

    def test_an_order_of_things_that_are_not_posted_is_not_ready_to_ship(self):
        """D7: a download with an address on it read "Ready to ship"."""
        got = state(order(line("ebook")))
        self.assertEqual(got["status"], fulfilment.NOT_SHIPPABLE)
        self.assertFalse(got["eligible"])

    def test_the_parts_are_read_across_the_orders_that_ship_together(self):
        """A follow-on purchase is its own order and rides in the same box. Its label is filed under the
        first order, so the follow-on order must read as shipped when that label is bought."""
        parent = order(line("flask"), order_id="order_cs_1", session_id="cs_1")
        child = order(line("gadget"), order_id="order_cs_1_upsell_1", session_id="cs_1")
        group = [parent, child]
        self.assertEqual(sorted(state(parent, group=group)["parts"]), ["external", "platform"])
        bought = [label(order_id="order_cs_1")]
        for member in group:
            self.assertEqual(state(member, bought, group=group)["status"], fulfilment.PARTIALLY_SHIPPED)
        both = bought + [manual(order_id="order_cs_1")]
        for member in group:
            self.assertEqual(state(member, both, group=group)["status"], fulfilment.SHIPPED)


class TheOrderKeepsItsAnswer(unittest.TestCase):
    def test_switching_the_product_afterwards_does_not_move_a_recorded_line(self):
        sold_external = order(line("flask", shipping_management="external"))
        self.assertEqual(state(sold_external)["status"], fulfilment.AWAITING_SHIPMENT)
        sold_platform = order(line("gadget", shipping_management="platform"))
        self.assertEqual(list(state(sold_platform)["parts"]), ["platform"])

    def test_an_order_from_before_the_record_existed_follows_the_product_as_it_always_did(self):
        old = order({"name": "Flask", "quantity": 1, "stripe_product_id": "prod_flask"})
        self.assertNotIn("shipping_management", old["line_items"][0])
        self.assertEqual(state(old)["status"], fulfilment.READY)
        self.assertEqual(state(old, [label(covers="")])["status"], fulfilment.SHIPPED)

    def test_the_ships_alone_box_is_read_where_it_is_stored(self):
        """D5: the gate looked one level up, found nothing, and the exception never applied."""
        boxed = product("boxed", "Kettlebell", measured=False)
        boxed["fulfillment"].update(ships_alone=True, weight_lb=20,
                                    dimensions={"length_in": 10, "width_in": 8, "height_in": 6})
        got = state(order(line_for(boxed)), products=[boxed])
        self.assertEqual(got["status"], fulfilment.READY)


def line_for(a_product):
    return {"name": a_product["name"], "quantity": 1, "product_id": a_product["product_id"]}


class TheShipDatePromise(unittest.TestCase):
    """§5.4: the promise was made from OUR handling time, so it is kept when our parcel ships."""

    ORDER = {"order_id": "o", "status": "paid", "delivery_estimate": {"ships_on": "2026-12-01"}}
    TODAY = date(2026, 12, 10)

    def test_the_external_part_shipping_does_not_keep_it(self):
        self.assertFalse(fulfilment_overdue.has_shipped(manual()))
        self.assertTrue(fulfilment_overdue.is_overdue(self.ORDER, manual(), self.TODAY))

    def test_the_platform_part_shipping_does(self):
        for shipment in (label(), manual(covers="platform"), manual(covers="all"), label(covers="")):
            self.assertFalse(fulfilment_overdue.is_overdue(self.ORDER, shipment, self.TODAY), shipment)

    def test_the_order_s_answer_is_not_its_newest_row_s(self):
        newest_is_a_quote = [label(), dict(label(status="draft", sequence=2), updated_at=NOW + 99)]
        self.assertEqual(fulfilment_overdue.promise_keeper(newest_is_a_quote)["status"], "purchased")
        newest_is_external = [label(), manual()]
        self.assertTrue(fulfilment_overdue.has_shipped(fulfilment_overdue.promise_keeper(newest_is_external)))
        self.assertIsNone(fulfilment_overdue.promise_keeper([label(status="draft")]))


# ------------------------------------------------------------------------------------ label endpoints --

class Cipher:
    @staticmethod
    def decrypt(ref, **kwargs):
        return ""


class World:
    """One tenant's orders, catalogue and shipments, and the two label endpoints over them."""

    def __init__(self, *orders, products=None):
        self.orders = RowRepository(list(orders) or [PLATFORM_ONLY])
        self.products = RowRepository(products if products is not None else PRODUCTS, key="product_id")
        self.shipments = RowRepository(key="shipment_id")
        self.sent = []
        self.now = NOW

    def call(self, action, body, tenant="t1"):
        result = shipping_handler(
            {"httpMethod": "POST", "resource": f"/shipping/{action}",
             "queryStringParameters": {"tenant_id": tenant}, "body": json.dumps(body)},
            None, repository=RowRepository([CONFIG], key="tenant_id"), secret_cipher=Cipher(),
            products_repo=self.products, orders_repo=self.orders, shipments_repo=self.shipments,
            user_profiles_repo=RowRepository(), mailer_send=lambda **kw: self.sent.append(kw),
            now_fn=lambda: self.now)
        return result["statusCode"], json.loads(result["body"])

    def rates(self, order_id="order_1", **body):
        return self.call("rates", {"order_id": order_id, **body})

    def buy(self, order_id="order_1", rate_id="mock_rate_usps", **body):
        return self.call("labels", {"order_id": order_id, "rate_id": rate_id, **body})

    def ship(self, order_id="order_1", **body):
        result = orders_handler(
            {"httpMethod": "POST", "pathParameters": {"order_id": order_id},
             "queryStringParameters": {"tenant_id": "t1"}, "body": json.dumps(body)},
            None, repository=self.orders, shipments_repo=self.shipments, products_repo=self.products,
            user_profiles_repo=RowRepository(), mailer_send=lambda **kw: self.sent.append(kw),
            now_fn=lambda: self.now)
        return result["statusCode"], json.loads(result["body"])

    def row(self, shipment_id=None):
        return self.shipments.get("t1", shipment_id or shipment_id_for("order_1"))

    def bought(self):
        return [r for r in self.shipments.rows if r.get("status") == "purchased"]


@contextmanager
def carrier(**methods):
    """The mock provider with some of its calls replaced, and a count of every purchase attempted."""
    original = shipping_module.provider_for
    calls = {"buy": 0, "find": 0}

    def patched(name, api_key):
        provider = original(name, api_key)
        real_buy = provider.buy_label

        def buy(**kwargs):
            calls["buy"] += 1
            return (methods.get("buy") or real_buy)(**kwargs)

        def find(**kwargs):
            calls["find"] += 1
            return (methods.get("find") or provider.__class__.find_label.__get__(provider))(**kwargs)

        provider.buy_label, provider.find_label = buy, find
        return provider

    shipping_module.provider_for = patched
    try:
        yield calls
    finally:
        shipping_module.provider_for = original


class WhatTheLabelEndpointRefuses(unittest.TestCase):
    def test_an_order_shipped_entirely_outside_junior_bay(self):
        """A direct API call is told exactly what the screen is told."""
        world = World(EXTERNAL_ONLY)
        for status, body in (world.rates(), world.buy()):
            self.assertEqual((status, body["error"]), (409, "external_fulfilment"))
        self.assertEqual(world.shipments.rows, [])

    def test_unconfirmed_refunded_and_cancelled_orders(self):
        for change, code in (({"payment_status": "unpaid", "status": "pending"}, "payment_not_confirmed"),
                             ({"payment_status": "refunded", "status": "refunded"}, None),
                             ({"payment_status": "cancelled", "status": "cancelled"}, None)):
            world = World(dict(PLATFORM_ONLY, **change))
            for status, body in (world.rates(), world.buy()):
                self.assertEqual(status, 409, change)
                if code:
                    self.assertEqual(body["error"], code)
            self.assertEqual(world.shipments.rows, [], change)

    def test_an_unmeasured_platform_item_at_the_endpoint_not_only_on_the_screen(self):
        """D1: the purchase checked payment and the address, and trusted the screen for the rest."""
        world = World(order(line("bare")))
        for status, body in (world.rates(), world.buy()):
            self.assertEqual((status, body["error"]), (409, "needs_measurement"))

    def test_a_parcel_the_server_did_not_pack(self):
        """D2: any parcel number was accepted, and each minted a fresh shipment id."""
        world = World()
        world.rates()
        for index in (1, 7, -1, "x"):
            status, body = world.buy(parcel_index=index)
            self.assertEqual((status, body["error"]), (409, "no_such_parcel"), index)
        self.assertEqual(world.rates(parcel_index=3)[1]["error"], "no_such_parcel")
        self.assertEqual([r["shipment_id"] for r in world.shipments.rows], [shipment_id_for("order_1")])

    def test_a_purchase_with_no_rates_on_file(self):
        world = World()
        status, body = world.buy()
        self.assertEqual((status, body["error"]), (409, "rate_not_quoted"))

    def test_a_rate_this_server_did_not_quote(self):
        world = World()
        world.rates()
        with carrier() as calls:
            status, body = world.buy(rate_id="rate_from_somewhere_else")
        self.assertEqual((status, body["error"]), (409, "rate_not_quoted"))
        self.assertEqual(calls["buy"], 0)

    def test_an_address_that_changed_after_the_rates_were_quoted(self):
        world = World()
        world.rates()
        world.orders.rows[0] = dict(PLATFORM_ONLY, shipping_address=dict(ADDRESS, postal_code="10001",
                                                                         city="New York", state="NY"))
        status, body = world.buy()
        self.assertEqual((status, body["error"]), (409, "rate_address_changed"))

    def test_a_parcel_that_changed_after_the_rates_were_quoted(self):
        world = World()
        world.rates()
        heavier = dict(FLASK, fulfillment=dict(FLASK["fulfillment"], weight_lb=9, item_dimensions=dict(
            FLASK["fulfillment"]["item_dimensions"], weight_lb=9)))
        world.products.put(heavier)
        status, body = world.buy()
        self.assertEqual((status, body["error"]), (409, "rate_parcel_changed"))

    def test_rates_that_have_expired(self):
        world = World()
        world.rates()
        world.now = NOW + label_purchase.RATE_TTL_SECONDS + 1
        status, body = world.buy()
        self.assertEqual((status, body["error"]), (409, "rate_expired"))
        # Asking again is all it takes.
        world.rates()
        self.assertEqual(world.buy()[0], 201)

    def test_another_tenant_cannot_reach_the_order_at_all(self):
        world = World()
        world.rates()
        status, body = world.call("labels", {"order_id": "order_1", "rate_id": "mock_rate_usps"}, tenant="t2")
        self.assertEqual((status, body["error"]), (404, "order_not_found"))
        self.assertEqual(world.call("rates", {"order_id": "order_1"}, tenant="t2")[0], 404)
        self.assertEqual(world.bought(), [])


class TheBindingItself(unittest.TestCase):
    """`bound_rate`, without a handler: each thing a stored rate is tied to, broken one at a time."""

    def draft(self, **over):
        parcel = {"length": 8, "width": 6, "height": 4, "weight": 1.2, "packed_from": ["flask"]}
        made = label_purchase.build_draft(
            order=PLATFORM_ONLY, shipment_id="shp_order_1_outbound_1", sequence=1,
            from_address=CONFIG["ship_from_address"], parcel=parcel, now=NOW, items=[],
            rates=[{"rate_id": "r1", "amount": 812, "currency": "usd", "service_token": "usps_ground"}])
        made.update(over)
        return made, parcel

    def bind(self, draft, parcel, over=None):
        over = over or {}
        args = {"tenant_id": "t1", "order_id": "order_1", "shipment_id": "shp_order_1_outbound_1",
                "parcel": parcel, "to_address": ADDRESS, "rate_id": "r1", "now": NOW + 10, **over}
        return label_purchase.bound_rate(draft, **args)

    def test_a_good_rate_comes_back_with_its_stored_price(self):
        draft, parcel = self.draft()
        self.assertEqual(self.bind(draft, parcel)["amount"], 812)

    def test_each_binding(self):
        draft, parcel = self.draft()
        for over, code in (({"tenant_id": "t2"}, "rate_not_for_order"),
                           ({"order_id": "order_2"}, "rate_not_for_order"),
                           ({"shipment_id": "shp_order_1_outbound_2"}, "rate_not_for_order"),
                           ({"rate_id": "r9"}, "rate_not_quoted"),
                           ({"now": NOW + label_purchase.RATE_TTL_SECONDS}, "rate_expired"),
                           ({"to_address": dict(ADDRESS, street1="2 Main")}, "rate_address_changed"),
                           ({"parcel": dict(parcel, weight=3)}, "rate_parcel_changed"),
                           ({"parcel": dict(parcel, packed_from=["flask", "flask"])}, "rate_parcel_changed")):
            with self.assertRaises(label_purchase.RateRefused) as refused:
                self.bind(draft, parcel, over)
            self.assertEqual(refused.exception.code, code, over)

    def test_rates_for_the_external_part_do_not_exist(self):
        draft, parcel = self.draft(covers="external")
        with self.assertRaises(label_purchase.RateRefused):
            self.bind(draft, parcel)

    def test_a_row_that_is_no_longer_a_draft_holds_no_rates(self):
        for status in ("purchasing", "purchased", "failed", "shipped"):
            draft, parcel = self.draft(status=status)
            with self.assertRaises(label_purchase.RateRefused):
                self.bind(draft, parcel)


class WhatTheServerDecides(unittest.TestCase):
    def test_the_cost_is_the_stored_rate_s_whatever_the_request_says(self):
        """D4: the cost came from the request and went on to the ledger."""
        world = World()
        quoted = next(r for r in world.rates()[1]["rates"] if r["rate_id"] == "mock_rate_usps")
        status, body = world.buy(amount=1, currency="eur")
        self.assertEqual(status, 201)
        self.assertEqual(body["shipment"]["cost"], {"amount": quoted["amount"], "currency": "usd"})

    def test_the_parcel_is_the_server_s_whatever_the_request_says(self):
        world = World()
        packed = world.rates()[1]["parcel"]
        _, body = world.buy(parcel={"length": 1, "width": 1, "height": 1, "weight": 0.01})
        self.assertEqual(body["shipment"]["parcel"]["packed_from"], packed["packed_from"])
        self.assertEqual(body["shipment"]["parcel"]["weight"], packed["weight"])

    def test_a_label_records_that_it_covers_the_platform_items_and_which(self):
        world = World(MIXED)
        world.rates()
        _, body = world.buy()
        self.assertEqual(body["shipment"]["covers"], "platform")
        self.assertEqual(body["shipment"]["items"], [{"product_id": "flask", "quantity": 1, "price_id": "pr_flask"}])
        self.assertEqual(len(world.sent), 1)

    def test_the_shipment_is_keyed_on_the_first_order_whichever_was_named(self):
        """Keyed on the order in the request, one parcel could be bought once per order in its group."""
        parent = order(line("flask"), order_id="order_cs_1", session_id="cs_1")
        child = order(line("flask"), order_id="order_cs_1_upsell_1", session_id="cs_1")
        world = World(parent, child)
        world.rates("order_cs_1_upsell_1")
        status, body = world.buy("order_cs_1_upsell_1")
        self.assertEqual(status, 201)
        self.assertEqual(body["shipment"]["shipment_id"], shipment_id_for("order_cs_1"))
        again = world.buy("order_cs_1")
        self.assertTrue(again[1].get("already_bought"))
        self.assertEqual(len(world.bought()), 1)

    def test_each_parcel_of_several_has_its_own_label(self):
        big = dict(FLASK, fulfillment=dict(FLASK["fulfillment"], item_dimensions={
            "length_in": 7, "width_in": 5, "height_in": 3, "weight_lb": 1}))
        world = World(order(line("flask", 2)), products=[big])
        first = world.rates(parcel_index=0)[1]
        self.assertEqual(first["parcel_count"], 2)
        self.assertEqual(world.buy(parcel_index=0)[0], 201)
        # The first label does not make the second parcel "already shipped".
        self.assertEqual(world.rates(parcel_index=1)[0], 200)
        self.assertEqual(world.buy(parcel_index=1)[0], 201)
        self.assertEqual(sorted(r["shipment_id"] for r in world.bought()),
                         [shipment_id_for("order_1", sequence=1), shipment_id_for("order_1", sequence=2)])


class OneLabelNotTwo(unittest.TestCase):
    def test_a_second_click_gets_the_first_label(self):
        world = World()
        world.rates()
        with carrier() as calls:
            first = world.buy()
            second = world.buy()
        self.assertEqual(first[0], 201)
        self.assertTrue(second[1]["already_bought"])
        self.assertEqual(second[1]["shipment"]["tracking_number"], first[1]["shipment"]["tracking_number"])
        self.assertEqual(calls["buy"], 1)
        self.assertEqual(len(world.sent), 1, "and the buyer is emailed once")

    def test_of_two_requests_at_once_only_one_reaches_the_carrier(self):
        """D9: the claim was an unconditional write, so both could proceed. The second request arrives
        while the first is still at the carrier."""
        world = World()
        world.rates()
        during = {}

        def slow_buy(**kwargs):
            during["second"] = world.buy()                 # lands while the first is still buying
            return provider_for("mock", "").buy_label(**kwargs)

        with carrier(buy=slow_buy) as calls:
            first = world.buy()
        self.assertEqual(first[0], 201)
        self.assertEqual((during["second"][0], during["second"][1]["error"]), (409, "purchase_in_progress"))
        self.assertEqual(calls["buy"], 1)
        self.assertEqual(len(world.bought()), 1)

    def test_asking_for_rates_cannot_disturb_a_purchase_or_a_label(self):
        world = World()
        world.rates()
        world.shipments.put(dict(world.row(), status="purchasing", claimed_at=NOW))
        self.assertEqual(world.rates()[1]["error"], "purchase_in_progress")
        self.assertEqual(world.row()["status"], "purchasing")
        world.shipments.put(dict(world.row(), status="purchased"))
        self.assertEqual(world.rates()[1]["error"], "already_bought")

    def test_the_claim_is_a_conditional_write(self):
        """Against the real repository's request, since no fake can prove DynamoDB's condition."""
        seen = {}

        class Table:
            def put_item(self, **kwargs):
                seen.update(kwargs)

        repo = DynamoDocumentRepository("jb-test-shipments", document_type="shipment",
                                        id_field="shipment_id", table=Table(), mode="test", mode_scoped=True)
        self.assertTrue(repo.put_if_status({"tenant_id": "t1", "shipment_id": "s1", "status": "purchasing"},
                                           allowed=("draft",)))
        self.assertEqual(seen["ConditionExpression"], "#status IN (:s0)")
        self.assertEqual(seen["ExpressionAttributeValues"], {":s0": "draft"})
        self.assertEqual(seen["ExpressionAttributeNames"], {"#status": "status"})
        repo.put_if_status({"tenant_id": "t1", "shipment_id": "s1", "status": "draft"},
                           allowed=("draft", "failed"), allow_absent=True)
        self.assertEqual(seen["ConditionExpression"], "attribute_not_exists(PK) OR #status IN (:s0, :s1)")

        class Refusing:
            def put_item(self, **kwargs):
                raise RuntimeError("ConditionalCheckFailedException")

        lost = DynamoDocumentRepository("jb-test-shipments", document_type="shipment",
                                        id_field="shipment_id", table=Refusing(), mode="test", mode_scoped=True)
        self.assertFalse(lost.put_if_status({"tenant_id": "t1", "shipment_id": "s1"}, allowed=("draft",)))


class AnUnheardPurchase(unittest.TestCase):
    """The carrier may have sold the label and the reply was lost. It is never bought again blind."""

    def timed_out(self):
        world = World()
        world.rates()

        def lost(**kwargs):
            raise ProviderOutcomeUnknown("Shippo did not answer in time (TimeoutError).")

        with carrier(buy=lost):
            status, body = world.buy()
        self.assertEqual((status, body["error"]), (409, "purchase_held"))
        row = world.row()
        self.assertEqual(row["status"], "purchasing", "not failed: the label may exist")
        self.assertTrue(row["reconciliation"]["needed"])
        self.assertEqual(row["chosen_rate"]["rate_id"], "mock_rate_usps")
        return world

    def test_the_carrier_has_the_label_so_the_retry_returns_that_label(self):
        world = self.timed_out()
        held = {"state": "bought", "provider": "mock", "provider_transaction_id": "txn_first",
                "label_url": "https://example.invalid/first.pdf", "tracking_number": "FIRST123",
                "tracking_url": "https://example.invalid/t", "label_format": "PDF"}
        with carrier(find=lambda **kw: dict(held)) as calls:
            status, body = world.buy()
            again = world.buy()
        self.assertEqual(status, 200)
        self.assertTrue(body["already_bought"])
        self.assertEqual(body["shipment"]["tracking_number"], "FIRST123")
        self.assertEqual(body["shipment"]["provider"]["transaction_id"], "txn_first")
        self.assertEqual(body["shipment"]["shipment_id"], shipment_id_for("order_1"), "no new id is minted")
        self.assertEqual(calls["buy"], 0, "nothing is bought on a retry")
        self.assertEqual(again[1]["shipment"]["tracking_number"], "FIRST123")
        # The price is still the one this server quoted.
        self.assertEqual(body["shipment"]["cost"]["amount"], world.row()["chosen_rate"]["amount"])
        self.assertEqual(len(world.sent), 1, "the buyer hears about it once it is known")

    def test_the_carrier_cannot_be_asked_so_it_is_held_and_nothing_is_bought(self):
        world = self.timed_out()

        def unreachable(**kwargs):
            raise ProviderError("Could not reach Shippo")

        with carrier(find=unreachable) as calls:
            for _ in range(3):
                status, body = world.buy()
                self.assertEqual((status, body["error"]), (409, "purchase_held"))
        self.assertEqual(calls["buy"], 0)
        self.assertEqual(world.row()["status"], "purchasing")
        self.assertEqual(world.row()["shipment_id"], shipment_id_for("order_1"))
        self.assertEqual(world.bought(), [])

    def test_the_carrier_is_still_working_on_it(self):
        world = self.timed_out()
        with carrier(find=lambda **kw: {"state": "pending"}) as calls:
            world.now = NOW + 10_000                       # however long it has been
            status, body = world.buy()
        self.assertEqual((status, body["error"]), (409, "purchase_in_progress"))
        self.assertEqual(calls["buy"], 0)

    def test_the_carrier_lists_nothing_which_is_not_proof_that_nothing_was_bought(self):
        """A listing can lag a purchase. The claim is kept however long it has been, nothing is bought,
        and after the settle window the merchant is told a person has to look (author, 2026-12-10)."""
        world = self.timed_out()
        with carrier(find=lambda **kw: {"state": "none"}) as calls:
            status, body = world.buy()
            self.assertEqual((status, body["error"]), (409, "purchase_held"))
            for later in (label_purchase.SETTLE_SECONDS, 86_400, 30 * 86_400):
                world.now = NOW + later
                status, body = world.buy()
                self.assertEqual((status, body["error"]), (409, "purchase_unresolved"), later)
                self.assertIn("carrier account", body["message"])
                # Not released: rates cannot be re-quoted over it, and it cannot be marked shipped around.
                self.assertEqual(world.rates()[1]["error"], "purchase_in_progress")
                self.assertEqual(world.ship()[1]["error"], "purchase_in_progress")
        row = world.row()
        self.assertEqual((calls["buy"], row["status"]), (0, "purchasing"))
        self.assertEqual((row["reconciliation"]["state"], row["reconciliation"]["checks"]), ("unresolved", 4))
        self.assertEqual(world.bought(), [])

    def test_and_the_label_is_adopted_the_moment_the_carrier_does_list_it(self):
        world = self.timed_out()
        with carrier(find=lambda **kw: {"state": "none"}):
            world.now = NOW + 86_400
            self.assertEqual(world.buy()[1]["error"], "purchase_unresolved")
        late = {"state": "bought", "provider": "mock", "provider_transaction_id": "txn_late",
                "label_url": "https://example.invalid/l.pdf", "tracking_number": "LATE1", "tracking_url": "",
                "label_format": "PDF"}
        with carrier(find=lambda **kw: dict(late)) as calls:
            status, body = world.buy()
        self.assertEqual((status, body["shipment"]["tracking_number"], calls["buy"]), (200, "LATE1", 0))
        self.assertNotIn("reconciliation", world.row())

    def test_a_request_that_may_simply_not_have_finished_is_in_progress(self):
        """Claimed, never flagged, and seconds old: the first request is probably still at the carrier."""
        world = World()
        world.rates()
        world.shipments.put(dict(world.row(), status="purchasing", claimed_at=NOW,
                                 chosen_rate={"rate_id": "mock_rate_usps", "amount": 650}))
        with carrier(find=lambda **kw: {"state": "none"}) as calls:
            world.now = NOW + label_purchase.SETTLE_SECONDS - 1
            status, body = world.buy()
        self.assertEqual((status, body["error"], calls["buy"]), (409, "purchase_in_progress", 0))

    def test_only_a_failure_the_carrier_has_on_record_releases_the_claim(self):
        world = self.timed_out()
        with carrier(find=lambda **kw: {"state": "failed", "detail": "Recipient address invalid"}) as calls:
            status, body = world.buy()
            self.assertEqual((status, body["error"]), (409, "purchase_not_completed"))
            row = world.row()
            self.assertEqual((calls["buy"], row["status"]), (0, "failed"))
            self.assertIn("Recipient address invalid", json.dumps(row))
            # Released, not retried: the tenant asks for rates again and buys from those.
            self.assertEqual(world.rates()[0], 200)
            self.assertEqual(world.buy()[0], 201)
        self.assertEqual((calls["buy"], len(world.bought())), (1, 1))

    def test_a_refusal_is_a_failure_and_says_why(self):
        world = World()
        world.rates()

        def refused(**kwargs):
            raise ProviderError("Address is invalid")

        with carrier(buy=refused):
            status, body = world.buy()
        self.assertEqual(status, 502)
        self.assertIn("Address is invalid", body["message"])
        self.assertEqual(world.row()["status"], "failed")

    def test_marking_it_shipped_by_hand_waits_for_the_purchase(self):
        world = self.timed_out()
        status, body = world.ship()
        self.assertEqual((status, body["error"]), (409, "purchase_in_progress"))


class WhatShippoIsAskedAndWhatItsAnswersMean(unittest.TestCase):
    """The adapter, without the network."""

    def provider(self, response=None, error=None, captured=None):
        @contextmanager
        def opener(request, timeout=None):
            if captured is not None:
                captured["url"] = request.full_url
                captured["body"] = json.loads(request.data.decode()) if request.data else None
            if error is not None:
                raise error
            yield io.BytesIO(json.dumps(response).encode())

        return provider_for("shippo", "shippo_test_key", opener=opener)

    def test_a_reply_that_never_came_is_unknown_not_failed(self):
        for error in (TimeoutError("timed out"), URLError("reset"), ConnectionResetError("reset"),
                      HTTPError("u", 503, "unavailable", {}, io.BytesIO(b"{}"))):
            with self.assertRaises(ProviderOutcomeUnknown, msg=repr(error)):
                self.provider(error=error).buy_label(rate_id="r1")

    def test_a_no_is_a_no(self):
        for kwargs in ({"error": HTTPError("u", 400, "bad", {}, io.BytesIO(b'{"detail": "bad rate"}'))},
                       {"response": {"status": "ERROR", "messages": [{"text": "Address is invalid"}]}}):
            with self.assertRaises(ProviderError) as caught:
                self.provider(**kwargs).buy_label(rate_id="r1")
            self.assertNotIsInstance(caught.exception, ProviderOutcomeUnknown)

    def test_a_purchase_still_being_made_is_unknown(self):
        for status in ("QUEUED", "WAITING"):
            with self.assertRaises(ProviderOutcomeUnknown):
                self.provider(response={"status": status}).buy_label(rate_id="r1")

    def test_a_timeout_while_only_asking_for_rates_is_an_ordinary_error(self):
        with self.assertRaises(ProviderError) as caught:
            self.provider(error=TimeoutError("timed out")).rates(from_address={}, to_address={}, parcel={})
        self.assertNotIsInstance(caught.exception, ProviderOutcomeUnknown)

    def test_our_shipment_id_rides_along_on_the_purchase(self):
        captured = {}
        self.provider(response={"status": "SUCCESS", "object_id": "t"}, captured=captured).buy_label(
            rate_id="r1", idempotency_key="shp_order_1_outbound_1")
        self.assertEqual(captured["body"]["metadata"], "shp_order_1_outbound_1")
        self.assertEqual(captured["body"]["rate"], "r1")

    def test_what_it_holds_is_asked_by_rate(self):
        captured = {}
        found = self.provider(response={"results": [
            {"rate": "r1", "status": "SUCCESS", "object_id": "txn_1", "tracking_number": "9400",
             "label_url": "https://s/l.pdf"}]}, captured=captured).find_label(rate_id="r1")
        self.assertIn("/transactions?rate=r1", captured["url"])
        self.assertEqual((found["state"], found["provider_transaction_id"], found["tracking_number"]),
                         ("bought", "txn_1", "9400"))

    def test_a_label_for_some_other_rate_is_never_adopted(self):
        """A filter that was ignored would hand back the account's newest labels."""
        provider = self.provider(response={"results": [
            {"rate": "r_other", "status": "SUCCESS", "object_id": "txn_x"},
            {"rate": {"object_id": "r_another"}, "status": "SUCCESS", "object_id": "txn_y"}]})
        self.assertEqual(provider.find_label(rate_id="r1"), {"state": "none"})

    def test_pending_refunded_and_absent(self):
        self.assertEqual(self.provider(response={"results": [{"rate": {"object_id": "r1"}, "status": "QUEUED"}]})
                         .find_label(rate_id="r1"), {"state": "pending"})
        failed = self.provider(response={"results": [
            {"rate": "r1", "status": "ERROR", "messages": [{"text": "Address invalid"}]}]}).find_label(rate_id="r1")
        self.assertEqual(failed, {"state": "failed", "detail": "Address invalid"})
        # A record that is neither a label, nor in flight, nor a plain failure settles nothing.
        self.assertEqual(self.provider(response={"results": [{"rate": "r1", "status": "REFUNDPENDING"}]})
                         .find_label(rate_id="r1"), {"state": "none"})
        # A failed attempt beside a successful one is a label.
        both = self.provider(response={"results": [{"rate": "r1", "status": "ERROR"},
                                                   {"rate": "r1", "status": "SUCCESS", "object_id": "t9"}]})
        self.assertEqual(both.find_label(rate_id="r1")["state"], "bought")
        self.assertEqual(self.provider(response={"results": []}).find_label(rate_id="r1"), {"state": "none"})

    def test_not_being_able_to_ask_is_not_an_answer(self):
        with self.assertRaises(ProviderError):
            self.provider(error=URLError("down")).find_label(rate_id="r1")


# ----------------------------------------------------------------------------------- the two sequences --

class MixedOrdersEndToEnd(unittest.TestCase):
    def current(self, world):
        return state(world.orders.rows[0], world.shipments.list_for_tenant("t1"))

    def test_label_first_then_the_external_part_by_hand(self):
        world = World(MIXED)
        world.rates()
        self.assertEqual(world.buy()[0], 201)
        self.assertEqual(self.current(world)["status"], fulfilment.PARTIALLY_SHIPPED)
        # Nothing left to label, and the endpoint says so.
        self.assertEqual(world.rates()[1]["error"], "already_bought")

        status, body = world.ship(carrier="ups", tracking_number="1Z999")
        self.assertEqual(status, 201)
        self.assertEqual(body["shipment"]["covers"], "external")
        self.assertEqual(body["shipment"]["shipment_id"], manual_shipment_id("order_1", "external"))
        self.assertEqual([item["product_id"] for item in body["shipment"]["items"]], ["gadget"])
        self.assertEqual(self.current(world)["status"], fulfilment.SHIPPED)
        # The label's row is untouched: its tracking number and its cost are still there.
        label_row = world.row()
        self.assertEqual(label_row["status"], "purchased")
        self.assertTrue(label_row["label_url"] and label_row["cost"]["amount"])
        # One email per part, and the second names what is in it.
        self.assertEqual(len(world.sent), 2)
        self.assertIn("Gadget", world.sent[1]["text"])

    def test_the_external_part_by_hand_first_then_the_label(self):
        world = World(MIXED)
        status, body = world.ship(covers="external")
        self.assertEqual((status, body["shipment"]["covers"]), (201, "external"))
        self.assertEqual(self.current(world)["status"], fulfilment.PARTIALLY_SHIPPED)

        self.assertEqual(world.rates()[0], 200, "an earlier shipment no longer blocks the label")
        self.assertEqual(world.buy()[0], 201)
        self.assertEqual(self.current(world)["status"], fulfilment.SHIPPED)
        self.assertEqual(sorted(r["shipment_id"] for r in world.shipments.rows),
                         sorted([shipment_id_for("order_1"), manual_shipment_id("order_1", "external")]))

    def test_an_external_only_order_marked_shipped_is_recorded(self):
        world = World(EXTERNAL_ONLY)
        status, body = world.ship(carrier="usps", tracking_number="9400")
        self.assertEqual((status, body["shipment"]["covers"]), (201, "external"))
        self.assertEqual(self.current(world)["status"], fulfilment.SHIPPED)
        self.assertNotIn("delivery_revision", body["shipment"], "the date promise was never about this part")


class MarkShippedIsGuarded(unittest.TestCase):
    """D3: it checked nothing, and it always wrote the first label's shipment id."""

    def test_unpaid_refunded_and_cancelled_orders_are_refused(self):
        for change, code in (({"payment_status": "unpaid", "status": "pending"}, "payment_not_confirmed"),
                             ({"payment_status": "refunded", "status": "refunded"}, "order_not_eligible"),
                             ({"payment_status": "cancelled", "status": "cancelled"}, None)):
            world = World(dict(PLATFORM_ONLY, **change))
            status, body = world.ship()
            self.assertEqual(status, 409, change)
            if code:
                self.assertEqual(body["error"], code, change)
            self.assertEqual((world.shipments.rows, world.sent), ([], []))

    def test_it_says_what_the_label_path_says(self):
        world = World(dict(PLATFORM_ONLY, payment_status="unpaid", status="pending"))
        self.assertEqual(world.ship()[1]["message"], world.buy()[1]["message"])

    def test_it_cannot_overwrite_a_purchased_label(self):
        world = World(MIXED)
        world.rates()
        bought = world.buy()[1]["shipment"]
        world.ship(covers="external")
        self.assertEqual(world.row()["tracking_number"], bought["tracking_number"])
        self.assertNotEqual(manual_shipment_id("order_1", "external"), bought["shipment_id"])
        for part in ("all", "platform", "external"):
            self.assertNotIn("_outbound_", manual_shipment_id("order_1", part))

    def test_a_part_that_has_gone_cannot_be_recorded_again(self):
        world = World(MIXED)
        world.rates()
        world.buy()
        status, body = world.ship(covers="platform")
        self.assertEqual((status, body["error"]), (409, "already_shipped"))
        world.ship(covers="external")
        for covers in ("", "external", "all"):
            status, body = world.ship(covers=covers)
            self.assertEqual((status, body["error"]), (409, "already_shipped"), covers)

    def test_a_double_click_is_one_record_and_one_email(self):
        world = World(PLATFORM_ONLY)
        self.assertEqual(world.ship()[0], 201)
        self.assertEqual(world.ship()[0], 409)
        self.assertEqual((len(world.shipments.rows), len(world.sent)), (1, 1))

    def test_the_record_is_claimed_before_the_buyer_is_told(self):
        world = World(PLATFORM_ONLY)
        claimed_when_sent = []
        world_send = world.sent.append

        def send(**kwargs):
            claimed_when_sent.append(len(world.shipments.rows))
            world_send(kwargs)

        orders_handler(
            {"httpMethod": "POST", "pathParameters": {"order_id": "order_1"},
             "queryStringParameters": {"tenant_id": "t1"}, "body": "{}"},
            None, repository=world.orders, shipments_repo=world.shipments, products_repo=world.products,
            user_profiles_repo=RowRepository(), mailer_send=send, now_fn=lambda: NOW)
        self.assertEqual(claimed_when_sent, [1])

    def test_the_request_cannot_ship_a_part_the_order_does_not_have(self):
        world = World(PLATFORM_ONLY)
        self.assertEqual(world.ship(covers="external")[1]["error"], "nothing_to_ship")
        self.assertEqual(world.ship(covers="everything")[1]["error"], "invalid_covers")

    def test_an_ordinary_order_is_marked_shipped_as_it_always_was(self):
        world = World(PLATFORM_ONLY)
        status, body = world.ship(carrier="usps", tracking_number="9400")
        self.assertEqual(status, 201)
        self.assertEqual(body["shipment"]["status"], "shipped")
        self.assertEqual(state(PLATFORM_ONLY, world.shipments.rows)["status"], fulfilment.SHIPPED)
        self.assertTrue(body["notification"]["sent"])

    def test_both_parts_still_here_and_nothing_picked_ships_the_whole_order(self):
        world = World(MIXED)
        _, body = world.ship()
        self.assertEqual(body["shipment"]["covers"], "all")
        self.assertEqual(sorted(i["product_id"] for i in body["shipment"]["items"]), ["flask", "gadget"])
        self.assertEqual(state(MIXED, world.shipments.rows)["status"], fulfilment.SHIPPED)


class TheOrdersListReadsEveryShipment(unittest.TestCase):
    def listed(self, world):
        result = orders_handler(
            {"httpMethod": "GET", "queryStringParameters": {"tenant_id": "t1"}}, None,
            repository=world.orders, products_repo=world.products, shipments_repo=world.shipments,
            shipping_config_repo=RowRepository([CONFIG], key="tenant_id"))
        return {o["order_id"]: o for o in json.loads(result["body"])["orders"]}

    def test_a_two_part_order_is_partial_then_shipped(self):
        world = World(MIXED)
        world.rates()
        self.assertEqual(self.listed(world)["order_1"]["fulfilment"]["status"], "ready",
                         "rates held for a purchase are not a shipment")
        world.buy()
        row = self.listed(world)["order_1"]
        self.assertEqual(row["delivery"]["key"], "partially_shipped")
        self.assertTrue(row["fulfilment"]["can_mark_shipped"])
        world.ship()
        row = self.listed(world)["order_1"]
        self.assertEqual(row["fulfilment"]["status"], "shipped")
        self.assertEqual(len(row["fulfilment"]["shipments"]), 2)
        self.assertFalse(row["fulfilment"]["can_mark_shipped"])

    def test_the_cost_shown_is_the_label_s_even_when_a_hand_record_is_newer(self):
        world = World(dict(MIXED, shipping_quote={"quote_id": "q1", "quoted_amount": 700,
                                                  "service_token": "usps_ground"}))
        world.rates()
        cost = world.buy()[1]["shipment"]["cost"]["amount"]
        world.now = NOW + 60
        world.ship()
        self.assertEqual(self.listed(world)["order_1"]["shipping_variance"]["actual_amount"], cost)


# ------------------------------------------------------------------------------ the postcode tolerance --

def quoted_order(quoted=1000, quoted_postal="80202", actual_postal="80204", external=None, **over):
    agreed = {"quote_id": "q1", "service_token": "usps_ground", "quoted_amount": quoted,
              "quoted_postal_code": quoted_postal, "actual_postal_code": actual_postal,
              "destination_matches": quoted_postal == actual_postal, "rated_by": "carrier"}
    if external is not None:
        agreed["external_amount"] = external
    return order(line("flask"), shipping_quote=agreed, **over)


def rerated(amount, token="usps_ground"):
    return [{"rate_id": "r1", "service_token": token, "amount": amount, "currency": "usd"}]


class ThePostcodeTolerance(unittest.TestCase):
    """The greater of $2.00 or 25% of the original comparable parcel rate (author, 2026-12-10)."""

    def review(self, an_order, rates, **kwargs):
        return label_purchase.shipping_review(an_order, rates, products_by_id=BY_ID, index=INDEX, now=NOW,
                                              **kwargs)

    def test_the_same_postcode_is_nothing_to_review(self):
        self.assertEqual(self.review(quoted_order(actual_postal="80202"), rerated(9999)), {})

    def test_an_order_no_carrier_priced_is_never_held(self):
        flat = quoted_order()
        flat["shipping_quote"].pop("rated_by")
        self.assertEqual(self.review(flat, rerated(9999)), {})

    def test_the_threshold(self):
        for quoted, rate, held in ((1000, 800, False),      # cheaper
                                   (1000, 1000, False),     # the same
                                   (1000, 1250, False),     # exactly 25% more
                                   (1000, 1251, True),      # a cent beyond it
                                   (400, 600, False),       # $2.00 is the greater: 25% would be $1.00
                                   (400, 601, True),
                                   (2000, 2500, False),     # 25% is the greater: $5.00
                                   (2000, 2501, True)):
            got = self.review(quoted_order(quoted), rerated(rate))
            self.assertEqual(got["review_required"], held, (quoted, rate))
            self.assertEqual(got["requote"]["difference"], rate - quoted)

    def test_the_external_fallback_is_left_out_of_the_comparison(self):
        """The buyer saw $15.00: $10.00 of parcel and $5.00 of fallback. The parcel re-rates to $12.40 --
        within 25% of the PARCEL's $10.00, and well inside it of the $15.00 that was never the carrier's."""
        got = self.review(quoted_order(1500, external=500), rerated(1240))
        self.assertFalse(got["review_required"])
        self.assertEqual(got["requote"]["quoted_amount"], 1000)
        self.assertEqual(got["requote"]["external_amount_excluded"], 500)
        self.assertTrue(self.review(quoted_order(1500, external=500), rerated(1251))["review_required"])
        # Without taking it out, a $17.00 re-rate would pass against $15.00 and hide a 70% rise.
        self.assertTrue(self.review(quoted_order(1500, external=500), rerated(1700))["review_required"])

    def test_an_add_on_s_own_charge_was_never_in_the_quote_and_stays_out(self):
        with_add_on = quoted_order(1000, shipping_amount=1000, additional_shipping_amount=450)
        self.assertEqual(self.review(with_add_on, rerated(1100))["requote"]["quoted_amount"], 1000)

    def test_like_for_like_or_it_is_held(self):
        # The service the buyer chose is not offered to the new address.
        got = self.review(quoted_order(), rerated(900, token="ups_ground"))
        self.assertEqual((got["review_required"], got["requote"]["failed"]), (True, "service_unavailable"))
        # Several parcels cannot be judged against one quoted figure.
        got = self.review(quoted_order(), rerated(900), parcel_count=2)
        self.assertEqual((got["review_required"], got["requote"]["failed"]), (True, "several_parcels"))
        # An add-on chosen at checkout rides in the parcel and was not in the quote.
        bumped = quoted_order()
        bumped["line_items"].append(line("flask", is_order_bump=True))
        got = self.review(bumped, rerated(900))
        self.assertEqual((got["review_required"], got["requote"]["failed"]), (True, "contents_differ"))
        # ...unless the quote the buyer paid already held it: then the parcel is the quoted one, and the
        # tolerance decides like on any other order (a paid DEV order was held at a difference of $0.00).
        quoted_with_it = quoted_order()
        quoted_with_it["line_items"].append(line("flask", is_order_bump=True))
        quoted_with_it["metadata"] = {**(quoted_with_it.get("metadata") or {}), "bumps_in_quote": "1"}
        got = self.review(quoted_with_it, rerated(1000))
        self.assertEqual((got["review_required"], got["requote"]["difference"]), (False, 0))
        self.assertFalse(self.review(quoted_with_it, rerated(1200))["review_required"])
        self.assertTrue(self.review(quoted_with_it, rerated(1251))["review_required"])
        # ...unless it ships outside Junior Bay, and so is not in the parcel at all.
        external_bump = quoted_order()
        external_bump["line_items"].append(line("gadget", is_order_bump=True))
        self.assertFalse(self.review(external_bump, rerated(900))["review_required"])

    def test_what_a_follow_on_purchase_paid_to_join_the_parcel_counts(self):
        parent = quoted_order(1000, order_id="order_cs_1", session_id="cs_1")
        rider = order(line("flask"), order_id="order_cs_1_upsell_1", session_id="cs_1", shipping_amount=300)
        got = self.review(parent, rerated(1600), group=[parent, rider])
        self.assertEqual(got["requote"]["quoted_amount"], 1300)
        self.assertFalse(got["review_required"])                       # 1600 <= 1300 + 325
        external_rider = order(line("gadget"), order_id="order_cs_1_upsell_1", session_id="cs_1",
                               shipping_amount=299)
        got = self.review(parent, rerated(1100), group=[parent, external_rider])
        self.assertEqual(got["requote"]["quoted_amount"], 1000, "its fallback is not the parcel's")


class TheToleranceAtTheEndpoint(unittest.TestCase):
    def world(self, quoted):
        world = World(quoted_order(quoted))
        status, body = world.rates()
        self.assertEqual(status, 200)
        return world, body

    def usps(self, body):
        return next(r["amount"] for r in body["rates"] if r["service_token"] == "usps_ground")

    def test_within_tolerance_buys_without_being_asked(self):
        world, body = self.world(700)
        self.assertFalse(body["shipping_review"]["review_required"])
        status, bought = world.buy()
        self.assertEqual(status, 201)
        self.assertNotIn("shipping_review_accepted", bought["shipment"])
        self.assertEqual(bought["shipment"]["shipping_review"]["requote"]["amount"], self.usps(body))

    def test_a_cheaper_rate_buys_without_being_asked(self):
        world, body = self.world(5000)
        self.assertLess(self.usps(body), 5000)
        self.assertEqual(world.buy()[0], 201)

    def test_beyond_tolerance_waits_for_the_merchant(self):
        world, body = self.world(100)
        self.assertTrue(body["shipping_review"]["review_required"])
        status, held = world.buy()
        self.assertEqual((status, held["error"]), (409, "shipping_review_required"))
        self.assertTrue(held["shipping_review"]["review_required"])
        self.assertEqual(world.bought(), [])
        status, bought = world.buy(accept_shipping_review=True)
        self.assertEqual(status, 201)
        accepted = bought["shipment"]["shipping_review_accepted"]
        self.assertEqual((accepted["quoted_postal_code"], accepted["actual_postal_code"]), ("80202", "80204"))
        self.assertEqual(accepted["accepted_at"], NOW)

    def test_the_decision_is_made_from_the_server_s_rates_not_the_request(self):
        """Saying "I accept" is the only thing the request contributes; it cannot say the difference is small."""
        world, _ = self.world(100)
        status, held = world.buy(shipping_review={"review_required": False}, amount=100)
        self.assertEqual((status, held["error"]), (409, "shipping_review_required"))

    def test_marking_shipped_is_never_held(self):
        world, _ = self.world(100)
        self.assertEqual(world.ship()[0], 201)


# ---------------------------------------------------------------------------------- follow-on purchases --

LIVE = {"zones": [{"destinations": [{"country": "US"}], "rule": {"type": "live"}}],
        "provider": {"name": "mock"}, "boxes": CONFIG["boxes"],
        "enabled_services": [{"service_token": "usps_ground", "label": "Ground"}],
        "ship_from_address": CONFIG["ship_from_address"]}
FLAT = {"zones": [{"destinations": [{"country": "US"}], "rule": {"type": "flat", "amount": 700}}]}


def live_with(fallback):
    zone = dict(LIVE["zones"][0], external_shipping_fallback=fallback)
    return dict(LIVE, zones=[zone])


class AFollowOnPurchaseIsHeldToTheSameRules(unittest.TestCase):
    def quote(self, product_id, config, rated=None, baseline=None):
        class Config:
            @staticmethod
            def get(_tenant_id):
                return config

        rated = rated if rated is not None else {"error": "", "options": [
            {"service_token": "usps_ground", "amount": 650, "label": "Ground"}]}
        with patch("stripe_link.repositories.documents.shipping_config_repository", return_value=Config()), \
                patch("handlers.shipping.live_rates_for", return_value=rated):
            return upsell_module.quote_upsell_shipping(
                "t1", [{"product_id": product_id, "price_id": f"pr_{product_id}", "quantity": 1}],
                {product_id: BY_ID[product_id]}, destination={"country": "US", "postal_code": "80204"},
                mode="test", baseline=baseline, products_repo=RowRepository(PRODUCTS, key="product_id"),
                secret_cipher=Cipher())

    def test_an_external_item_with_no_fallback_is_refused_not_free(self):
        out = self.quote("gadget", LIVE)
        self.assertEqual(out["refused"], "external_fallback")
        self.assertTrue(follow_on_shipping.is_refusal(out))

    def test_with_a_fallback_it_is_simply_charged(self):
        out = self.quote("gadget", live_with({"kind": "flat", "amount": 500}))
        self.assertEqual((out["amount"], out.get("refused")), (500, None))
        free = self.quote("gadget", live_with({"kind": "free"}))
        self.assertEqual((free["amount"], free.get("refused")), (0, None), "explicitly free is an answer")

    def test_a_method_that_needs_no_fallback_is_untouched(self):
        out = self.quote("gadget", FLAT)
        self.assertEqual((out["amount"], out.get("refused")), (700, None))

    def test_a_carrier_that_would_not_rate_a_real_parcel_is_refused_as_at_checkout(self):
        out = self.quote("flask", LIVE, rated={"error": "Carrier unavailable", "options": []})
        self.assertEqual(out["refused"], "carrier_error")

    def test_a_platform_item_is_priced_as_before(self):
        out = self.quote("flask", LIVE)
        self.assertEqual((out["amount"], out["reason"], out.get("refused")), (650, "standalone", None))

    def test_an_unmeasured_item_is_refused_where_the_price_comes_from_the_parcel(self):
        """Made strict at checkout and here TOGETHER, in Stage 5, with the merchant-facing warnings."""
        out = self.quote("bare", LIVE)
        self.assertEqual((out["amount"], out["refused"]), (0, "measurements"))
        self.assertEqual(self.quote("bare", FLAT).get("refused"), None, "a flat rate never needed a size")
        self.assertEqual(self.quote("bare", FLAT)["amount"], 700)

    def test_the_same_predicate_checkout_uses(self):
        self.assertEqual(follow_on_shipping.refusal_reason(needs="external_fallback", has_parcel=False),
                         "external_fallback")
        self.assertEqual(follow_on_shipping.refusal_reason(needs="carrier", has_parcel=True), "carrier")
        self.assertEqual(follow_on_shipping.refusal_reason(needs="carrier", has_parcel=False), "")
        self.assertEqual(follow_on_shipping.refusal_reason(needs="zone"), "")


class TheRefusalHappensBeforeAnyPayment(unittest.TestCase):
    def setUp(self):
        from stripe_link.domain.fees import clear_config_cache

        clear_config_cache()
        self.addCleanup(clear_config_cache)
        self.offer = load_fixture("offer-creatine-upsell.json")
        self.product = load_fixture("product-creatine-gummies.json")
        self.orders = FakeRepository("order_id", [])
        self.notices = RowRepository(key="notification_id")
        self.opener = FakeStripeOpener({
            ("GET", "/v1/customers/cus_123"): {"id": "cus_123", "invoice_settings": {"default_payment_method": {
                "id": "pm_123", "type": "card", "card": {"brand": "visa", "last4": "4242"}}}},
            ("POST", "/v1/payment_intents"): {"id": "pi_456", "status": "succeeded"},
        })

    def charge(self, quote):
        event = {"httpMethod": "POST", "body": json.dumps({
            "tenant_id": "tenant_demo", "session_id": "cs_test_123", "offer_id": "offer_creatine_upsell",
            "customer_id": "cus_123", "customer": {"name": "Ada Buyer", "email": "ada@example.com"}})}
        with patch.object(upsell_module, "quote_upsell_shipping", return_value=quote), \
                patch.dict("os.environ", {"NOTIFICATIONS_TABLE": "jb-test-notifications"}), \
                patch("stripe_link.repositories.documents.notifications_repository",
                      return_value=self.notices):
            response = upsell_module.handler(
                event, None, offers_repo=FakeRepository("offer_id", [self.offer]),
                products_repo=FakeRepository("product_id", [self.product]),
                stripe_repo=FakeStripeKeysRepository(),
                tenant_repo=FakeRepository("tenant_id", [{"tenant_id": "tenant_demo"}]),
                orders_repo=self.orders,
                customers_repo=FakeRepository("customer_id", []), secret_cipher=FakeCipher(),
                opener=self.opener)
        return response["statusCode"], json.loads(response["body"])

    def payments(self):
        return [r for r in self.opener.requests
                if r.get_method() == "POST" and "payment_intents" in r.full_url]

    def test_nothing_is_charged_and_the_buyer_is_told_plainly(self):
        refused = {"amount": 0, "service_token": "", "reason": "external_fallback",
                   "refused": "external_fallback"}
        status, body = self.charge(refused)
        self.assertEqual((status, body["error"]), (409, "offer_unavailable"))
        self.assertEqual(self.payments(), [], "refused before any payment is attempted")
        self.assertEqual(self.orders.documents, {}, "and no order is written")
        message = body["message"].lower()
        self.assertIn("your order is confirmed", message)
        self.assertIn("continue", message)
        for word in ("upsell", "downsell", "funnel", "postage", "fallback", "shipping"):
            self.assertNotIn(word, message)

    def test_the_merchant_is_told_what_to_fix_once(self):
        refused = {"amount": 0, "reason": "external_fallback", "refused": "external_fallback"}
        self.charge(refused)
        self.charge(refused)
        [notice] = self.notices.rows
        self.assertEqual(notice["notification_id"], follow_on_shipping.NOTICE_ID)
        self.assertEqual(notice["tenant_id"], "tenant_demo")
        self.assertIn("external shipping fallback", notice["message"])
        self.assertEqual(notice["action"]["route"], "shipping")

    def test_a_carrier_failure_refuses_too_but_is_not_a_setting_to_fix(self):
        status, body = self.charge({"amount": 0, "reason": "carrier_error", "refused": "carrier_error"})
        self.assertEqual((status, body["error"]), (409, "offer_unavailable"))
        self.assertEqual((self.payments(), self.notices.rows), ([], []))

    def test_a_priced_or_free_follow_on_purchase_is_charged_as_before(self):
        status, _ = self.charge({"amount": 0, "service_token": "", "reason": "combined_delta"})
        self.assertEqual(status, 201)
        self.assertEqual(len(self.payments()), 1)

    def test_the_page_can_say_so_before_the_click(self):
        """The disclosure the accept button reads carries the same answer the charge will give."""
        refused = {"amount": 0, "reason": "external_fallback", "refused": "external_fallback"}
        self.assertTrue(follow_on_shipping.is_refusal(refused))
        from stripe_link.runtime import html

        source = open(html.__file__, encoding="utf-8").read()
        self.assertIn("if (ship.refused)", source)


class TheNoticeMirrorsItsCause(unittest.TestCase):
    def gaps(self, products, config, notices, env=True):
        class Products:
            def __init__(self, rows):
                self.rows = rows

            def list_for_tenant(self, _tenant):
                if self.rows is None:
                    raise RuntimeError("table would not answer")
                return self.rows

        with patch.dict("os.environ", {"NOTIFICATIONS_TABLE": "jb-test-notifications"} if env else {}):
            return shipping_module._external_fallback_gaps("t1", config, Products(products), "test",
                                                           notifications_repo=notices)

    def notices(self):
        repo = RowRepository([{"tenant_id": "t1", "notification_id": follow_on_shipping.NOTICE_ID}],
                             key="notification_id")
        repo.delete = lambda tenant, doc_id: repo.rows.__setitem__(
            slice(None), [r for r in repo.rows if r["notification_id"] != doc_id])
        return repo

    def test_it_stays_while_the_gap_is_there(self):
        notices = self.notices()
        self.assertTrue(self.gaps(PRODUCTS, LIVE, notices))
        self.assertEqual(len(notices.rows), 1)

    def test_it_goes_when_the_fallback_is_set(self):
        notices = self.notices()
        self.assertEqual(self.gaps(PRODUCTS, live_with({"kind": "free"}), notices), [])
        self.assertEqual(notices.rows, [])

    def test_it_goes_when_nothing_ships_externally_any_more(self):
        notices = self.notices()
        self.assertEqual(self.gaps([FLASK], LIVE, notices), [])
        self.assertEqual(notices.rows, [])

    def test_a_catalogue_that_would_not_read_is_not_a_catalogue_with_no_gaps(self):
        notices = self.notices()
        self.assertEqual(self.gaps(None, LIVE, notices), [])
        self.assertEqual(len(notices.rows), 1, "a failed read must never become a delete")


# -------------------------------------------------------------------------------------------- renewals --

def invoice(*stripe_ids):
    return {"currency": "usd", "lines": {"data": [
        {"amount": 1500, "quantity": 1, "description": f"line {n}",
         "pricing": {"price_details": {"price": price, "product": prod}}}
        for n, (price, prod) in enumerate(stripe_ids)]}}


class EveryRenewalLineSaysWhoShipsIt(unittest.TestCase):
    def lines(self, an_invoice, products, metadata=None):
        names = {key: p["name"] for p in products
                 for key in (p["stripe_product_id"], p["prices"][0]["stripe_price_id"])}
        return order_line_items_from_invoice(an_invoice, names, metadata or {},
                                             catalog_shipping_by_stripe_id(products))

    def test_every_physical_line_of_a_several_line_renewal(self):
        got = self.lines(invoice(("price_flask", "prod_flask"), ("price_gadget", "prod_gadget"),
                                 ("price_ebook", "prod_ebook")), PRODUCTS)
        self.assertEqual([line.get("shipping_management") for line in got], ["platform", "external", None])

    def test_it_is_matched_on_the_price_or_on_the_product(self):
        got = self.lines(invoice(("price_unknown", "prod_gadget"), ("price_flask", "")), PRODUCTS)
        self.assertEqual([line.get("shipping_management") for line in got], ["external", "platform"])

    def test_a_product_moved_since_sign_up_renews_the_way_it_ships_now(self):
        """An intentional change to FUTURE orders: this renewal is created today, from today's product."""
        signed_up_as_platform = {"price_id": "pr_gadget", "ship_mgmt": "pr_gadget:p"}
        got = self.lines(invoice(("price_gadget", "prod_gadget")), PRODUCTS, signed_up_as_platform)
        self.assertEqual(got[0]["shipping_management"], "external")

    def test_and_the_order_it_wrote_keeps_that_answer_afterwards(self):
        """...and never a change to a PAST one: the line carries its own record from then on."""
        got = self.lines(invoice(("price_gadget", "prod_gadget")), PRODUCTS)
        renewal = order(dict(got[0], product_id="gadget"))
        moved_back = [dict(GADGET, fulfillment={"requires_shipping": True, "weight_lb": 1,
                                                "item_dimensions": FLASK["fulfillment"]["item_dimensions"]})]
        self.assertEqual(state(renewal, products=moved_back)["status"], fulfilment.AWAITING_SHIPMENT)

    def test_a_deleted_product_falls_back_to_the_sign_up_s_record_for_a_one_line_renewal(self):
        got = self.lines(invoice(("price_gone", "prod_gone")), PRODUCTS,
                         {"price_id": "pr_gone", "ship_mgmt": "pr_gone:e"})
        self.assertEqual(got[0]["shipping_management"], "external")

    def test_where_neither_can_say_nothing_is_guessed(self):
        got = self.lines(invoice(("price_gone", "prod_gone"), ("price_gone2", "prod_gone2")), PRODUCTS,
                         {"price_id": "pr_gone", "ship_mgmt": "pr_gone:e"})
        self.assertEqual([line.get("shipping_management") for line in got], [None, None])

    def test_a_product_that_is_not_posted_gets_no_record(self):
        got = self.lines(invoice(("price_ebook", "prod_ebook")), PRODUCTS,
                         {"price_id": "pr_ebook", "ship_mgmt": "pr_ebook:p"})
        self.assertNotIn("shipping_management", got[0])

    def test_an_unreadable_catalogue_costs_the_record_never_the_order(self):
        got = order_line_items_from_invoice(invoice(("price_flask", "prod_flask")), {}, {}, {})
        self.assertEqual(len(got), 1)
        self.assertNotIn("shipping_management", got[0])
        self.assertEqual(catalog_shipping_by_stripe_id(None), {})


def renewal_invoice(invoice_id, *lines, metadata=None, created=1796000000):
    """An `invoice.paid` for a subscription cycle, in the shape Stripe sends it on 2026-05-27.preview:
    `pricing.price_details` instead of `price`, the subscription under `parent`, one line per item."""
    data = []
    for n, (stripe_price, stripe_product, quantity, unit_amount) in enumerate(lines):
        data.append({
            "id": f"il_{invoice_id}_{n}", "object": "line_item", "amount": unit_amount * quantity,
            "currency": "usd", "quantity": quantity, "discountable": True, "discounts": [],
            "description": f"{quantity} × Monthly box item {n} (at ${unit_amount / 100:.2f} / month)",
            "period": {"start": created, "end": created + 30 * 86400},
            "parent": {"type": "subscription_item_details",
                       "subscription_item_details": {"subscription": "sub_box1", "proration": False,
                                                     "subscription_item": f"si_{n}"}},
            "pricing": {"type": "price_details", "unit_amount_decimal": str(unit_amount),
                        "price_details": {"price": stripe_price, "product": stripe_product}},
        })
    total = sum(line["amount"] for line in data)
    return {
        "id": invoice_id, "object": "invoice", "livemode": False, "status": "paid", "currency": "usd",
        "billing_reason": "subscription_cycle", "collection_method": "charge_automatically",
        "created": created, "customer": "cus_box1", "customer_name": "Ada Lovelace",
        "customer_email": "ada@example.com", "amount_due": total, "amount_paid": total, "total": total,
        "subtotal": total,
        "customer_shipping": {"name": "Ada Lovelace", "address": {
            "line1": "1 Analytical Way", "city": "Denver", "state": "CO", "postal_code": "80202",
            "country": "US"}},
        "parent": {"type": "subscription_details", "subscription_details": {
            "subscription": "sub_box1", "metadata": metadata or {}}},
        "lines": {"object": "list", "has_more": False, "data": data},
    }


class ASeveralLineRenewalAsStripeSendsIt(unittest.TestCase):
    """Automated stand-in for a real multi-line renewal, which no DEV fixture can produce (our checkout
    sells one-line subscriptions). Run through `order_record_from_invoice`, the builder the webhook uses.

    NOT an end-to-end verification: no Stripe invoice was paid. That remains outstanding
    (plans/SHIPPING_MANAGEMENT.md §9.15)."""

    SIGN_UP = {"price_id": "pr_flask", "product_name": "Monthly box", "ship_mgmt": "pr_flask:p"}

    def renewal(self, invoice_id, products, *lines, metadata=None):
        from handlers.stripe_webhook import order_record_from_invoice

        names = {key: p["name"] for p in products
                 for key in (p["stripe_product_id"], p["prices"][0]["stripe_price_id"])}
        return order_record_from_invoice(
            renewal_invoice(invoice_id, *lines, metadata=metadata or self.SIGN_UP), "t1", 1796000100, {},
            names, catalog_shipping_by_stripe_id(products))

    BOX = (("price_flask", "prod_flask", 2, 1500), ("price_gadget", "prod_gadget", 1, 900),
           ("price_ebook", "prod_ebook", 1, 500))

    def managed(self, an_order):
        return [line.get("shipping_management") for line in an_order["line_items"]]

    def test_each_physical_line_records_who_ships_it_and_the_download_records_nothing(self):
        renewed = self.renewal("in_cycle2", PRODUCTS, *self.BOX)
        self.assertEqual(self.managed(renewed), ["platform", "external", None])
        self.assertEqual([line["quantity"] for line in renewed["line_items"]], [2, 1, 1])
        self.assertEqual([line["amount_total"] for line in renewed["line_items"]], [3000, 900, 500])

    def test_the_order_is_fulfilled_in_two_parts(self):
        renewed = self.renewal("in_cycle2", PRODUCTS, *self.BOX)
        got = state(dict(renewed, payment_status="paid", status="paid"))
        self.assertEqual({part: [(i["name"], i["quantity"]) for i in got["parts"][part]["items"]]
                          for part in got["parts"]},
                         {"platform": [("Flask", 2)], "external": [("Gadget", 1)]})
        self.assertEqual(got["outstanding"], ["platform", "external"])

    def test_a_deleted_product_among_several_lines_is_not_guessed_and_costs_the_others_nothing(self):
        without_gadget = [p for p in PRODUCTS if p["product_id"] != "gadget"]
        renewed = self.renewal("in_cycle3", without_gadget, *self.BOX)
        self.assertEqual(self.managed(renewed), ["platform", None, None])
        self.assertEqual(len(renewed["line_items"]), 3, "the line is still on the order")

    def test_the_sign_up_record_is_not_stretched_over_several_lines(self):
        """The sign-up names ONE price. On a several-line invoice it cannot say which line it meant."""
        renewed = self.renewal("in_cycle3", [EBOOK], *self.BOX,
                               metadata={"price_id": "pr_flask", "ship_mgmt": "pr_flask:e"})
        self.assertEqual(self.managed(renewed), [None, None, None])

    def test_a_deleted_product_on_a_one_line_renewal_falls_back_to_the_sign_up(self):
        renewed = self.renewal("in_cycle3", [EBOOK], ("price_flask", "prod_flask", 1, 1500),
                               metadata={"price_id": "pr_flask", "ship_mgmt": "pr_flask:e"})
        self.assertEqual(self.managed(renewed), ["external"])

    def test_last_months_order_keeps_its_record_when_the_products_change(self):
        """Immutable history: the merchant swaps who ships what, and only the NEXT renewal follows."""
        cycle2 = self.renewal("in_cycle2", PRODUCTS, *self.BOX)
        kept = json.loads(json.dumps(cycle2, default=str))

        swapped = [product("flask", "Flask", management="external"), product("gadget", "Gadget"), EBOOK]
        cycle3 = self.renewal("in_cycle3", swapped, *self.BOX)

        self.assertEqual(self.managed(cycle3), ["external", "platform", None])
        self.assertEqual(json.loads(json.dumps(cycle2, default=str)), kept, "building cycle 3 touched cycle 2")
        self.assertNotEqual(cycle2["order_id"], cycle3["order_id"])
        # ...and cycle 2 is still FULFILLED as it was sold, read against the catalogue as it is now.
        then = state(dict(cycle2, payment_status="paid", status="paid"))
        now = state(dict(cycle2, payment_status="paid", status="paid"), products=swapped)
        self.assertEqual(now["parts"], then["parts"])
        self.assertEqual([i["name"] for i in now["parts"]["platform"]["items"]], ["Flask"])
        self.assertEqual([i["name"] for i in now["parts"]["external"]["items"]], ["Gadget"])

    def test_the_same_invoice_delivered_twice_is_the_same_order(self):
        first = self.renewal("in_cycle2", PRODUCTS, *self.BOX)
        again = self.renewal("in_cycle2", PRODUCTS, *self.BOX)
        self.assertEqual(first["order_id"], again["order_id"])
        self.assertEqual(self.managed(first), self.managed(again))


# ------------------------------------------------------- each order on its own money (corrective work) --

class EveryOrderIsJudgedOnItsOwnMoney(unittest.TestCase):
    """A confirmed first order does not vouch for a follow-on purchase whose payment has not arrived, and
    an order cancelled while its payment still reads "paid" is cancelled (author, 2026-12-10)."""

    def family(self, **child_over):
        parent = order(line("flask"), order_id="order_cs_1", session_id="cs_1")
        child = order(line("flask"), line("gadget"), order_id="order_cs_1_upsell_1", session_id="cs_1",
                      **child_over)
        return parent, child

    def test_an_explicit_cancellation_stops_everything_even_with_the_payment_still_paid(self):
        cancelled = dict(PLATFORM_ONLY, payment_status="paid", status="cancelled")
        self.assertEqual(state(cancelled)["status"], fulfilment.NOT_SHIPPABLE)
        self.assertFalse(state(cancelled)["can_mark_shipped"])
        world = World(cancelled)
        for status, body in (world.rates(), world.buy(), world.ship()):
            self.assertEqual((status, body["error"]), (409, "order_not_eligible"))
            self.assertIn("cancelled", body["message"])
        self.assertEqual((world.shipments.rows, world.sent), ([], []))
        for spelling in ("canceled", "Cancelled"):
            self.assertTrue(fulfilment.payment_gate(dict(PLATFORM_ONLY, status=spelling)))

    def test_an_unconfirmed_follow_on_purchase_is_left_out_of_the_parcel(self):
        parent, child = self.family(payment_status="processing", status="pending")
        world = World(parent, child)
        status, body = world.rates("order_cs_1")
        self.assertEqual(status, 200)
        self.assertEqual(body["parcel"]["packed_from"], ["flask"], "one flask: the paid one")
        self.assertEqual(world.buy("order_cs_1")[0], 201)
        bought = world.bought()[0]
        self.assertEqual(bought["order_ids"], ["order_cs_1"])
        self.assertEqual([i["product_id"] for i in bought["items"]], ["flask"])
        # The paid order has shipped. The unpaid one has not, and is not eligible for anything.
        both = [parent, child]
        self.assertEqual(state(parent, world.shipments.rows, group=both)["status"], fulfilment.SHIPPED)
        left = state(child, world.shipments.rows, group=both)
        self.assertEqual((left["status"], left["eligible"], left["can_mark_shipped"]),
                         (fulfilment.NOT_SHIPPABLE, False, False))

    def test_naming_the_unconfirmed_order_is_refused_on_every_path(self):
        parent, child = self.family(payment_status="processing", status="pending")
        world = World(parent, child)
        for status, body in (world.rates(child["order_id"]), world.buy(child["order_id"]),
                             world.ship(child["order_id"])):
            self.assertEqual((status, body["error"]), (409, "payment_not_confirmed"))
        self.assertEqual(world.shipments.rows, [])

    def test_a_cancelled_or_refunded_follow_on_purchase_is_left_out_too(self):
        for over in ({"status": "cancelled"}, {"payment_status": "refunded"}):
            parent, child = self.family(**over)
            world = World(parent, child)
            self.assertEqual(world.rates("order_cs_1")[1]["parcel"]["packed_from"], ["flask"], over)
            status, body = world.ship("order_cs_1")
            self.assertEqual((status, body["shipment"]["order_ids"]), (201, ["order_cs_1"]), over)
            self.assertNotIn("gadget", [i["product_id"] for i in body["shipment"]["items"]])

    def test_a_confirmed_follow_on_purchase_ships_when_the_first_order_cannot(self):
        parent, child = self.family()
        parent = dict(parent, status="cancelled")
        world = World(parent, child)
        self.assertEqual(world.rates("order_cs_1")[1]["error"], "order_not_eligible")
        status, body = world.rates(child["order_id"])
        self.assertEqual((status, body["parcel"]["packed_from"]), (200, ["flask"]))
        self.assertEqual(world.buy(child["order_id"])[0], 201)
        self.assertEqual(world.bought()[0]["order_ids"], [child["order_id"]])

    def test_the_merchant_is_told_something_was_left_behind(self):
        parent, child = self.family(payment_status="processing", status="pending")
        self.assertIn("not included", " ".join(state(parent, group=[parent, child])["reasons"]))

    def test_an_order_confirmed_after_the_parcel_left_does_not_inherit_its_shipment(self):
        parent, child = self.family(payment_status="processing", status="pending")
        world = World(parent, child)
        world.rates("order_cs_1")
        world.buy("order_cs_1")
        world.ship("order_cs_1") if state(parent, world.shipments.rows, group=[parent, child])[
            "can_mark_shipped"] else None
        paid_late = dict(child, payment_status="paid", status="paid")
        world.orders.put(paid_late)
        late = state(paid_late, world.shipments.rows, group=[parent, paid_late])
        self.assertNotEqual(late["status"], fulfilment.SHIPPED)
        self.assertEqual(sorted(late["parts"]), ["external", "platform"], "its own items, and only those")
        self.assertEqual(state(parent, world.shipments.rows, group=[parent, paid_late])["status"],
                         fulfilment.SHIPPED)
        # ...and its own parcel is its own shipment, not a second label under the first order's id.
        status, body = world.rates(child["order_id"])
        self.assertEqual((status, body["parcel"]["packed_from"]), (200, ["flask"]))
        status, body = world.buy(child["order_id"])
        self.assertEqual((status, body["shipment"]["shipment_id"]), (201, shipment_id_for(child["order_id"])))
        self.assertEqual(len(world.bought()), 2)

    def test_shipments_from_before_they_named_their_orders_mean_what_they_always_did(self):
        parent, child = self.family()
        legacy = [label(order_id="order_cs_1", covers="")]
        self.assertNotIn("order_ids", legacy[0])
        for member in (parent, child):
            self.assertEqual(state(member, legacy, group=[parent, child])["status"], fulfilment.SHIPPED)

    def test_a_refund_after_shipping_does_not_unship_anything(self):
        parent, child = self.family()
        world = World(parent, child)
        world.rates("order_cs_1")
        world.buy("order_cs_1")
        refunded = dict(parent, payment_status="refunded")
        rows = world.shipments.rows
        self.assertEqual(state(refunded, rows, group=[refunded, child])["status"], fulfilment.SHIPPED)
        still = state(child, rows, group=[refunded, child])
        self.assertEqual(still["status"], fulfilment.PARTIALLY_SHIPPED, "its gadget is still to go")
        self.assertFalse(still["eligible"], "and no second label for the flask that went")

class TheOrdersScreenCanAcceptAChangedPostcode(unittest.TestCase):
    """The server holds a label whose re-rate is beyond the tenant's limit until they say they have seen
    it. The row and bulk buttons never sent that say-so, so such a label could not be bought at all
    (a paid DEV order, quoted 60601 and shipped to 96813, 2026-12-11)."""

    SOURCE = (__import__("pathlib").Path(__file__).resolve().parents[1] / "dashboard/src/components/Orders.vue").read_text()

    def block(self, name):
        return self.SOURCE.split(f"function {name}", 1)[1].split("\n}", 1)[0]

    def test_the_rate_lookup_keeps_what_the_server_said_about_the_postcode(self):
        self.assertIn("review: body.shipping_review || null", self.block("quote(order)"))

    def test_buying_sends_the_acknowledgement_only_where_the_server_asked_for_it(self):
        self.assertIn("...(needsReview(row.order) ? { accept_shipping_review: true } : {})",
                      self.block("buySelected"))
        self.assertIn("review_required", self.block("needsReview"))

    def test_the_row_button_goes_through_the_dialog_that_shows_the_difference(self):
        block = self.block("labelOne")
        self.assertLess(block.index("needsReview(order)"), block.index("await buySelected()"))
        self.assertIn("confirmBuy.value = true", block)
        self.assertIn('v-if="needsReview(row.order)"', self.SOURCE)

    def test_the_shortfall_shown_is_the_label_being_bought_against_what_the_buyer_paid(self):
        """The server's figure is the buyer's service re-rated. A tenant buying a cheaper service was told
        $15.36 was theirs when $2.97 was."""
        block = self.block("reviewSummary")
        self.assertIn("const over = cost - Number(paid);", block)
        self.assertIn("The service the buyer chose now costs", block)
        self.assertIn("{{ reviewSummary(row.order, row.rate) }}", self.SOURCE)
        self.assertIn("reviewSummary(order, rateFor(order.order_id))", self.block("destinationNote"))

    def test_the_row_asks_for_nothing_when_there_is_nothing_to_do(self):
        block = self.block("destinationNote")
        self.assertIn("Get rates to see the difference.", block)
        self.assertIn("nothing to confirm", block)
        self.assertNotIn("Review the rate before buying a label.", self.SOURCE)


class AFailedLabelSaysWhatTheCarrierSaid(unittest.TestCase):
    """The failed purchase stores when and what. The row shows the what."""

    def test_the_note_is_the_message_not_the_record(self):
        from decimal import Decimal
        state = {"status": "ready", "shipment": {"status": "failed", "error": {
            "at": Decimal("1797028419"), "message": "Recipient address invalid: Address not found."}}}
        shown = fulfilment.delivery_status({}, state)
        self.assertEqual((shown["label"], shown["note"]),
                         ("Label failed", "Recipient address invalid: Address not found."))

    def test_an_older_plain_string_still_reads(self):
        state = {"status": "ready", "shipment": {"status": "failed", "error": "No rate."}}
        self.assertEqual(fulfilment.delivery_status({}, state)["note"], "No rate.")


class EachPartSaysHowItWent(unittest.TestCase):
    """The row showed the NEWEST shipment for the whole order, so recording the supplier's part hid the
    parcel's carrier and tracking (a paid DEV order, 2026-12-11). Each part now answers for itself."""

    UPS = {"chosen_rate": {"carrier": "UPS", "service": "Ground"}, "tracking_number": "1Z999",
           "tracking_url": "https://ups.example/1Z999", "label_url": "https://labels.example/1.pdf",
           "cost": {"amount": 636, "currency": "usd"}, "purchased_at": NOW}
    BY_HAND = {"carrier": "usps", "service": "ground_advantage", "tracking_number": "9400",
               "tracking_url": "https://usps.example/9400", "shipped_at": NOW + 5}

    def both(self, **external):
        return state(MIXED, [label(**self.UPS), manual(**{**self.BY_HAND, **external})])

    def test_each_part_keeps_its_own_carrier_and_tracking(self):
        parts = self.both()["parts"]
        ours, theirs = parts["platform"]["shipment"], parts["external"]["shipment"]
        self.assertEqual((ours["name"], ours["tracking_number"]), ("UPS Ground", "1Z999"))
        self.assertEqual((theirs["name"], theirs["tracking_number"]), ("USPS Ground Advantage", "9400"))
        self.assertEqual(ours["tracking_url"], "https://ups.example/1Z999")

    def test_only_the_label_part_has_a_label_and_a_cost(self):
        parts = self.both()["parts"]
        self.assertEqual(parts["platform"]["shipment"]["label_url"], "https://labels.example/1.pdf")
        self.assertEqual(parts["platform"]["shipment"]["cost"]["amount"], 636)
        self.assertEqual(parts["external"]["shipment"]["label_url"], "")
        self.assertIsNone(parts["external"]["shipment"]["cost"])

    def test_each_part_has_its_own_state(self):
        parts = self.both()["parts"]
        self.assertEqual(parts["platform"]["shipment"]["delivery"]["label"], "Label purchased")
        self.assertEqual(parts["external"]["shipment"]["delivery"]["label"], "In transit")

    def test_a_part_that_has_not_gone_has_no_shipment(self):
        parts = state(MIXED, [label(**self.UPS)])["parts"]
        self.assertIn("shipment", parts["platform"])
        self.assertNotIn("shipment", parts["external"])

    def test_one_shipment_for_the_whole_order_answers_for_both_parts(self):
        parts = state(MIXED, [label(covers="", **self.UPS)])["parts"]
        self.assertEqual({part["shipment"]["tracking_number"] for part in parts.values()}, {"1Z999"})

    def test_a_failed_attempt_is_not_how_a_part_went(self):
        parts = state(MIXED, [label(status="failed", error={"message": "Address not found."})])["parts"]
        self.assertNotIn("shipment", parts["platform"])

    def test_the_order_is_only_as_far_along_as_its_slower_part(self):
        got = self.both(tracking_status="DELIVERED")
        self.assertEqual(got["parts"]["external"]["shipment"]["delivery"]["label"], "Delivered")
        self.assertEqual(fulfilment.delivery_status(MIXED, got)["label"], "Label purchased")

    def test_a_one_part_order_reads_as_it_always_did(self):
        got = state(PLATFORM_ONLY, [label(tracking_status="TRANSIT", tracking_detail="On its way")])
        self.assertEqual(fulfilment.delivery_status(PLATFORM_ONLY, got),
                         {"key": "in_transit", "label": "In transit", "badge": "active", "note": "On its way"})

    def test_a_carrier_is_named_the_way_a_tenant_would_say_it(self):
        named = fulfilment.shipment_name
        self.assertEqual(named({"chosen_rate": {"carrier": "USPS", "service": "Ground Advantage"}}),
                         "USPS Ground Advantage")
        self.assertEqual(named({"chosen_rate": {"carrier": "UPS", "service": "Ground Saver"}}), "UPS Ground Saver")
        self.assertEqual(named({"carrier": "ups", "service": "ground"}), "UPS Ground")
        self.assertEqual(named({"carrier": "fedex"}), "FedEx")
        self.assertEqual(named({"carrier": "Royal Mail", "service": "Tracked 48"}), "Royal Mail Tracked 48")
        self.assertEqual(named({}), "")


class TheScreenShowsEachPartOfATwoPartOrder(unittest.TestCase):
    """Source pins: a Vue template is not type-checked, and this column has shipped blank before."""

    ROOT = __import__("pathlib").Path(__file__).resolve().parents[1] / "dashboard" / "src" / "components"

    def read(self, name):
        return (self.ROOT / name).read_text(encoding="utf-8")

    def test_the_row_has_a_line_per_part_with_its_own_tracking_and_state(self):
        row = self.read("Orders.vue")
        self.assertIn('v-for="portion in orderPortions(order)"', row)
        for shown in ("portion.who", "portion.shipment.name", "portion.shipment.tracking_url",
                      "portion.shipment.tracking_number", "portion.state"):
            self.assertIn(shown, row)

    def test_a_parcel_still_to_buy_keeps_its_rate_picker_under_the_parts(self):
        self.assertIn('v-if="!orderPortions(order).length || order.fulfilment?.eligible"', self.read("Orders.vue"))

    def test_the_label_and_its_cost_come_from_the_parcel_not_the_newest_shipment(self):
        row, shared = self.read("Orders.vue"), self.read("orders/orderDisplay.js")
        self.assertIn("order?.fulfilment?.parts?.platform?.shipment?.label_url", row)
        self.assertIn("labelShipment(order)?.cost?.amount", row)
        self.assertIn("order?.fulfilment?.parts?.platform?.shipment", shared)

    def test_only_an_order_with_both_parts_is_shown_in_parts(self):
        self.assertIn("if (!parts.platform || !parts.external) return [];", self.read("orders/orderDisplay.js"))

    def test_a_bought_label_names_its_carrier_from_the_rate_that_was_chosen(self):
        shared = self.read("orders/orderDisplay.js")
        self.assertIn("shipment.chosen_rate", shared)
        self.assertIn("return shipmentName(order, order?.fulfilment?.shipment);", self.read("Orders.vue"))

    def test_the_drawer_lists_each_part_and_keeps_the_label(self):
        drawer = self.read("orders/OrderDetailDrawer.vue")
        self.assertIn('v-for="portion in portions"', drawer)
        for shown in ("portion.title", "portion.state", "portion.shipment.tracking_number",
                      "portion.shipment.label_url", "portion.shipment.cost.amount", "otherShipments"):
            self.assertIn(shown, drawer)
        self.assertIn('<footer v-if="labelUrl"', drawer)


if __name__ == "__main__":
    unittest.main()
