"""Selling from a webinar: the rules (plans/WEBINAR_SALES.md P1).

Each class holds one promise the plan makes. The store is the in-memory one, which applies a transaction
all-or-nothing exactly as DynamoDB does, so what is tested here is the domain's own logic.
"""
import unittest

from sitting_fakes import InMemorySittingStore
from stripe_link.domain import webinar_sales as ws
from stripe_link.repositories.sittings import DynamoSittingStore

START = 1_800_000_000
TENANT = "ten_1"


def _event(**overrides):
    event = {"tenant_id": TENANT, "event_id": "evt_1", "title": "Selling with AI", "delivery": "auto",
             "video_url": "https://media.example.com/recording.mp4", "duration_minutes": 60,
             "replay_days": 2,
             "room_offer": {"offer_id": "off_room", "appears_at_seconds": 1200, "button_label": "Join the course"},
             "occurrences": [{"occurrence_id": "occ_1", "starts_at": START, "timezone": "UTC"},
                             {"occurrence_id": "occ_2", "starts_at": START + 86_400, "timezone": "UTC"}]}
    event.update(overrides)
    return event


def _occ(event=None, occurrence_id="occ_1"):
    return ws.occurrence_of(event or _event(), occurrence_id)


def _product(**overrides):
    product = {"tenant_id": TENANT, "product_id": "prod_course", "name": "The Course", "status": "active",
               "product_type": "digital", "default_price_id": "price_std",
               "prices": [{"price_id": "price_std", "context": "standard", "unit_amount": 49700,
                           "currency": "usd", "pricing_model": "one_time", "stripe_price_id": "price_STRIPE1"},
                          {"price_id": "price_pr", "context": "post_registration", "unit_amount": 2700,
                           "currency": "usd", "pricing_model": "one_time", "stripe_price_id": "price_STRIPE2"}]}
    product.update(overrides)
    return product


def _offer(offer_id="off_room", **overrides):
    offer = {"tenant_id": TENANT, "offer_id": offer_id, "status": "active", "context": "standard",
             "stripe_mode": "test", "items": [{"product_id": "prod_course", "price_id": "price_std", "quantity": 1}]}
    offer.update(overrides)
    return offer


def _lead(**overrides):
    lead = {"tenant_id": TENANT, "lead_id": "lead_1", "offer_id": "off_reg", "event_id": "evt_1",
            "occurrence_id": "occ_1", "attend_token": "tok_right", "stripe_mode": "test", "status": "new",
            # Let in to occ_1 before its cut-off (§26.39): the room's offer is for those admitted.
            "admitted_at": START, "admitted_occurrence_id": "occ_1"}
    lead.update(overrides)
    return lead


def _frozen(store, event=None, product=None, offer=None, now=START - 1800):
    event = event or _event()
    product = product or _product()
    terms = ws.build_terms(event, offer or _offer(), {product["product_id"]: product}, now=now)
    return ws.freeze(store, tenant_id=TENANT, mode="test", event=event, occurrence=_occ(event), terms=terms)


class WhatAWebinarMaySellTests(unittest.TestCase):
    def test_a_digital_one_time_product_is_sold(self):
        item = ws.room_offer_item(_offer(), {"prod_course": _product()})
        self.assertEqual(item["price"]["price_id"], "price_std")

    def test_each_other_kind_is_refused_and_says_why(self):
        cases = {
            "physical": _product(product_type="physical"),
            "service": _product(product_type="service"),
            "subscription": _product(prices=[{"price_id": "price_std", "context": "standard",
                                              "unit_amount": 900, "currency": "usd", "pricing_model": "recurring",
                                              "recurring": {"interval": "month", "interval_count": 1}}]),
            "pay what you want": _product(prices=[{"price_id": "price_std", "context": "standard",
                                                   "currency": "usd", "pricing_model": "customer_chooses"}]),
            "free": _product(prices=[{"price_id": "price_std", "context": "standard", "unit_amount": 0,
                                      "currency": "usd", "pricing_model": "one_time"}]),
        }
        for name, product in cases.items():
            with self.subTest(name), self.assertRaises(ws.Unsupported) as raised:
                ws.room_offer_item(_offer(), {"prod_course": product})
            self.assertTrue(str(raised.exception))

    def test_an_offer_with_a_choice_of_prices_or_two_products_is_refused(self):
        with self.assertRaises(ws.Unsupported):
            ws.room_offer_item(_offer(items=[{"product_id": "prod_course", "price_id": "price_std",
                                             "selectable_prices": [{"price_id": "price_std"}]}]),
                               {"prod_course": _product()})
        two = _offer(items=[{"product_id": "prod_course", "price_id": "price_std"},
                            {"product_id": "prod_other", "price_id": "p"}])
        with self.assertRaises(ws.Unsupported):
            ws.room_offer_item(two, {"prod_course": _product(), "prod_other": _product(product_id="prod_other")})

    def test_an_unsellable_offer_freezes_as_no_offer_with_the_reason(self):
        terms = ws.build_terms(_event(), _offer(), {"prod_course": _product(product_type="physical")}, now=START)
        self.assertIsNone(terms["offer"])
        self.assertIn("physical", terms["offer_problem"])

    def test_the_offer_must_fit_the_recording(self):
        ws.validate_room_offer(_event())
        with self.assertRaises(ValueError):
            ws.validate_room_offer(_event(room_offer={"offer_id": "off_room", "appears_at_seconds": 3600}))
        with self.assertRaises(ValueError):
            ws.validate_room_offer(_event(delivery="live", join_url="https://zoom.example.com/j/1"))
        with self.assertRaises(ValueError):
            ws.validate_room_offer(_event(room_offer={"offer_id": "", "appears_at_seconds": 10}))

    def test_a_post_registration_price_that_cannot_be_sold_is_refused(self):
        offer = _offer("off_reg")
        self.assertEqual(ws.post_registration_item(offer, {"prod_course": _product()})["price"]["price_id"], "price_pr")
        with self.assertRaises(ws.Unsupported):
            ws.post_registration_item(offer, {"prod_course": _product(product_type="physical")})


class FrozenTermsTests(unittest.TestCase):
    def test_terms_are_small_and_copy_no_document(self):
        terms = ws.build_terms(_event(), _offer(), {"prod_course": _product()}, now=START - 1800)
        self.assertEqual(terms["offer"], {
            "offer_id": "off_room", "product_id": "prod_course", "product_name": "The Course",
            "regular": {"price_id": "price_std", "stripe_price_id": "price_STRIPE1", "unit_amount": 49700,
                        "currency": "usd"},
            "appears_at_seconds": 1200, "button_label": "Join the course"})
        self.assertEqual(terms["recording"], {"url": "https://media.example.com/recording.mp4",
                                              "duration_seconds": 3600})

    def test_the_first_freeze_wins_and_every_caller_reads_the_winner(self):
        store = InMemorySittingStore()
        first = _frozen(store)
        dearer = _product()
        dearer["prices"][0]["unit_amount"] = 99900
        second = _frozen(store, product=dearer, now=START - 60)
        self.assertEqual(second["terms"], first["terms"])
        self.assertEqual(second["terms"]["offer"]["regular"]["unit_amount"], 49700)

    def test_locked_means_stored_terms_and_nothing_else(self):
        store = InMemorySittingStore()
        self.assertFalse(ws.is_frozen(store.get(TENANT, ws.sitting_key("test", "evt_1", "occ_1"))))
        # A counter can create the sitting before it is frozen; that is not "locked".
        ws.count_once(InMemorySittingStore([_lead()]), tenant_id=TENANT, mode="test", event_id="evt_1",
                      occurrence_id="occ_1", lead_id="lead_1", flag="live_attended", now=START)
        self.assertTrue(ws.is_frozen(_frozen(store)))

    def test_the_sweep_freezes_sessions_inside_the_lead_time_only(self):
        event = _event()
        self.assertFalse(ws.due_for_freezing(event, _occ(event), now=START - 1801))
        self.assertTrue(ws.due_for_freezing(event, _occ(event), now=START - 1800))
        self.assertTrue(ws.due_for_freezing(event, _occ(event), now=START + 600))
        self.assertFalse(ws.due_for_freezing(event, _occ(event), now=START + 3600 + 2 * 86_400))

    def test_test_and_live_are_separate_sittings(self):
        self.assertNotEqual(ws.sitting_key("test", "evt_1", "occ_1"), ws.sitting_key("live", "evt_1", "occ_1"))
        with self.assertRaises(ValueError):
            ws.sitting_key("", "evt_1", "occ_1")


class TheRoomIsToldOnlyWhatItMayKnowTests(unittest.TestCase):
    def setUp(self):
        self.store = InMemorySittingStore()
        self.sitting = _frozen(self.store)
        self.event = _event()

    def _state(self, now, lead=None, sitting="frozen"):
        return ws.room_state(self.event, _occ(self.event), self.sitting if sitting == "frozen" else sitting,
                             lead or _lead(), now=now)

    def test_nothing_playable_or_for_sale_before_the_start(self):
        state = self._state(START - 10)
        self.assertEqual(state["phase"], "upcoming")
        self.assertNotIn("recording", state)
        self.assertNotIn("offer", state)

    def test_the_two_offers_of_one_webinar_are_bought_independently(self):
        """A webinar may sell one thing after registering and another in the room (§24.9). Having the
        first is not having the second: the room still offers its own product, and only its own
        purchase turns the card into a thank-you."""
        after_registering = {"order_id": "ord_pr", "source": "post_registration", "product_id": "prod_workbook", "amount": 200}
        in_the_room = {"order_id": "ord_room", "source": "webinar_room", "product_id": "prod_course", "amount": 49700}
        bought_the_workbook = self._state(START + 1200, lead=_lead(purchases=[after_registering]))
        self.assertNotIn("bought", bought_the_workbook)
        self.assertEqual(bought_the_workbook["offer"]["amount"], 49700)
        bought_both = self._state(START + 1200, lead=_lead(purchases=[after_registering, in_the_room]))
        self.assertTrue(bought_both["bought"])
        self.assertNotIn("offer", bought_both)
        # ...and each way round for "has it".
        self.assertFalse(ws.has_bought(_lead(purchases=[after_registering]), "prod_course"))
        self.assertFalse(ws.has_bought(_lead(purchases=[in_the_room]), "prod_workbook"))
        self.assertTrue(ws.has_bought(_lead(purchases=[after_registering]), "prod_workbook"))

    def test_recording_and_offer_while_it_runs(self):
        state = self._state(START + 5)
        self.assertEqual(state["recording"], {"src": "https://media.example.com/recording.mp4"})
        # Not on sale yet: the room is told when to ask, and nothing about what it will be shown.
        self.assertNotIn("offer", state)
        self.assertEqual(state["offer_due_at"], START + 1200)
        state = self._state(START + 1200)
        self.assertEqual(state["offer"]["amount"], 49700)
        self.assertEqual(state["offer"]["appears_at_seconds"], 1200)
        self.assertNotIn("offer_due_at", state)

    def test_the_replay_gives_the_recording_until_its_window_closes(self):
        self.assertEqual(self._state(START + 3600 + 60)["phase"], "replay")
        self.assertIn("recording", self._state(START + 3600 + 60))
        closed = self._state(START + 3600 + 2 * 86_400)
        self.assertEqual(closed["phase"], "closed")
        self.assertNotIn("recording", closed)
        self.assertNotIn("offer", closed)

    def test_with_no_replay_the_ended_screen_sells_but_does_not_play(self):
        self.event = _event(replay_days=0)
        state = self._state(START + 3600 + 60)
        self.assertEqual(state["phase"], "ended")
        self.assertNotIn("recording", state)
        self.assertIn("offer", state)
        self.assertEqual(self._state(START + 3600 + ws.ENDED_SCREEN_SECONDS)["phase"], "closed")

    def test_an_unfrozen_session_discloses_nothing(self):
        state = self._state(START + 5, sitting={"n_live_attended": 3})
        self.assertNotIn("recording", state)
        self.assertNotIn("offer", state)

    def test_someone_who_bought_is_thanked_instead_of_asked_again(self):
        state = self._state(START + 1500, lead=_lead(purchases=[{"product_id": "prod_course", "order_id": "o1"}]))
        self.assertTrue(state["bought"])
        self.assertNotIn("offer", state)


class WhoMayBuyTests(unittest.TestCase):
    def setUp(self):
        self.store = InMemorySittingStore()
        self.sitting = _frozen(self.store)
        self.event = _event()

    def _buy(self, now=START + 1300, lead=None, offer_id="off_room", sitting=None, occurrence_id="occ_1"):
        return ws.authorize_room_purchase(lead or _lead(), self.event, _occ(self.event, occurrence_id),
                                          self.sitting if sitting is None else sitting,
                                          offer_id=offer_id, now=now)

    def test_a_registrant_buys_from_the_room_at_the_regular_price(self):
        decision = self._buy()
        self.assertEqual((decision["source"], decision["basis"]), ("webinar_room", "regular"))
        self.assertEqual(decision["price"]["unit_amount"], 49700)

    def test_after_the_session_the_source_is_the_replay(self):
        self.assertEqual(self._buy(now=START + 3700)["source"], "webinar_replay")

    def test_the_token_the_session_the_event_and_the_mode_are_all_checked(self):
        ws.verify_registrant(_lead(), "tok_right", mode="test", event_id="evt_1", occurrence_id="occ_1")
        refusals = {
            "wrong token": dict(lead=_lead(), token="tok_wrong"),
            "no token": dict(lead=_lead(), token=""),
            "no such registration": dict(lead=None, token="tok_right"),
            "another session": dict(lead=_lead(), token="tok_right", occurrence_id="occ_2"),
            "another event": dict(lead=_lead(), token="tok_right", event_id="evt_2"),
            "seat given back": dict(lead=_lead(status="archived"), token="tok_right"),
        }
        for name, case in refusals.items():
            with self.subTest(name), self.assertRaises(ws.Refused) as raised:
                ws.verify_registrant(case["lead"], case["token"], mode="test",
                                     event_id=case.get("event_id", "evt_1"),
                                     occurrence_id=case.get("occurrence_id", "occ_1"))
            # One answer for all of them: nothing here says which registrations exist.
            self.assertEqual(raised.exception.code, "not_registered")
        for name, lead in {"the other mode": _lead(stripe_mode="live"), "no recorded mode": _lead(stripe_mode="")}.items():
            with self.subTest(name), self.assertRaises(ws.Refused) as raised:
                ws.verify_registrant(lead, "tok_right", mode="test", event_id="evt_1", occurrence_id="occ_1")
            self.assertEqual(raised.exception.code, "wrong_mode")

    def test_an_offer_that_is_not_in_the_sessions_terms_is_refused(self):
        with self.assertRaises(ws.Refused) as raised:
            self._buy(offer_id="off_someone_elses")
        self.assertEqual(raised.exception.code, "offer_unavailable")

    def test_not_before_the_start_nor_before_the_reveal(self):
        for now in (START - 5, START + 1199):
            with self.subTest(now), self.assertRaises(ws.Refused) as raised:
                self._buy(now=now)
            self.assertEqual(raised.exception.code, "not_available_yet")
        self._buy(now=START + 1200)

    def test_not_after_the_window_closes_and_not_when_cancelled(self):
        with self.assertRaises(ws.Refused) as raised:
            self._buy(now=START + 3600 + 2 * 86_400)
        self.assertEqual(raised.exception.code, "webinar_closed")
        with self.assertRaises(ws.Refused) as raised:
            self._buy(sitting={**self.sitting, "status": "cancelled"})
        self.assertEqual(raised.exception.code, "session_cancelled")

    def test_an_unfrozen_session_sells_nothing(self):
        with self.assertRaises(ws.Refused):
            self._buy(sitting={})

    def test_the_same_product_is_not_sold_twice(self):
        with self.assertRaises(ws.Refused) as raised:
            self._buy(lead=_lead(purchases=[{"product_id": "prod_course"}]))
        self.assertEqual(raised.exception.code, "already_bought")

    def test_editing_or_archiving_the_product_changes_neither_the_card_nor_the_charge(self):
        # The tenant doubles the price and archives the product while the session runs.
        edited = _product(status="archived")
        edited["prices"][0].update(unit_amount=99900, stripe_price_id="price_NEW")
        decision = self._buy()
        offer, products, selected = ws.checkout_documents(decision, tenant_id=TENANT, mode="test", product=edited)
        from stripe_link.domain.pricing import resolve_offer
        resolved = resolve_offer(offer, products, selected)
        self.assertEqual(resolved["items"][0]["unit_amount"], 49700)
        self.assertEqual(products["prod_course"]["prices"][0]["stripe_price_id"], "price_STRIPE1")
        self.assertEqual(ws.room_state(self.event, _occ(self.event), self.sitting, _lead(),
                                       now=START + 1300)["offer"]["amount"], 49700)

    def test_an_archived_stripe_price_is_charged_as_the_same_amount_inline(self):
        offer, products, _ = ws.checkout_documents(self._buy(), tenant_id=TENANT, mode="test",
                                                   inline_price=True)
        price = products["prod_course"]["prices"][0]
        self.assertNotIn("stripe_price_id", price)
        self.assertEqual(price["unit_amount"], 49700)


class ThePostRegistrationPurchaseTests(unittest.TestCase):
    def _buy(self, now=START - 3600, lead=None, offer_id="off_reg", product=None, offer="default"):
        event = _event()
        product = product or _product()
        return ws.authorize_post_registration(
            lead or _lead(), event, _occ(event), _offer("off_reg") if offer == "default" else offer,
            {"prod_course": product}, offer_id=offer_id, now=now)

    def test_it_charges_the_post_registration_price_the_server_chose(self):
        decision = self._buy()
        self.assertEqual(decision["source"], "post_registration")
        self.assertEqual(decision["price"]["unit_amount"], 2700)
        offer, products, selected = ws.checkout_documents(decision, tenant_id=TENANT, mode="test", product=_product())
        from stripe_link.domain.pricing import resolve_offer
        self.assertEqual(resolve_offer(offer, products, selected)["subtotal"], 2700)

    def test_only_on_the_offer_the_registration_was_made_on(self):
        with self.assertRaises(ws.Refused):
            self._buy(offer_id="off_other", offer=_offer("off_other"))
        with self.assertRaises(ws.Refused):
            self._buy(lead=_lead(offer_id="off_elsewhere"))

    def test_it_ends_when_the_session_starts(self):
        with self.assertRaises(ws.Refused) as raised:
            self._buy(now=START)
        self.assertEqual(raised.exception.code, "offer_ended")

    def test_no_item_or_an_archived_product_is_refused(self):
        without = _product()
        without["prices"] = without["prices"][:1]
        for product in (without, _product(status="archived")):
            with self.assertRaises(ws.Refused):
                self._buy(product=product)


class CountingTests(unittest.TestCase):
    def setUp(self):
        self.store = InMemorySittingStore([_lead(), _lead(lead_id="lead_2", attend_token="t2")])
        self.at = dict(tenant_id=TENANT, mode="test", event_id="evt_1", occurrence_id="occ_1")
        self.key = ws.sitting_key("test", "evt_1", "occ_1")

    def _purchase(self, order_id="ord_1", lead_id="lead_1", source="webinar_room", amount=49700):
        return ws.record_purchase(self.store, **self.at, lead_id=lead_id, order_id=order_id, source=source,
                                  basis="regular", amount=amount, currency="usd", product_id="prod_course",
                                  offer_id="off_room", now=START + 1500)

    def _recount(self):
        leads = [self.store.lead(TENANT, "lead_1"), self.store.lead(TENANT, "lead_2")]
        return ws.recount(self.store, leads, **self.at)

    def test_a_stage_is_counted_once_per_registrant(self):
        for _ in range(3):
            ws.count_once(self.store, **self.at, lead_id="lead_1", flag="live_attended", now=START + 1)
        ws.count_once(self.store, **self.at, lead_id="lead_2", flag="live_attended", now=START + 2)
        self.assertEqual(self.store.get(TENANT, self.key)["n_live_attended"], 2)
        self.assertEqual(self.store.lead(TENANT, "lead_1")["funnel_live_attended"], START + 1)

    def test_a_flag_for_a_registration_that_does_not_exist_counts_nothing(self):
        self.assertFalse(ws.count_once(self.store, **self.at, lead_id="lead_gone", flag="live_attended", now=START))
        self.assertIsNone(self.store.get(TENANT, self.key))

    def test_a_redelivered_payment_changes_nothing(self):
        self.assertEqual(self._purchase(), {"counted": True, "first_for_buyer": True})
        before = self.store.get(TENANT, self.key)
        self.assertEqual(self._purchase(), {"counted": False, "first_for_buyer": False})
        self.assertEqual(self.store.get(TENANT, self.key), before)
        self.assertEqual(before["n_purchases_webinar_room"], 1)
        self.assertEqual(before["paid_webinar_room_regular"], 49700)
        self.assertEqual(len(self.store.lead(TENANT, "lead_1")["purchases"]), 1)

    def test_purchases_and_buyers_are_separate_counts(self):
        self._purchase("ord_1")
        self._purchase("ord_2")
        self._purchase("ord_3", source="webinar_replay")
        sitting = self.store.get(TENANT, self.key)
        self.assertEqual(sitting["n_purchases_webinar_room"], 2)
        self.assertEqual(sitting["n_buyers_webinar_room"], 1)
        self.assertEqual(sitting["n_buyers_webinar_replay"], 1)

    def test_a_purchase_whose_registration_has_gone_is_still_counted(self):
        self.assertTrue(self._purchase(lead_id="lead_gone")["counted"])
        self.assertEqual(self.store.get(TENANT, self.key)["paid_webinar_room_regular"], 49700)

    def test_a_redelivered_refund_changes_nothing_and_partials_converge(self):
        self._purchase()
        refund = lambda total: ws.record_refund(self.store, **self.at, order_id="ord_1", refunded_total=total)
        self.assertEqual(refund(10000), 10000)
        self.assertEqual(refund(10000), 0)
        self.assertEqual(self.store.get(TENANT, self.key)["refunded_webinar_room_regular"], 10000)
        self.assertEqual(self.store.get(TENANT, self.key)["n_purchases_webinar_room"], 1)
        self.assertNotIn("n_refunded_purchases_webinar_room", self.store.get(TENANT, self.key))
        # The rest, delivered twice.
        self.assertEqual(refund(49700), 39700)
        self.assertEqual(refund(49700), 0)
        sitting = self.store.get(TENANT, self.key)
        self.assertEqual(sitting["refunded_webinar_room_regular"], 49700)
        self.assertEqual(sitting["n_refunded_purchases_webinar_room"], 1)
        self.assertEqual(sitting["n_refunded_buyers_webinar_room"], 1)

    def test_a_full_refund_takes_nothing_out_of_the_history(self):
        """What was sold, and to how many people, stays true after the money goes back. The refund is
        counted beside it, and what is left is derived."""
        self._purchase()
        ws.record_refund(self.store, **self.at, order_id="ord_1", refunded_total=49700)
        sitting = self.store.get(TENANT, self.key)
        self.assertEqual((sitting["n_purchases_webinar_room"], sitting["n_buyers_webinar_room"]), (1, 1))
        self.assertEqual(sitting["paid_webinar_room_regular"], 49700)
        net = ws.net_figures(sitting)
        self.assertEqual((net["net_purchases_webinar_room"], net["net_buyers_webinar_room"],
                          net["net_sales_webinar_room"]), (0, 0, 0))
        lead = self.store.lead(TENANT, "lead_1")
        self.assertEqual([p["order_id"] for p in lead["purchases"]], ["ord_1"], "the purchase is still on record")
        self.assertEqual(lead["refunded_orders"], ["ord_1"])
        self.assertEqual(len(self.store.query(TENANT, ws.orders_prefix("test", "evt_1", "occ_1"))), 1)
        self.assertEqual(len(self.store.query(TENANT, ws.buyers_prefix("test", "evt_1", "occ_1"))), 1)
        self.assertTrue(self._recount()["matches"], self._recount()["differences"])

    def test_a_buyer_with_one_purchase_left_is_not_a_refunded_buyer(self):
        self._purchase("ord_1")
        self._purchase("ord_2")
        ws.record_refund(self.store, **self.at, order_id="ord_1", refunded_total=49700)
        sitting = self.store.get(TENANT, self.key)
        self.assertEqual(sitting["n_refunded_purchases_webinar_room"], 1)
        self.assertNotIn("n_refunded_buyers_webinar_room", sitting)
        self.assertEqual(ws.net_figures(sitting)["net_buyers_webinar_room"], 1)
        ws.record_refund(self.store, **self.at, order_id="ord_2", refunded_total=49700)
        self.assertEqual(ws.net_figures(self.store.get(TENANT, self.key))["net_buyers_webinar_room"], 0)
        self.assertTrue(self._recount()["matches"], self._recount()["differences"])

    def test_buying_again_after_a_refund_makes_them_a_standing_buyer_again_not_a_second_buyer(self):
        self._purchase("ord_1")
        ws.record_refund(self.store, **self.at, order_id="ord_1", refunded_total=49700)
        self.assertEqual(self._purchase("ord_2"), {"counted": True, "first_for_buyer": False})
        sitting = self.store.get(TENANT, self.key)
        self.assertEqual((sitting["n_buyers_webinar_room"], sitting["n_purchases_webinar_room"]), (1, 2))
        self.assertEqual(ws.net_figures(sitting)["net_buyers_webinar_room"], 1)
        self.assertTrue(self._recount()["matches"], self._recount()["differences"])

    def test_a_redelivered_purchase_does_not_count_the_buyer_twice(self):
        self._purchase("ord_1")
        self.assertEqual(self._purchase("ord_1"), {"counted": False, "first_for_buyer": False})
        buyer = self.store.query(TENANT, ws.buyers_prefix("test", "evt_1", "occ_1"))[0]
        self.assertEqual(buyer["orders"], 1)
        self.assertEqual(len(self.store.lead(TENANT, "lead_1")["purchases"]), 1)

    def test_a_buyer_recorded_before_the_tallies_existed_is_refunded_correctly(self):
        """The one real buyer on DEV was written before `orders` existed on the record."""
        self._purchase()
        key = ws.buyer_key("test", "evt_1", "occ_1", "webinar_room", "lead_1")
        for name in ("orders", "orders_refunded"):
            self.store.items[(TENANT, key)].pop(name, None)
        self.assertEqual(ws.record_refund(self.store, **self.at, order_id="ord_1", refunded_total=49700), 49700)
        self.assertEqual(self.store.get(TENANT, self.key)["n_refunded_buyers_webinar_room"], 1)
        self.assertEqual(self.store.get(TENANT, key)["orders_refunded"], 1)

    def test_a_full_refund_ends_having_it_and_a_partial_one_does_not(self):
        """The platform's own rule for a digital product: a partial refund keeps the download, a full
        one ends it (domain/downloads.DOWNLOADABLE_STATUSES). The room says the same."""
        self._purchase()
        ws.record_refund(self.store, **self.at, order_id="ord_1", refunded_total=100)
        self.assertTrue(ws.has_bought(self.store.lead(TENANT, "lead_1"), "prod_course"))
        ws.record_refund(self.store, **self.at, order_id="ord_1", refunded_total=49700)
        self.assertFalse(ws.has_bought(self.store.lead(TENANT, "lead_1"), "prod_course"))
        self._purchase("ord_2")
        self.assertTrue(ws.has_bought(self.store.lead(TENANT, "lead_1"), "prod_course"))

    def test_a_refund_for_an_order_this_session_never_counted_is_ignored(self):
        self.assertEqual(ws.record_refund(self.store, **self.at, order_id="ord_unknown", refunded_total=500), 0)

    def test_a_recount_matches_and_reports_a_counter_that_drifted(self):
        ws.count_once(self.store, **self.at, lead_id="lead_1", flag="live_attended", now=START)
        ws.count_once(self.store, **self.at, lead_id="lead_1", flag="live_pitch", now=START)
        ws.count_once(self.store, **self.at, lead_id="lead_2", flag="replay_watched", now=START)
        self._purchase("ord_1")
        self._purchase("ord_2", lead_id="lead_2", source="webinar_replay", amount=20000)
        ws.record_refund(self.store, **self.at, order_id="ord_2", refunded_total=20000)
        result = self._recount()
        self.assertTrue(result["matches"], result["differences"])
        self.assertEqual(result["computed"]["n_live_attended"], 1)
        self.store.items[(TENANT, self.key)]["n_live_attended"] = 7
        self.assertEqual(self._recount()["differences"], {"n_live_attended": {"stored": 7, "computed": 1}})


class TheDynamoWritesTests(unittest.TestCase):
    """The shape handed to TransactWriteItems. Run against a real table on DEV as well (the P1 report)."""

    def setUp(self):
        self.store = DynamoSittingStore(events_table="jb-events-x", leads_table="jb-leads-x", client=object())

    def test_a_freeze_is_conditional_on_terms_being_absent(self):
        event = _event()
        rendered = self.store.render(ws.freeze_write(TENANT, "test", "evt_1", _occ(event), {"offer": None}))["Update"]
        self.assertEqual(rendered["TableName"], "jb-events-x")
        self.assertEqual(rendered["Key"], {"PK": {"S": "TENANT#ten_1"}, "SK": {"S": "SITTING#test#evt_1#occ_1"}})
        self.assertIn("attribute_not_exists", rendered["ConditionExpression"])
        self.assertIn("terms", rendered["ExpressionAttributeNames"].values())

    def test_a_flag_names_one_attribute_of_the_registration_and_never_rewrites_it(self):
        rendered = self.store.render(ws.Write(ws.LEADS, TENANT, "lead_1", set={"funnel_live_attended": 5},
                                              expect_exists=True, expect_absent=("funnel_live_attended",)))["Update"]
        self.assertEqual(rendered["TableName"], "jb-leads-x")
        self.assertEqual(rendered["Key"]["SK"], {"S": "LEAD_SUBMISSION#lead_1"})
        self.assertTrue(rendered["UpdateExpression"].startswith("SET "))
        self.assertEqual(rendered["ConditionExpression"].count("attribute_"), 2)

    def test_an_order_record_is_put_once(self):
        rendered = self.store.render(ws.Write(ws.SITTINGS, TENANT, ws.order_key("test", "evt_1", "occ_1", "ord_1"),
                                              put={"order_id": "ord_1", "amount": 5}, expect_new=True))["Put"]
        self.assertEqual(rendered["Item"]["SK"], {"S": "SITTINGORDER#test#evt_1#occ_1#ord_1"})
        self.assertIn("attribute_not_exists", rendered["ConditionExpression"])

    def test_the_store_refuses_a_key_that_does_not_carry_the_mode(self):
        """The events table is not partitioned by mode, so the mode in the sort key IS the isolation.
        The store enforces it; a caller cannot forget it."""
        from stripe_link.repositories.documents import RepositoryError
        for key in ("SITTING#evt_1#occ_1", "SITTING#prod#evt_1#occ_1", "EVENT#evt_1", "SITTING#test#", ""):
            with self.subTest(key=key):
                with self.assertRaises(RepositoryError):
                    self.store.render(ws.Write(ws.SITTINGS, TENANT, key, add={"n_x": 1}))
                with self.assertRaises(RepositoryError):
                    self.store.get(TENANT, key)
                with self.assertRaises(RepositoryError):
                    self.store.query(TENANT, key)
        with self.assertRaises(RepositoryError):
            self.store.query("", ws.orders_prefix("test", "evt_1", "occ_1"))

    def test_one_sessions_orders_are_not_another_sessions(self):
        self.assertFalse(ws.order_key("test", "evt_1", "occ_12", "o").startswith(ws.orders_prefix("test", "evt_1", "occ_1")))
        self.assertFalse(ws.sitting_key("test", "evt_1", "occ_1").startswith(ws.orders_prefix("test", "evt_1", "occ_1")))


if __name__ == "__main__":
    unittest.main()
