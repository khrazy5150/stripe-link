"""The room is told its state by the server; sessions freeze before anything is disclosed
(plans/WEBINAR_SALES.md P1: §7.1 room state, §14.2 freeze, §16 what may be configured).

Three entry points freeze a session -- the sweep, an event save, and the registrant endpoint itself --
and they are exercised here through their real handlers, against the in-memory store.
"""
import json
import unittest

from fakes import FakeDocumentRepository
from handlers import event_reminders, events as events_handler, leads as leads_handler
from sitting_fakes import InMemorySittingStore
from stripe_link.domain import webinar_sales as ws

START = 1_800_000_000
TENANT = "t1"
TOKEN = "tok_registrant"
RECORDING = "https://media.example.com/secret-recording.mp4"


def _event(**overrides):
    event = {"schema_version": "1.0.0", "document_type": "event", "tenant_id": TENANT, "event_id": "ev_1",
             "title": "Selling with AI", "delivery": "auto", "video_url": RECORDING, "duration_minutes": 60,
             "replay_days": 1, "room_offer": {"offer_id": "off_room", "appears_at_seconds": 600},
             "occurrences": [{"occurrence_id": "o1", "starts_at": START, "timezone": "UTC", "status": "scheduled"}]}
    event.update(overrides)
    return event


def _product(**overrides):
    product = {"tenant_id": TENANT, "product_id": "prod_course", "name": "The Course", "status": "active",
               "product_type": "digital", "default_price_id": "price_std",
               "prices": [{"price_id": "price_std", "context": "standard", "unit_amount": 49700,
                           "currency": "usd", "pricing_model": "one_time", "stripe_price_id": "price_S"}]}
    product.update(overrides)
    return product


def _offer():
    return {"tenant_id": TENANT, "offer_id": "off_room", "status": "active", "context": "standard",
            "items": [{"product_id": "prod_course", "price_id": "price_std", "quantity": 1}]}


def _lead(**overrides):
    lead = {"schema_version": "1.0.0", "document_type": "lead_submission", "tenant_id": TENANT,
            "lead_id": "lead_1", "offer_id": "off_reg", "event_id": "ev_1", "occurrence_id": "o1",
            "attend_token": TOKEN, "stripe_mode": "test", "status": "new",
            "fields": {"email": "jane@example.com"}}
    lead.update(overrides)
    return lead


class World(unittest.TestCase):
    def setUp(self):
        self.events = FakeDocumentRepository("event_id")
        self.events.put(_event())
        self.offers = FakeDocumentRepository("offer_id")
        self.offers.put(_offer())
        self.products = FakeDocumentRepository("product_id")
        self.products.put(_product())
        self.leads = FakeDocumentRepository("lead_id")
        self.leads.put(_lead())
        self.store = InMemorySittingStore()
        # One set of registrations for both the handler's repository and the store's transactions.
        self.store.leads = _SharedLeads(self.leads)
        self.now = START + 30
        self.key = ws.sitting_key("test", "ev_1", "o1")

    def catalog(self, mode):
        return (self.offers, self.products) if mode == "test" else (FakeDocumentRepository("offer_id"),
                                                                   FakeDocumentRepository("product_id"))

    def beacon(self, **payload):
        body = {"tenant_id": TENANT, "lead_id": "lead_1", "attend_token": TOKEN, **payload}
        response = leads_handler.handler(
            {"httpMethod": "POST", "body": json.dumps(body)}, None, leads_repo=self.leads,
            offers_repo=self.offers, products_repo=self.products, events_repo=self.events,
            now_fn=lambda: self.now, sittings=self.store)
        self.assertEqual(response["statusCode"], 202)
        return json.loads(response["body"])


class _SharedLeads(dict):
    """Lets the in-memory store's transactions write the same documents the fake repository reads."""

    def __init__(self, repo):
        super().__init__()
        self.repo = repo

    def get(self, key, default=None):
        return self.repo.documents.get(key, default)

    def setdefault(self, key, default=None):
        return self.repo.documents.setdefault(key, default)

    def __setitem__(self, key, value):
        self.repo.documents[key] = value


class TheRoomStateReplyTests(World):
    def test_a_proven_registrant_is_given_the_recording_while_the_session_runs(self):
        room = self.beacon(position=5)["room"]
        self.assertEqual(room["phase"], "live")
        self.assertEqual(room["recording"], {"src": RECORDING})

    def test_the_offer_is_not_told_to_the_room_before_it_is_on_sale(self):
        """Its name and price would otherwise sit in every registrant's browser from the first second,
        for anyone who opens the network panel. The room is told only when to ask again."""
        room = self.beacon(position=5)["room"]
        self.assertNotIn("offer", room)
        self.assertEqual(room["offer_due_at"], START + 600)
        self.assertNotIn("49700", json.dumps(room))
        self.assertNotIn("The Course", json.dumps(room))
        self.now = START + 600
        room = self.beacon(position=600)["room"]
        self.assertEqual(room["offer"]["amount"], 49700)
        self.assertNotIn("offer_due_at", room)

    def test_no_valid_token_no_recording_and_nothing_to_tell_them_apart(self):
        # One answer for all three, and it carries nothing of the session (§26.22: it now SAYS the link is
        # not a registration, where it said nothing; it says the same to each).
        gone = {"status": "accepted", "room": {"phase": "unavailable", "now": self.now}}
        self.assertEqual(self.beacon(attend_token="tok_wrong"), gone)
        self.assertEqual(self.beacon(lead_id="lead_nobody"), gone)
        self.assertEqual(self.beacon(tenant_id="t_other"), gone)
        self.assertIsNone(self.store.get(TENANT, self.key), "a stranger must not be able to freeze a session")

    def test_nothing_is_given_before_the_start(self):
        self.now = START - 60
        room = self.beacon(action="room")["room"]
        self.assertEqual(room["phase"], "upcoming")
        self.assertNotIn("recording", room)
        self.assertNotIn("offer", room)

    def test_nor_after_the_replay_window_closes(self):
        self.now = START + 3600 + 86_400 + 1
        room = self.beacon(action="room")["room"]
        self.assertEqual(room["phase"], "closed")
        self.assertNotIn("recording", room)

    def test_a_seat_given_back_is_told_nothing_of_the_session(self):
        self.leads.put(_lead(status="archived"))
        self.assertEqual(self.beacon(position=5), {"status": "accepted", "room": {"phase": "unavailable", "now": self.now}})
        self.assertIsNone(self.store.get(TENANT, self.key), "and nothing is counted or frozen")

    def test_a_live_delivery_event_has_no_room_state(self):
        self.events.put(_event(delivery="live", join_url="https://zoom.example.com/j/1", room_offer=None))
        self.assertEqual(self.beacon(position=5), {"status": "accepted"})

    def test_the_first_request_freezes_the_session_and_later_edits_do_not_reach_the_room(self):
        self.beacon(position=5)
        self.assertTrue(ws.is_frozen(self.store.get(TENANT, self.key)))
        dearer = _product(status="archived")
        dearer["prices"][0]["unit_amount"] = 99900
        self.products.put(dearer)
        self.events.put(_event(video_url="https://media.example.com/another.mp4",
                               room_offer={"offer_id": "off_room", "appears_at_seconds": 5}))
        self.assertEqual(self.beacon(position=35)["room"]["recording"], {"src": RECORDING})
        self.now = START + 700
        room = self.beacon(position=700)["room"]
        self.assertEqual(room["recording"], {"src": RECORDING})
        self.assertEqual(room["offer"]["amount"], 49700)
        self.assertEqual(room["offer"]["appears_at_seconds"], 600)

    def test_someone_who_bought_is_no_longer_shown_the_card(self):
        self.beacon(position=5)
        ws.record_purchase(self.store, tenant_id=TENANT, mode="test", event_id="ev_1", occurrence_id="o1",
                           lead_id="lead_1", order_id="ord_1", source="webinar_room", basis="regular",
                           amount=49700, currency="usd", product_id="prod_course", offer_id="off_room",
                           now=self.now)
        room = self.beacon(position=700)["room"]
        self.assertTrue(room["bought"])
        self.assertNotIn("offer", room)

    def test_a_beacon_does_not_undo_a_purchase_recorded_between_its_read_and_its_write(self):
        # The beacon used to put back the whole registration it had read. It now names its own fields.
        self.beacon(position=5)
        self.leads.documents[(TENANT, "lead_1")]["purchases"] = [{"product_id": "prod_course"}]
        self.beacon(position=35)
        lead = self.leads.get(TENANT, "lead_1")
        self.assertEqual(lead["purchases"], [{"product_id": "prod_course"}])
        self.assertEqual(lead["attendance"]["furthest_position"], 35)


class TheFunnelIsCountedFromTheBeaconTests(World):
    def test_attending_reaching_the_pitch_and_seeing_the_offer_are_separate_and_counted_once(self):
        self.beacon(position=5, played=5)
        self.beacon(position=35, played=35)
        sitting = self.store.get(TENANT, self.key)
        self.assertEqual(sitting["n_live_attended"], 1)
        self.assertNotIn("n_live_pitch", sitting)
        self.now = START + 660
        self.beacon(position=650, played=60)
        self.beacon(position=650, played=60, offer_seen=True)
        self.beacon(position=680, played=90, offer_seen=True)
        sitting = self.store.get(TENANT, self.key)
        self.assertEqual((sitting["n_live_attended"], sitting["n_live_pitch"], sitting["n_live_offer_seen"]),
                         (1, 1, 1))

    def test_opening_the_replay_page_is_not_watching_the_replay(self):
        """Seen on DEV, 2026-12-15: a registrant's link opened after the session counted as a watched
        replay before the button had been pressed."""
        self.now = START + 3600 + 120
        self.beacon(action="room", rt=2, visit="v1")
        # The page being open after the session is not the replay being opened either (§26.42).
        self.assertNotIn("n_replay_opened", self.store.get(TENANT, self.key))
        self.beacon(action="room", rt=2, visit="v1", replay=True, replay_played=4, position=700)
        sitting = self.store.get(TENANT, self.key)
        self.assertEqual(sitting["n_replay_opened"], 1)
        self.assertNotIn("n_replay_watched", sitting)
        self.assertNotIn("n_replay_pitch", sitting)

    def test_five_seconds_of_playback_is_a_watched_replay_counted_once(self):
        self.now = START + 3600 + 120
        entered = {"action": "room", "rt": 2, "visit": "v1", "replay": True}
        self.beacon(**entered, replay_played=5, position=5)
        self.beacon(**entered, replay_played=40, position=700)
        self.beacon(**entered, replay_played=70, position=730)
        sitting = self.store.get(TENANT, self.key)
        self.assertEqual((sitting["n_replay_opened"], sitting["n_replay_watched"], sitting["n_replay_pitch"]),
                         (1, 1, 1))
        self.assertNotIn("n_live_attended", sitting)
        self.assertNotIn("attendance", self.leads.get(TENANT, "lead_1"))

    def test_asking_what_to_show_during_the_session_is_not_attending_it(self):
        """The same evidence the attendance record uses: the beacon sent while the recording plays."""
        self.beacon(action="room", played=30)
        self.assertNotIn("n_live_attended", self.store.get(TENANT, self.key) or {})
        self.assertNotIn("attendance", self.leads.get(TENANT, "lead_1"))
        self.beacon(position=5, played=5)
        self.assertEqual(self.store.get(TENANT, self.key)["n_live_attended"], 1)

    def test_a_player_that_has_only_just_started_is_not_yet_attendance(self):
        """One rule for the session and the replay: five seconds really played. The older attendance
        record agrees -- its first beacon credits no watched time."""
        self.beacon(position=2, played=2)
        self.beacon(position=700, played=4)
        sitting = self.store.get(TENANT, self.key) or {}
        self.assertNotIn("n_live_attended", sitting)
        self.assertNotIn("n_live_pitch", sitting)
        self.assertEqual(self.leads.get(TENANT, "lead_1")["attendance"]["watched_seconds"], 0)

    def test_the_card_cannot_be_reported_seen_before_it_is_on_sale(self):
        self.beacon(position=5, offer_seen=True)
        self.assertNotIn("n_live_offer_seen", self.store.get(TENANT, self.key))

    def test_no_tenant_facing_stage_name_implies_a_live_presenter(self):
        self.assertEqual(ws.FLAG_LABELS["live_attended"], "Attended scheduled session")
        self.assertEqual(set(ws.FLAG_LABELS), set(ws.FLAGS))
        for label in ws.FLAG_LABELS.values():
            self.assertNotIn("live", label.lower())


class TheSweepFreezesTests(World):
    def sweep(self, now):
        return event_reminders.handler({}, None, events_repo=self.events, leads_repo=self.leads,
                                       send_fn=lambda *a: None, now_fn=lambda: now, sittings=self.store,
                                       catalog_for=self.catalog, recording_check=lambda url: True)

    def book(self, mode="test"):
        """What a registration does: the session gets its record in that mode."""
        self.store.transact([ws.materialize_write(TENANT, mode, "ev_1", {"occurrence_id": "o1", "starts_at": START},
                                                  seats=1)])

    def test_a_booked_session_starting_within_thirty_minutes_is_frozen_in_its_own_mode_only(self):
        """It was frozen in BOTH modes, which wrote an offer-less live record for every session a tenant
        only ever tested (plans/WEBINAR_SALES.md §21.3)."""
        self.book("test")
        self.assertEqual(self.sweep(START - 1801)["frozen"], 0)
        self.assertEqual(self.sweep(START - 1700)["frozen"], 1)
        test = self.store.get(TENANT, self.key)
        self.assertEqual(test["terms"]["offer"]["regular"]["unit_amount"], 49700)
        self.assertTrue(test["terms"]["recording"]["reachable"])
        self.assertEqual(test[ws.SEATS], 1)
        self.assertIsNone(self.store.get(TENANT, ws.sitting_key("live", "ev_1", "o1")))

    def test_a_session_nobody_booked_is_frozen_in_no_mode(self):
        self.assertEqual(self.sweep(START - 1700)["frozen"], 0)
        self.assertEqual(self.store.items, {})

    def test_a_session_booked_in_both_modes_is_frozen_in_both_each_from_its_own_catalog(self):
        self.book("test"); self.book("live")
        self.assertEqual(self.sweep(START - 1700)["frozen"], 2)
        live = self.store.get(TENANT, ws.sitting_key("live", "ev_1", "o1"))
        # The offer does not exist in live mode here, so live registrants are sold nothing.
        self.assertIsNone(live["terms"]["offer"])
        self.assertEqual(live["terms"]["recording"]["url"], RECORDING)

    def test_a_second_sweep_writes_nothing(self):
        self.book("test")
        self.sweep(START - 1700)
        before = dict(self.store.items)
        self.assertEqual(self.sweep(START - 800)["frozen"], 0)
        self.assertEqual(self.store.items, before)

    def test_a_session_already_over_is_left_to_the_first_request_that_needs_it(self):
        self.assertEqual(self.sweep(START + 3600 + 5)["frozen"], 0)

    def test_a_live_delivery_event_is_not_frozen(self):
        self.events.put(_event(delivery="live", join_url="https://zoom.example.com/j/1", room_offer=None))
        self.assertEqual(self.sweep(START - 600)["frozen"], 0)


class SavingAnEventTests(World):
    def save(self, document, now=START - 86_400):
        return events_handler.handler(
            {"httpMethod": "POST", "body": json.dumps(document)}, None, events_repo=self.events,
            leads_repo=self.leads, now_fn=lambda: now, republish_fn=lambda *a: None, sittings=self.store,
            catalog_for=self.catalog)

    def test_a_room_offer_that_sells_a_digital_product_is_saved(self):
        self.events.documents.clear()
        response = self.save(_event())
        self.assertEqual(response["statusCode"], 201, response["body"])
        self.assertEqual(self.events.get(TENANT, "ev_1")["room_offer"]["offer_id"], "off_room")

    def test_a_room_offer_that_cannot_be_sold_is_refused_with_the_reason(self):
        self.events.documents.clear()
        cases = {"physical": _product(product_type="physical"),
                 "subscription": _product(prices=[{"price_id": "price_std", "context": "standard",
                                                   "unit_amount": 900, "currency": "usd",
                                                   "pricing_model": "recurring",
                                                   "recurring": {"interval": "month", "interval_count": 1}}])}
        for name, product in cases.items():
            with self.subTest(name):
                self.products.put(product)
                response = self.save(_event())
                self.assertEqual(response["statusCode"], 400)
                self.assertIn(name, json.loads(response["body"])["message"].lower())
                self.assertIsNone(self.events.get(TENANT, "ev_1"))

    def test_a_limited_time_price_with_nothing_behind_it_is_refused_with_both_ways_out(self):
        """P2: the product to edit is named, so the editor can link to it or turn the clock off."""
        self.events.documents.clear()
        clock = {"offer_id": "off_room", "appears_at_seconds": 600, "flash_minutes": 10}
        refused = self.save(_event(room_offer=clock))
        body = json.loads(refused["body"])
        self.assertEqual((refused["statusCode"], body["error"]), (400, "room_offer_no_flash_price"))
        self.assertEqual(body["product_id"], _product()["product_id"])
        self.assertIn("turn the limited-time price off", body["message"])
        self.assertIsNone(self.events.get(TENANT, "ev_1"))
        # Either way out saves: a flash sale price on the product, or no limited time.
        with_price = _product()
        with_price["prices"] = [*with_price["prices"], {**with_price["prices"][0], "price_id": "price_flash",
                                                        "context": "flash_sale", "unit_amount": 100}]
        self.products.put(with_price)
        self.assertEqual(self.save(_event(room_offer=clock))["statusCode"], 201)
        self.products.put(_product())
        self.events.documents.clear()
        self.assertEqual(self.save(_event(room_offer={**clock, "flash_minutes": 0}))["statusCode"], 201)

    def test_an_offer_that_does_not_exist_or_does_not_fit_the_recording_is_refused(self):
        self.events.documents.clear()
        missing = self.save(_event(room_offer={"offer_id": "off_nope", "appears_at_seconds": 600}))
        self.assertEqual(missing["statusCode"], 400)
        late = self.save(_event(room_offer={"offer_id": "off_room", "appears_at_seconds": 3600}))
        self.assertEqual(late["statusCode"], 400)
        self.assertIn("before the recording ends", json.loads(late["body"])["message"])

    def test_an_unrelated_edit_is_not_refused_because_the_product_changed_since(self):
        self.products.put(_product(status="archived"))
        response = self.save({**_event(), "title": "Renamed"})
        self.assertEqual(response["statusCode"], 201, response["body"])

    def test_an_edit_inside_the_last_thirty_minutes_freezes_the_session_as_it_was_first(self):
        edited = _event(video_url="https://media.example.com/another.mp4",
                        room_offer={"offer_id": "off_room", "appears_at_seconds": 5})
        # Somebody is registered: that is what gives the session a record to freeze.
        self.store.transact([ws.materialize_write(TENANT, "test", "ev_1",
                                                  {"occurrence_id": "o1", "starts_at": START}, seats=1)])
        response = self.save(edited, now=START - 600)
        self.assertEqual(response["statusCode"], 201, response["body"])
        terms = self.store.get(TENANT, self.key)["terms"]
        self.assertEqual(terms["recording"]["url"], RECORDING)
        self.assertEqual(terms["offer"]["appears_at_seconds"], 600)

    def test_an_edit_a_day_ahead_freezes_nothing(self):
        self.save({**_event(), "title": "Renamed"})
        self.assertIsNone(self.store.get(TENANT, self.key))


class RegisteringReturnsTheRegistrantsOwnCredentialTests(unittest.TestCase):
    def test_the_response_carries_the_token_the_claim_will_prove(self):
        source = open(leads_handler.__file__, encoding="utf-8").read()
        self.assertIn('reply["attend_token"] = attendance_token(lead)', source)
        # Only on a registration: an ordinary lead has returned before this line is reached.
        self.assertLess(source.index("if scheduled_event is None:\n        try:\n            leads_repo.put(lead)"),
                        source.index('reply["attend_token"] = attendance_token(lead)'))


if __name__ == "__main__":
    unittest.main()
