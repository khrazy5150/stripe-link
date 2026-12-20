"""A registration acts in the mode it RECORDED, and only from a page of that mode
(plans/WEBINAR_SALES.md §22.14).

Two DEV registrations recorded live mode on a link that now serves the test page. They are left as they
are -- and this is the proof that such a link and its credential open no room, start no purchase, change
no seat and count nothing on the other mode's page, in either direction.
"""
import json
import unittest

from stripe_link.domain import webinar_sales as ws
from tests.test_registrant_checkout import RegistrantCheckoutCase
from tests.test_webinar_room_state import START, TENANT, TOKEN, World, _lead

OTHER = {"live": "test", "test": "live"}


def GONE(now):
    """What a link that is not a registration on this page is told (§26.22): that, and nothing else."""
    return {"status": "accepted", "room": {"phase": "unavailable", "now": now}}


class OnTheOtherModesPage(World):
    def recorded(self, mode):
        self.leads.put(_lead(stripe_mode=mode))
        self.store.transact([ws.materialize_write(TENANT, mode, "ev_1", {"occurrence_id": "o1", "starts_at": START},
                                                  seats=1)])
        return json.dumps([self.leads.get(TENANT, "lead_1"), sorted(self.store.items.items())], sort_keys=True,
                          default=str)

    def stored(self):
        return json.dumps([self.leads.get(TENANT, "lead_1"), sorted(self.store.items.items())], sort_keys=True,
                          default=str)

    def test_no_room_is_opened(self):
        for mode in ("live", "test"):
            with self.subTest(recorded=mode):
                before = self.recorded(mode)
                self.assertEqual(self.beacon(mode=OTHER[mode], action="room"), GONE(self.now),
                                 "the same answer as a wrong token: no session, no recording, no offer")
                self.assertEqual(self.stored(), before, "nothing frozen, counted or marked in either mode")

    def test_watching_is_not_counted(self):
        for mode in ("live", "test"):
            with self.subTest(recorded=mode):
                before = self.recorded(mode)
                self.now = START + 700
                self.assertEqual(self.beacon(mode=OTHER[mode], position=700, played=650, offer_seen=True),
                                 GONE(self.now))
                self.assertEqual(self.stored(), before, "no attendance, no funnel stage, no counter")

    def test_the_seat_is_not_given_back(self):
        for mode in ("live", "test"):
            with self.subTest(recorded=mode):
                before = self.recorded(mode)
                self.beacon(mode=OTHER[mode], action="unregister")
                self.assertEqual(self.stored(), before)
                self.assertEqual(self.store.get(TENANT, ws.sitting_key(mode, "ev_1", "o1"))[ws.SEATS], 1)

    def test_on_its_own_modes_page_it_works_and_touches_only_its_own_mode(self):
        self.recorded("live")
        self.offers.put({**self.offers.get(TENANT, "off_room"), "stripe_mode": "live"})
        self.catalog = lambda mode: (self.offers, self.products)
        room = self.beacon(mode="live", position=5)["room"]
        self.assertEqual(room["phase"], "live")
        self.assertIsNone(self.store.get(TENANT, ws.sitting_key("test", "ev_1", "o1")))
        self.beacon(mode="live", action="unregister")
        self.assertEqual(self.leads.get(TENANT, "lead_1")["status"], "archived")
        self.assertEqual(self.store.get(TENANT, ws.sitting_key("live", "ev_1", "o1"))[ws.SEATS], 0)

    def test_a_registration_that_recorded_no_mode_gets_no_room_and_can_still_leave(self):
        lead = _lead()
        lead.pop("stripe_mode")
        self.leads.put(lead)
        self.assertEqual(self.beacon(mode="test", action="room"), GONE(self.now))
        self.assertEqual(self.store.items, {})
        self.beacon(mode="test", action="unregister")
        self.assertEqual(self.leads.get(TENANT, "lead_1")["status"], "archived")

    def test_a_page_published_before_pages_said_their_mode_still_serves_its_own_registrants(self):
        self.assertIn("room", self.beacon(position=5))


class NoPurchaseStartsFromTheOtherModesPage(RegistrantCheckoutCase):
    def test_a_live_registration_on_a_test_page_and_the_reverse(self):
        for mode in ("live", "test"):
            with self.subTest(recorded=mode):
                self.leads.put({**self.lead, "stripe_mode": mode})
                self.refused(self.buy(mode=OTHER[mode]), "wrong_mode")
                self.refused(self.buy(mode=OTHER[mode], source="post_registration", offer_id="off_reg"), "wrong_mode")
                self.assertNotIn("checkout_sessions", self.leads.get(self.lead["tenant_id"], "lead_1"))
                self.assertEqual(self.sittings.items, {}, "no order, buyer or counter in either mode")


class ThePageSaysItsMode(unittest.TestCase):
    def test_every_registrant_request_carries_the_mode_the_page_was_published_in(self):
        from stripe_link.runtime import html, webinar_room

        wrapped = html._wrap_event_states("<form></form>", {"sessions": []},
                                          page={"tenant_id": "t1", "stripe_mode": "live"}, api_base_url="https://api")
        self.assertIn('data-stripe-mode="live"', wrapped.split(">")[0])
        source = open(html.__file__).read() + open(webinar_room.__file__).read()
        self.assertIn("attend_token: regKey, mode: regMode }", source)
        self.assertIn("attend_token: regKey, mode: regMode, action: 'unregister'", source)
        self.assertIn("source: 'room', mode: regMode || undefined", source)


if __name__ == "__main__":
    unittest.main()
