"""The room offer's clock (plans/WEBINAR_SALES.md P2 acceptance).

The limited-time price is the product's flash sale price, on sale from the moment the offer appears for a
number of minutes, by the SERVER's clock. Each class holds one promise of §6 and §14.3.
"""
import json
import unittest
from unittest import mock

from sitting_fakes import InMemorySittingStore
from stripe_link.domain import webinar_sales as ws
from stripe_link.domain.documents import DocumentValidationError  # noqa: F401 - documents the save path
from test_registrant_checkout import RegistrantCheckoutCase, START, TENANT
from test_registrant_checkout import _product as _checkout_product

_RETURN_HOSTS = mock.patch("stripe_link.return_url_policy.allowed_hosts", return_value={"pages.example.com"})


def setUpModule():
    _RETURN_HOSTS.start()


def tearDownModule():
    _RETURN_HOSTS.stop()


APPEARS = START + 1200          # 20 minutes in
FLASH_ENDS = APPEARS + 15 * 60  # a 15-minute clock
END = START + 3600


def _event(**room):
    offer = {"offer_id": "off_room", "appears_at_seconds": 1200, "flash_minutes": 15, **room}
    return {"tenant_id": TENANT, "event_id": "evt_1", "title": "Selling with AI", "delivery": "auto",
            "video_url": "https://media.example.com/r.mp4", "duration_minutes": 60, "replay_days": 2,
            "room_offer": offer, "occurrences": [{"occurrence_id": "occ_1", "starts_at": START}]}


def _product(flash=19700, **flash_overrides):
    product = _checkout_product()
    if flash is not None:
        product["prices"].append({"price_id": "price_flash", "context": "flash_sale", "unit_amount": flash,
                                  "currency": "usd", "pricing_model": "one_time",
                                  "stripe_price_id": "price_STRIPE_FLASH", **flash_overrides})
    return product


def _offer():
    return {"tenant_id": TENANT, "offer_id": "off_room", "status": "active", "context": "standard",
            "stripe_mode": "test", "items": [{"product_id": "prod_course", "price_id": "price_std", "quantity": 1}]}


def _terms(event=None, product=None):
    product = product or _product()
    return ws.build_terms(event or _event(), _offer(), {"prod_course": product}, now=START - 1800)


def _sitting(event=None, product=None):
    return {"terms": _terms(event, product), "status": "scheduled"}


def _occ(event):
    return ws.occurrence_of(event, "occ_1")


LEAD = {"tenant_id": TENANT, "lead_id": "lead_1", "event_id": "evt_1", "occurrence_id": "occ_1",
        "attend_token": "t", "stripe_mode": "test",
        # Let in to occ_1 before its cut-off (§26.39): the room's offer is for those admitted.
        "admitted_at": START, "admitted_occurrence_id": "occ_1"}


class TheWindowTests(unittest.TestCase):
    def test_it_is_derived_from_the_session_not_from_the_viewer(self):
        event = _event()
        self.assertEqual(ws.offer_window(event, _occ(event), _terms(event)["offer"]), (APPEARS, FLASH_ENDS))

    def test_no_minutes_or_no_price_is_no_clock(self):
        for event, product in ((_event(flash_minutes=0), _product()), (_event(), _product(flash=None))):
            terms = _terms(event, product)
            self.assertEqual(ws.offer_window(event, _occ(event), terms["offer"]), (APPEARS, 0))
            self.assertNotIn("flash", terms["offer"])

    def test_it_never_outlasts_the_recording(self):
        event = _event()
        offer = {**_terms(event)["offer"], "flash_minutes": 600}
        self.assertEqual(ws.offer_window(event, _occ(event), offer), (APPEARS, END))

    def test_a_clock_that_would_outlast_the_recording_is_refused_where_it_is_set(self):
        with self.assertRaisesRegex(ValueError, "must end before the recording does"):
            ws.validate_room_offer(_event(flash_minutes=41))
        ws.validate_room_offer(_event(flash_minutes=40))
        for bad in (-1, 1.5, "15", True):
            with self.subTest(bad), self.assertRaises(ValueError):
                ws.validate_room_offer(_event(flash_minutes=bad))


class ThePriceBehindTheClockTests(unittest.TestCase):
    def test_it_is_the_products_flash_sale_price_and_it_is_frozen(self):
        offer = _terms()["offer"]
        self.assertEqual(offer["flash"], {"price_id": "price_flash", "stripe_price_id": "price_STRIPE_FLASH",
                                          "unit_amount": 19700, "currency": "usd"})
        self.assertEqual(offer["flash_minutes"], 15)
        self.assertEqual(offer["regular"]["unit_amount"], 49700)

    def test_a_clock_with_no_price_behind_it_is_refused_at_save_and_says_what_to_do(self):
        problems = {
            "none": _product(flash=None),
            "not lower": _product(flash=49700),
            "other currency": _product(currency="eur"),
            "subscription": _product(pricing_model="recurring", recurring={"interval": "month", "interval_count": 1}),
            "switched off": _product(active=False),
        }
        for name, product in problems.items():
            with self.subTest(name):
                self.assertTrue(ws.room_offer_problem(_event(), _offer(), {"prod_course": product}))
        self.assertEqual(ws.room_offer_problem(_event(), _offer(), {"prod_course": _product()}), "")
        self.assertEqual(ws.room_offer_problem(_event(flash_minutes=0), _offer(),
                                               {"prod_course": _product(flash=None)}), "")

    def test_a_price_removed_after_saving_freezes_with_the_regular_price_and_the_reason(self):
        terms = _terms(product=_product(flash=None))
        self.assertEqual(terms["offer"]["regular"]["unit_amount"], 49700)
        self.assertIn("flash sale price", terms["clock_problem"])


class WhatTheRoomIsToldTests(unittest.TestCase):
    def _state(self, now, **kwargs):
        event = _event()
        return ws.room_state(event, _occ(event), _sitting(event, **kwargs), LEAD, now=now)

    def test_nothing_about_the_price_or_the_clock_before_the_offer_appears(self):
        state = self._state(APPEARS - 1)
        self.assertNotIn("offer", state)
        self.assertEqual(state["offer_due_at"], APPEARS)
        self.assertNotIn("19700", json.dumps(state))

    def test_inside_the_window_both_prices_the_end_and_the_servers_clock(self):
        state = self._state(APPEARS + 60)
        self.assertEqual(state["offer"]["amount"], 49700)
        self.assertEqual(state["offer"]["flash"], {"amount": 19700, "ends_at": FLASH_ENDS})
        self.assertEqual(state["now"], APPEARS + 60)

    def test_refreshing_or_arriving_late_gets_the_same_end_not_a_new_clock(self):
        ends = {self._state(now)["offer"]["flash"]["ends_at"] for now in (APPEARS, APPEARS + 400, FLASH_ENDS - 1)}
        self.assertEqual(ends, {FLASH_ENDS})

    def test_after_the_clock_the_ended_screen_and_the_replay_show_the_regular_price_only(self):
        for now in (FLASH_ENDS, END - 1, END + 60, END + 86_400):
            with self.subTest(now - START):
                offer = self._state(now)["offer"]
                self.assertEqual(offer["amount"], 49700)
                self.assertNotIn("flash", offer)

    def test_with_no_clock_there_is_only_the_regular_price(self):
        self.assertNotIn("flash", self._state(APPEARS + 60, product=_product(flash=None))["offer"])


class TheServerChoosesThePriceTests(unittest.TestCase):
    """§14.3, row by row. `basis` is what the room was showing; the clock is the server's."""

    def _decide(self, now, basis, **kwargs):
        event = _event()
        return ws.authorize_room_purchase(LEAD, event, _occ(event), _sitting(event, **kwargs),
                                          offer_id="off_room", now=now, basis=basis)

    def test_one_second_before_the_end_is_the_limited_time_price_and_locked(self):
        decision = self._decide(FLASH_ENDS - 1, "flash")
        self.assertEqual((decision["basis"], decision["price"]["unit_amount"], decision["price_context"]),
                         ("flash", 19700, "flash_sale"))
        self.assertEqual(decision["lock_seconds"], 30 * 60)
        self.assertEqual(decision["source"], "webinar_room")

    def test_at_the_end_and_after_it_the_claim_is_refused_and_nothing_is_substituted(self):
        for now in (FLASH_ENDS, FLASH_ENDS + 1, END - 1):
            with self.subTest(now - START), self.assertRaises(ws.Refused) as raised:
                self._decide(now, "flash")
            self.assertEqual((raised.exception.code, raised.exception.message),
                             ("offer_ended", "This offer has ended."))

    def test_the_regular_price_can_be_bought_at_any_point_and_is_never_lowered(self):
        for now in (APPEARS, FLASH_ENDS - 1, FLASH_ENDS, END + 60):
            with self.subTest(now - START):
                decision = self._decide(now, "regular")
                self.assertEqual((decision["basis"], decision["price"]["unit_amount"]), ("regular", 49700))
                self.assertNotIn("lock_seconds", decision)

    def test_before_the_offer_appears_neither_price_can_be_bought(self):
        for basis in ("flash", "regular"):
            with self.subTest(basis), self.assertRaises(ws.Refused) as raised:
                self._decide(APPEARS - 1, basis)
            self.assertEqual(raised.exception.code, "not_available_yet")

    def test_the_ended_screen_and_the_replay_sell_only_the_regular_price(self):
        for now in (END + 1, END + 3600):
            with self.subTest(now - START):
                with self.assertRaises(ws.Refused) as raised:
                    self._decide(now, "flash")
                self.assertEqual(raised.exception.code, "offer_ended")
                self.assertEqual(self._decide(now, "regular")["source"], "webinar_replay")

    def test_with_no_clock_there_is_no_limited_time_price_to_claim(self):
        with self.assertRaises(ws.Refused) as raised:
            self._decide(APPEARS + 1, "flash", product=_product(flash=None))
        self.assertEqual(raised.exception.code, "offer_ended")


class CheckoutAtTheLimitedTimePriceTests(RegistrantCheckoutCase):
    def setUp(self):
        super().setUp()
        self.event["room_offer"]["flash_minutes"] = 15
        self.events.put(self.event)
        self.products.put(_product())
        self.now = APPEARS + 100

    def test_inside_the_window_it_charges_the_flash_price_and_says_so_on_the_order(self):
        self.assertEqual(self.buy(price_basis="flash")["statusCode"], 200)
        sent = self.sent()
        self.assertEqual(sent["line_items[0][price]"], "price_STRIPE_FLASH")
        self.assertEqual((sent["metadata[offer_source]"], sent["metadata[price_basis]"]), ("webinar_room", "flash"))

    def test_the_checkout_is_locked_for_half_an_hour_and_no_longer(self):
        self.buy(price_basis="flash")
        self.assertEqual(int(self.sent()["expires_at"]), self.now + 30 * 60 + ws.FLASH_LOCK_MARGIN_SECONDS)

    def test_asking_again_cannot_stretch_the_price_past_the_window_plus_one_lock(self):
        """Every request inside the window opens its own half-hour checkout; none can be opened after it.
        So the last moment the limited-time price can ever be paid is the window's end plus one lock,
        however often the button is pressed, the tab reopened or the request replayed."""
        latest = 0
        for moment in (APPEARS, APPEARS + 300, FLASH_ENDS - 1):
            self.now = moment
            self.assertEqual(self.buy(price_basis="flash")["statusCode"], 200)
            latest = max(latest, int(self.sent()["expires_at"]))
        self.assertLess(latest, FLASH_ENDS + 30 * 60 + ws.FLASH_LOCK_MARGIN_SECONDS)
        self.requests.clear()
        for moment in (FLASH_ENDS, FLASH_ENDS + 1, FLASH_ENDS + 1800, END + 60):
            self.now = moment
            self.refused(self.buy(price_basis="flash"), "offer_ended")

    def test_a_regular_price_checkout_carries_no_lock(self):
        self.buy()
        self.assertNotIn("expires_at", self.sent())
        self.assertEqual(self.sent()["line_items[0][price]"], "price_STRIPE_STD")

    def test_one_second_before_the_end_buys_and_one_second_after_is_told_it_ended(self):
        self.now = FLASH_ENDS - 1
        self.assertEqual(self.buy(price_basis="flash")["statusCode"], 200)
        self.requests.clear()
        self.now = FLASH_ENDS + 1
        response = self.buy(price_basis="flash")
        self.assertEqual(response["statusCode"], 409)
        self.assertEqual(json.loads(response["body"])["message"], "This offer has ended.")
        self.refused(response, "offer_ended")

    def test_the_browsers_own_idea_of_the_time_and_the_price_is_not_read(self):
        self.now = FLASH_ENDS + 1
        self.buy(price_basis="regular", now=APPEARS, ends_at=FLASH_ENDS + 9999, price_id="price_flash",
                 unit_amount=1)
        self.assertEqual(self.sent()["line_items[0][price]"], "price_STRIPE_STD")

    def test_the_replay_sells_at_the_regular_price(self):
        self.now = END + 600
        self.refused(self.buy(price_basis="flash"), "offer_ended")
        self.buy()
        sent = self.sent()
        self.assertEqual((sent["line_items[0][price]"], sent["metadata[offer_source]"],
                          sent["metadata[price_basis]"]), ("price_STRIPE_STD", "webinar_replay", "regular"))

    def test_a_flash_purchase_is_counted_under_its_own_basis(self):
        self.buy(price_basis="flash")
        lead = self.sittings.lead(TENANT, "lead_1")
        self.assertEqual(lead["checkout_sessions"][0]["basis"], "flash")

    def test_editing_the_product_mid_session_does_not_change_the_frozen_flash_price(self):
        self.buy(price_basis="flash")            # freezes
        self.requests.clear()
        self.products.put(_product(flash=100, stripe_price_id="price_STRIPE_CHEAPER"))
        self.buy(price_basis="flash")
        self.assertEqual(self.sent()["line_items[0][price]"], "price_STRIPE_FLASH")


class TheRoomScriptTests(unittest.TestCase):
    def setUp(self):
        from stripe_link.runtime import html, webinar_room
        self.room = "\n".join(webinar_room.ROOM_SCRIPT_LINES) if hasattr(webinar_room, "ROOM_SCRIPT_LINES") \
            else open(webinar_room.__file__).read()
        self.page = open(html.__file__).read()

    def test_it_counts_down_against_the_servers_clock(self):
        self.assertIn("roomSkew = body.room.now - Math.floor(Date.now() / 1000)", self.page)
        self.assertIn("flash.ends_at - (Math.floor(Date.now() / 1000) + roomSkew)", self.room)

    def test_it_says_which_price_was_showing_and_never_sends_an_amount(self):
        self.assertIn("price_basis: roomFlash(offer) ? 'flash' : 'regular'", self.room)
        self.assertNotIn("unit_amount", self.room)

    def test_a_refused_claim_drops_the_limited_time_price_from_the_card(self):
        # The refusal's code travels as `error` (error_response). The first version read `body.code`, which
        # is never there, so the card kept the ended price until the next beat -- found in a browser on DEV.
        from stripe_link.common import error_response
        body = json.loads(error_response("This offer has ended.", status_code=409, code="offer_ended")["body"])
        self.assertEqual(body["error"], "offer_ended")
        self.assertNotIn("code", body)
        self.assertIn("if (body.error === 'offer_ended' && roomState && roomState.offer) delete roomState.offer.flash;",
                      self.room)

    def test_the_whole_room_runs_on_the_servers_clock_not_the_devices(self):
        # A device an hour fast showed "ended" before the session began (DEV, 2026-12-15): the countdown
        # had been corrected and the room around it had not. No room decision reads the bare device clock.
        self.assertIn("const now = Math.floor(Date.now() / 1000) + roomSkew;", self.page)
        self.assertIn("Math.min(Math.floor(Date.now() / 1000) + roomSkew, endsAt) - startsAt", self.page)
        self.assertIn("applyRoom(Math.floor(Date.now() / 1000) + roomSkew);", self.room)
        bare = [line for line in self.room.splitlines()
                if "Date.now()" in line and "roomSkew" not in line]
        self.assertEqual(bare, [])
        # The first answer moves the room's clock by the whole difference, in either direction. Measured
        # one way only, a device an hour fast would then wait an hour before asking the server again.
        self.assertIn("Math.abs(now - roomAskedAt) >= every", self.room)

    def test_buyer_facing_words(self):
        self.assertIn("Limited-time price ends in ", self.room)
        for word in ("Flash sale ends", "flash price"):
            self.assertNotIn(word, self.room)


if __name__ == "__main__":
    unittest.main()
