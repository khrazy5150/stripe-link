"""Registration is one transaction: the marker, the registration and the seat, or none of them
(plans/WEBINAR_SALES.md §5.5), for hand-added and recurring sessions alike."""
import json
import unittest
from datetime import datetime
from unittest import mock
from zoneinfo import ZoneInfo

from handlers import leads as leads_handler
from stripe_link.domain import webinar_sales as ws
from stripe_link.domain.event_schedule import session_id
from stripe_link.domain.leads import registrants_for_occurrence
from stripe_link.repositories.documents import RepositoryError
from stripe_link.repositories.sittings import DynamoSittingStore
from tests.fakes import FakeDocumentRepository
from tests.registration_fixtures import from_page, registering_product, store_over
from tests.test_lead_capture import _offer

NY = ZoneInfo("America/New_York")


def at(text):
    return int(datetime.fromisoformat(text).replace(tzinfo=NY).timestamp())


NOW = at("2027-01-04T07:00")
TEN = at("2027-01-04T10:00")
RULE = {"kind": "every_n_hours", "timezone": "America/New_York", "hours": 2, "first": "08:00", "last": "12:00"}


def recurring(tenant="t1", event_id="ev_1", **extra):
    return {"schema_version": "1.0.0", "document_type": "event", "tenant_id": tenant, "event_id": event_id,
            "title": "Weekly training", "duration_minutes": 60, "delivery": "auto",
            "video_url": "https://cdn.example/r.mp4", "schedule": dict(RULE), **extra}


class Endpoint(unittest.TestCase):
    def setUp(self):
        self.leads = FakeDocumentRepository("lead_id")
        self.offers = FakeDocumentRepository("offer_id")
        self.products = FakeDocumentRepository("product_id")
        self.events = FakeDocumentRepository("event_id")
        self.notifications = FakeDocumentRepository("notification_id")
        # One offer presenting two products, each registering people for its own event.
        for tenant in ("t1", "t2"):
            self.offers.put({**_offer(), "tenant_id": tenant, "items": [
                {"product_id": "prod_ev_1", "price_id": "pr", "quantity": 1},
                {"product_id": "prod_ev_2", "price_id": "pr", "quantity": 1}]})
            for event_id in ("ev_1", "ev_2"):
                self.products.put({**registering_product(event_id), "tenant_id": tenant, "product_id": f"prod_{event_id}"})
        self.events.put(recurring())
        self.store = store_over(self.leads, self.events)
        self.now = NOW
        self.mail = []

    def register(self, email="jane@example.com", *, mode="test", tenant="t1", event_id="ev_1",
                 occurrence_id=None, store=None, **body):
        said, headers = from_page(mode)
        payload = {"tenant_id": tenant, "offer_id": "off_1", "page_id": "pg_1", "fields": {"email": email},
                   "event_id": event_id, "occurrence_id": occurrence_id or session_id(TEN), **said, **body}
        with mock.patch.object(leads_handler, "_send_registration_confirmation",
                               side_effect=lambda *a, **k: self.mail.append(k["lead_id"])):
            return leads_handler.handler(
                {"httpMethod": "POST", "headers": headers, "body": json.dumps(payload),
                 "requestContext": {"identity": {"sourceIp": "1.2.3.4"}}},
                None, leads_repo=self.leads, offers_repo=self.offers, products_repo=self.products,
                notifications_repo=self.notifications, events_repo=self.events, now_fn=lambda: self.now,
                sittings=store or self.store,
                served_mode=lambda event, t, url, page: {"test.shop.example": "test", "shop.example": "live"}.get(
                    url.split("/")[2], ""),
                page_in=lambda m, t, p: {"page_id": p, "offer_id": "off_1"})

    def sitting(self, mode="test", tenant="t1", event_id="ev_1", start=TEN):
        return self.store.get(tenant, ws.sitting_key(mode, event_id, session_id(start)))

    def error(self, response):
        return response["statusCode"], json.loads(response["body"]).get("error")


class ARecurringSession(Endpoint):
    def test_the_first_registration_gives_the_session_its_record_in_that_mode_only(self):
        self.assertEqual(self.register()["statusCode"], 201)
        record = self.sitting()
        self.assertEqual((record[ws.SEATS], record["starts_at"], record["timezone"], record["status"], record["schedule_revision"]),
                         (1, TEN, "America/New_York", "scheduled", 0))
        self.assertIsNone(self.sitting("live"))
        self.assertNotIn("terms", record, "three hours ahead: not frozen yet")
        self.assertEqual(self.events.get("t1", "ev_1"), recurring(), "the event document is not written")

    def test_inside_the_freeze_window_the_record_is_created_frozen_with_its_seat(self):
        self.now = TEN - 600
        self.assertEqual(self.register()["statusCode"], 201)
        record = self.sitting()
        self.assertTrue(ws.is_frozen(record))
        self.assertEqual((record[ws.SEATS], self.store.transactions), (1, 1), "one commit")

    def test_an_invented_id_a_past_one_and_another_rules_are_refused_and_write_nothing(self):
        for wrong, reason in ((session_id(at("2027-01-04T11:00")), "unknown"), ("occ_s1", "unknown"),
                              ("occ_made_up", "unknown"), (session_id(at("2027-01-03T10:00")), "passed")):
            with self.subTest(wrong=wrong):
                self.assertEqual(self.error(self.register(occurrence_id=wrong)), (409, f"registration_{reason}"))
        self.assertEqual((self.leads.documents, self.store.items, self.store.markers), ({}, {}, {}))

    def test_a_cancelled_session_is_refused_and_the_next_one_is_not(self):
        self.events.put(recurring(cancelled_sessions=[session_id(TEN)]))
        self.assertEqual(self.error(self.register()), (409, "registration_cancelled"))
        self.assertEqual(self.register(occurrence_id=session_id(at("2027-01-04T12:00")))["statusCode"], 201)


class SeatsAndPeople(Endpoint):
    def setUp(self):
        super().setUp()
        self.events.put(recurring(seat_limit=1))

    def test_two_requests_for_the_last_seat_yield_one_seat_and_one_registration(self):
        """Both read the session with a seat free. The commit, not the read, decides."""
        event, session = self.events.get("t1", "ev_1"), None
        ok, _reason, session = ws.registration_decision(event, session_id(TEN), None, now=NOW)
        self.assertTrue(ok)
        outcomes = []
        for n in (1, 2):
            lead = {"tenant_id": "t1", "lead_id": f"lead_{n}", "email_normalized": f"p{n}@x.co", "event_id": "ev_1",
                    "occurrence_id": session_id(TEN)}
            outcomes.append(ws.register(self.store, tenant_id="t1", mode="test", event=event, occurrence=session,
                                        lead=lead, now=NOW)[0])
        self.assertEqual(outcomes, [ws.REGISTERED, ws.SESSION_FULL])
        self.assertEqual(self.sitting()[ws.SEATS], 1)
        self.assertEqual((list(self.leads.documents), len(self.store.markers)), ([("t1", "lead_1")], 1))

    def test_through_the_endpoint_the_second_person_is_told_it_is_full(self):
        self.assertEqual(self.register("a@x.co")["statusCode"], 201)
        self.assertEqual(self.error(self.register("b@x.co")), (409, "registration_full"))
        self.assertEqual(self.register("b@x.co", mode="live")["statusCode"], 201, "the other mode has its own seat")

    def test_a_transaction_that_fails_part_way_leaves_no_seat_no_marker_and_no_registration(self):
        self.store.fail_next = RepositoryError("TransactionCanceledException: simulated")
        with self.assertLogs("handlers.leads", level="ERROR"):
            self.assertEqual(self.error(self.register()), (503, "registration_unavailable"))
        self.assertEqual((self.leads.documents, self.store.items, self.store.markers, self.mail,
                          self.notifications.documents), ({}, {}, {}, [], {}))

    def test_the_same_email_twice_holds_one_seat_and_is_sent_to_the_inbox(self):
        # The author's decision of 2026-12-17 (plans/WEBINAR_SALES.md §24.8), replacing a reply shaped
        # like a new registration whose id and token opened nothing.
        self.events.put(recurring())
        first = self.register("Jane@Example.com")
        again = self.register(" jane@example.com ")
        self.assertEqual((first["statusCode"], again["statusCode"]), (201, 200))
        one, two = json.loads(first["body"]), json.loads(again["body"])
        # No second registration, no second seat.
        self.assertEqual((self.sitting()[ws.SEATS], len(self.leads.documents), len(self.store.markers)), (1, 1, 1))
        # The existing registration's confirmation goes out again, to the address that owns it...
        self.assertEqual(self.mail, [one["lead_id"], one["lead_id"]])
        # ...and the reply carries nothing but the instruction: no id, no credential, the existing
        # registration's least of all.
        self.assertEqual(two, {"status": "check_inbox"})
        self.assertNotIn(one["lead_id"], again["body"])
        self.assertNotIn(one["attend_token"], again["body"])
        self.assertEqual(len(self.notifications.documents), 1, "the tenant is told of one registration")

    def test_the_same_person_may_hold_a_seat_in_another_session_and_in_the_other_mode(self):
        self.register()
        self.assertEqual(self.register(occurrence_id=session_id(at("2027-01-04T12:00")))["statusCode"], 201)
        self.assertEqual(self.register(mode="live")["statusCode"], 201)
        self.assertEqual(len(self.leads.documents), 3)

    def test_giving_the_seat_back_lets_the_same_person_register_again(self):
        reply = json.loads(self.register()["body"])
        response = leads_handler.handler(
            {"httpMethod": "POST", "body": json.dumps({"tenant_id": "t1", "lead_id": reply["lead_id"],
                                                       "attend_token": reply["attend_token"], "action": "unregister"})},
            None, leads_repo=self.leads, events_repo=self.events, now_fn=lambda: self.now, sittings=self.store)
        self.assertEqual(response["statusCode"], 202)
        self.assertEqual((self.sitting()[ws.SEATS], self.store.markers), (0, {}))
        self.assertEqual(self.register()["statusCode"], 201)
        self.assertEqual(self.sitting()[ws.SEATS], 1)


class TwoEventsAndTwoTenantsAtTheSameInstant(Endpoint):
    """A recurring session's id is its start time, so these four sessions share one id."""

    def setUp(self):
        super().setUp()
        self.events.put(recurring(event_id="ev_2"))
        self.events.put(recurring(tenant="t2"))
        self.register("one@x.co")
        self.register("two@x.co", event_id="ev_2")
        self.register("three@x.co", tenant="t2")
        self.register("four@x.co", mode="live")

    def test_each_has_its_own_seat_count(self):
        self.assertEqual([self.sitting()[ws.SEATS], self.sitting(event_id="ev_2")[ws.SEATS],
                          self.sitting(tenant="t2")[ws.SEATS], self.sitting("live")[ws.SEATS]], [1, 1, 1, 1])

    def test_no_session_sees_anothers_registrants(self):
        who = lambda tenant, event_id: sorted(
            lead["fields"]["email"] for lead in registrants_for_occurrence(self.leads, tenant, session_id(TEN), event_id))
        self.assertEqual(who("t1", "ev_1"), ["four@x.co", "one@x.co"])     # both modes of ONE session; the caller splits by mode
        self.assertEqual(who("t1", "ev_2"), ["two@x.co"])
        self.assertEqual(who("t2", "ev_1"), ["three@x.co"])

    def test_the_index_key_names_tenant_mode_and_event(self):
        keys = sorted(lead["GSI2PK"] for lead in self.leads.documents.values())
        occ = session_id(TEN)
        self.assertEqual(keys, sorted([f"OCCURRENCE#t1#test#ev_1#{occ}", f"OCCURRENCE#t1#test#ev_2#{occ}",
                                       f"OCCURRENCE#t2#test#ev_1#{occ}", f"OCCURRENCE#t1#live#ev_1#{occ}"]))


class LateJoin(Endpoint):
    """Enforced by the server: the page's own idea of the time is not asked."""

    def test_a_running_session_takes_a_registration_inside_the_cutoff_and_not_after(self):
        self.events.put(recurring(late_join_minutes=15))
        self.now = TEN + 14 * 60
        self.assertEqual(self.register("early@x.co")["statusCode"], 201)
        self.assertTrue(ws.is_frozen(self.sitting()), "joining a running session freezes it in the same commit")
        self.now = TEN + 15 * 60
        self.assertEqual(self.error(self.register("late@x.co")), (409, "registration_passed"))

    def test_no_cutoff_means_the_whole_session_and_never_after_it(self):
        self.now = TEN + 59 * 60
        self.assertEqual(self.register("a@x.co")["statusCode"], 201)
        self.now = TEN + 60 * 60
        self.assertEqual(self.error(self.register("b@x.co")), (409, "registration_passed"))

    def test_a_running_session_that_is_full_is_full(self):
        self.events.put(recurring(seat_limit=1))
        self.register("a@x.co")
        self.now = TEN + 60
        self.assertEqual(self.error(self.register("b@x.co")), (409, "registration_full"))

    def test_a_live_delivery_session_that_has_started_takes_no_registration(self):
        self.events.put(recurring(delivery="live"))
        self.now = TEN + 60
        self.assertEqual(self.error(self.register()), (409, "registration_passed"))


class _SavedMeanwhile:
    """A store whose first commit finds the event saved since it was read: the tenant's save lands
    between this request's read and its write."""

    def __init__(self, store, events, saved):
        self.store, self.events, self.saved, self.done = store, events, saved, False

    def __getattr__(self, name):
        return getattr(self.store, name)

    def transact(self, writes):
        if not self.done:
            self.done = True
            self.events.put(self.saved)
        return self.store.transact(writes)


class TheEventChangesWhileSomebodyRegisters(Endpoint):
    def test_a_cancellation_that_lands_first_refuses_the_registration(self):
        saved = recurring(revision=1, cancelled_sessions=[session_id(TEN)])
        response = self.register(store=_SavedMeanwhile(self.store, self.events, saved))
        self.assertEqual(self.error(response), (409, "registration_cancelled"))
        self.assertEqual((self.leads.documents, self.store.items, self.store.markers), ({}, {}, {}))

    def test_a_rule_that_no_longer_produces_the_session_refuses_it(self):
        saved = recurring(revision=1, schedule={**RULE, "first": "09:00", "last": "13:00"})
        response = self.register(store=_SavedMeanwhile(self.store, self.events, saved))
        self.assertEqual(self.error(response), (409, "registration_unknown"))

    def test_an_unrelated_save_costs_one_retry_and_the_registration_stands(self):
        saved = recurring(revision=1, title="Renamed")
        self.assertEqual(self.register(store=_SavedMeanwhile(self.store, self.events, saved))["statusCode"], 201)
        self.assertEqual((self.sitting()[ws.SEATS], self.store.transactions), (1, 2))


class TheStoreSaysWhatItMeans(unittest.TestCase):
    """The DynamoDB shapes, without AWS."""

    def setUp(self):
        self.store = DynamoSittingStore(events_table="jb-events-test", leads_table="jb-lead-capture-test", client=object())
        lead = {"tenant_id": "t1", "lead_id": "lead_1", "email_normalized": "a@x.co"}
        occurrence = {"occurrence_id": session_id(TEN), "starts_at": TEN, "timezone": "America/New_York", "capacity": 5}
        self.writes = ws.registration_writes(tenant_id="t1", mode="test", event=recurring(revision=4),
                                             occurrence=occurrence, lead=lead, terms=None, now=NOW)
        self.rendered = [self.store.render(write) for write in self.writes]

    def test_the_marker_and_the_registration_are_new_or_nothing(self):
        marker, registration = self.rendered[0]["Put"], self.rendered[1]["Put"]
        self.assertEqual(marker["TableName"], "jb-lead-capture-test")
        self.assertTrue(marker["Item"]["SK"]["S"].startswith(f"REGISTRATION#test#ev_1#{session_id(TEN)}#"))
        self.assertNotIn("a@x.co", json.dumps(marker), "the key holds a hash, never the address")
        self.assertIn("attribute_not_exists", marker["ConditionExpression"])
        self.assertEqual((registration["Item"]["SK"]["S"], registration["Item"]["GSI1PK"]["S"]),
                         ("LEAD_SUBMISSION#lead_1", "LEAD_SUBMISSION#lead_1"))
        self.assertIn("attribute_not_exists", registration["ConditionExpression"])

    def test_the_seat_is_counted_only_below_the_limit_and_never_on_a_cancelled_session(self):
        seat = self.rendered[2]["Update"]
        values = {k: list(v.values())[0] for k, v in seat["ExpressionAttributeValues"].items()}
        self.assertIn("ADD", seat["UpdateExpression"])
        # Three "absent, or ...": not cancelled, not being reconciled, below the limit.
        self.assertEqual(seat["ConditionExpression"].count("attribute_not_exists"), 3)
        self.assertIn(ws.RECONCILING, seat["ExpressionAttributeNames"].values())
        self.assertIn(" < ", seat["ConditionExpression"])
        self.assertIn(" <> ", seat["ConditionExpression"])
        self.assertIn("5", values.values())
        self.assertIn("cancelled", values.values())

    def test_the_event_is_checked_and_never_written(self):
        check = self.rendered[3]["ConditionCheck"]
        self.assertEqual((check["TableName"], check["Key"]["SK"]["S"]), ("jb-events-test", "EVENT#ev_1"))
        self.assertNotIn("UpdateExpression", check)
        never_saved = self.store.render(ws._event_unchanged("t1", recurring()))["ConditionCheck"]
        self.assertIn("attribute_not_exists", never_saved["ConditionExpression"])

    def test_giving_the_seat_back_deletes_the_marker_and_never_goes_below_zero(self):
        lead = {"tenant_id": "t1", "lead_id": "lead_1", "email_normalized": "a@x.co", "event_id": "ev_1",
                "occurrence_id": session_id(TEN)}
        marked, marker, seat = [self.store.render(w) for w in ws.unregister_writes(tenant_id="t1", mode="test", lead=lead, now=NOW)]
        self.assertIn("Update", marked)
        self.assertEqual(marker["Delete"]["Key"], self.rendered[0]["Put"]["Item"] and
                         {k: self.rendered[0]["Put"]["Item"][k] for k in ("PK", "SK")})
        self.assertIn(" > ", seat["Update"]["ConditionExpression"])

    def test_a_key_without_its_mode_is_refused(self):
        for write in (ws.Write(ws.MARKERS, "t1", "REGISTRATION#ev_1#x", delete=True),
                      ws.Write(ws.SITTINGS, "t1", "SITTING#ev_1#x", add={"registered": 1})):
            with self.assertRaises(RepositoryError):
                self.store.render(write)
        with self.assertRaises(RepositoryError):
            self.store.get("t1", "lead_1", table=ws.LEADS)


if __name__ == "__main__":
    unittest.main()
