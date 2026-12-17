"""P3A, the mode isolation foundation (plans/WEBINAR_SALES.md §21.6, §21.7, §22).

(`test_mode_isolation.py` is an older suite about money; this one is published routes and sessions.)

Two invariants, each of which failed on the code before it:

1. ONE SHORT CODE BELONGS TO ONE TENANT, ONE PAGE AND ONE MODE. A page copied to the other mode kept its
   source's code, the routes table is keyed by code alone, and whichever copy was saved first owned the
   link for good -- so a test link served a live page, a published test page could be unreachable, and
   archiving one copy took the other's link down.
2. A SESSION'S OPERATIONAL STATE BELONGS TO ONE MODE. Events stay shared; records, seats, frozen terms,
   reminders and their marks do not. Nothing is written for a mode nobody registered in, and a
   registration with no recorded mode is never treated as live.
"""
import json
import unittest

from handlers import event_reminders, events as events_handler, leads as leads_handler
from handlers.pages import assign_short_code
from handlers.routes import handler as routes_handler
from handlers.routes_resolve import destination_url
from handlers.test_page_serve import handler as serve_handler
from stripe_link.domain import webinar_sales as ws
from stripe_link.domain.leads import registration_mode
from stripe_link.runtime.publishing import deregister_page_route, register_page_route
from tests.fakes import FakeDocumentRepository
from tests.sitting_fakes import InMemorySittingStore
from tests.test_lead_capture import _offer as _reg_offer
from tests.registration_fixtures import VERIFIED, from_page, registering_product, store_over
from tests.test_pages_shareable_links import _FakeS3
from tests.test_webinar_room_state import RECORDING, START, TENANT, _event, _offer, _product

DAY = 86_400


# ---------------------------------------------------------------------------------------------------------
# 1. Published-page ownership
# ---------------------------------------------------------------------------------------------------------

class Pages:
    """A page's copies, by mode -- what `pages_repository(mode=...)` is in production."""

    def __init__(self, *pages):
        self.by = {(p["tenant_id"], p["page_id"], p["stripe_mode"]): p for p in pages}

    def lookup(self, tenant_id, page_id, mode):
        return self.by.get((tenant_id, page_id, mode))


def _page(mode, code, *, page_id="page_1", tenant="t1", status="published"):
    return {"tenant_id": tenant, "page_id": page_id, "stripe_mode": mode, "short_code": code, "status": status}


class AShortCodeBelongsToOnePageInOneMode(unittest.TestCase):
    def setUp(self):
        self.routes = FakeDocumentRepository("short_code")
        self.codes = iter(["NEWCODE0001", "NEWCODE0002", "NEWCODE0003"])

    def code(self):
        return next(self.codes)

    def test_a_copy_to_the_other_mode_gets_a_code_of_its_own(self):
        """The copy arrives carrying the source's code; nothing exists yet in the destination mode."""
        copy = {"page_id": "page_1", "short_code": "SOURCECODE1", "status": "draft"}
        assign_short_code(None, copy, code_fn=self.code)
        self.assertEqual(copy["short_code"], "NEWCODE0001")

    def test_copying_again_keeps_the_destinations_own_code(self):
        """Repeated copy-to-mode: the destination already has a link and it is not the source's."""
        destination = {"page_id": "page_1", "short_code": "DESTCODE001", "status": "draft"}
        for _ in range(3):
            incoming = {"page_id": "page_1", "short_code": "SOURCECODE1", "status": "draft"}
            assign_short_code(destination, incoming, code_fn=self.code)
            self.assertEqual(incoming["short_code"], "DESTCODE001")

    def test_the_same_page_in_two_modes_has_two_routes(self):
        test, live = _page("test", "TESTCODE001"), _page("live", "LIVECODE001")
        pages = Pages(test, live)
        self.assertTrue(register_page_route(self.routes, test, page_in_mode=pages.lookup))
        self.assertTrue(register_page_route(self.routes, live, page_in_mode=pages.lookup))
        self.assertEqual(self.routes.find_by_id("TESTCODE001")["stripe_mode"], "test")
        self.assertEqual(self.routes.find_by_id("LIVECODE001")["stripe_mode"], "live")

    def test_a_route_is_never_registered_without_a_mode(self):
        register_page_route(self.routes, {"tenant_id": "t1", "page_id": "page_1", "short_code": "C1"})
        self.assertEqual(self.routes.find_by_id("C1")["stripe_mode"], "test")

    def test_publishing_the_second_copy_never_changes_what_the_first_link_serves(self):
        """The collision as it exists in stored data: both copies carry one code."""
        live, test = _page("live", "SHARED00001"), _page("test", "SHARED00001")
        pages = Pages(live, test)
        register_page_route(self.routes, live, page_in_mode=pages.lookup)
        with self.assertLogs("stripe_link.runtime.publishing", "ERROR"):
            self.assertFalse(register_page_route(self.routes, test, page_in_mode=pages.lookup))
        self.assertEqual(self.routes.find_by_id("SHARED00001")["stripe_mode"], "live")

    def test_another_pages_route_is_never_overwritten(self):
        register_page_route(self.routes, _page("test", "C1", page_id="page_theirs"))
        for intruder in (_page("test", "C1", page_id="page_mine"), _page("test", "C1", tenant="t2", page_id="page_theirs")):
            with self.subTest(intruder=intruder), self.assertLogs("stripe_link.runtime.publishing", "ERROR"):
                self.assertFalse(register_page_route(self.routes, intruder, page_in_mode=lambda *a: None))
        route = self.routes.find_by_id("C1")
        self.assertEqual((route["tenant_id"], route["target_page_id"]), ("t1", "page_theirs"))

    def test_a_mode_mismatch_is_corrected_only_when_the_other_copy_verifiably_does_not_hold_the_code(self):
        test = _page("test", "C1")
        self.routes.put({"tenant_id": "t1", "short_code": "C1", "document_type": "route", "target_type": "page",
                         "target_page_id": "page_1", "stripe_mode": "live", "created_at": 5})
        # The live copy has been given a code of its own (the migration), so C1 is the test copy's alone.
        pages = Pages(test, _page("live", "LIVECODE001"))
        self.assertTrue(register_page_route(self.routes, test, page_in_mode=pages.lookup))
        route = self.routes.find_by_id("C1")
        self.assertEqual((route["stripe_mode"], route["created_at"]), ("test", 5))

    def test_a_mismatch_that_cannot_be_verified_is_left_alone(self):
        self.routes.put({"tenant_id": "t1", "short_code": "C1", "document_type": "route", "target_type": "page",
                         "target_page_id": "page_1", "stripe_mode": "live"})
        def broken(*_a):
            raise RuntimeError("pages table unreachable")
        for lookup in (None, broken):
            with self.subTest(lookup=lookup), self.assertLogs("stripe_link.runtime.publishing", "ERROR"):
                self.assertFalse(register_page_route(self.routes, _page("test", "C1"), page_in_mode=lookup))
            self.assertEqual(self.routes.find_by_id("C1")["stripe_mode"], "live")

    def test_a_route_with_no_mode_is_claimed_only_by_a_page_no_other_copy_contests(self):
        modeless = {"tenant_id": "t1", "short_code": "C1", "document_type": "route", "target_type": "page",
                    "target_page_id": "page_1"}
        self.routes.put(dict(modeless))
        contested = Pages(_page("test", "C1"), _page("live", "C1"))
        with self.assertLogs("stripe_link.runtime.publishing", "ERROR"):
            self.assertFalse(register_page_route(self.routes, _page("test", "C1"), page_in_mode=contested.lookup))
        self.assertNotIn("stripe_mode", self.routes.find_by_id("C1"))
        alone = Pages(_page("test", "C1"))
        self.assertTrue(register_page_route(self.routes, _page("test", "C1"), page_in_mode=alone.lookup))
        self.assertEqual(self.routes.find_by_id("C1")["stripe_mode"], "test")

    def test_an_archived_copy_no_longer_holds_its_code(self):
        self.routes.put({"tenant_id": "t1", "short_code": "C1", "document_type": "route", "target_type": "page",
                         "target_page_id": "page_1", "stripe_mode": "live"})
        pages = Pages(_page("test", "C1"), _page("live", "C1", status="archived"))
        self.assertTrue(register_page_route(self.routes, _page("test", "C1"), page_in_mode=pages.lookup))


class ArchivingOneCopyLeavesTheOthersLink(unittest.TestCase):
    def setUp(self):
        self.routes = FakeDocumentRepository("short_code")

    def test_a_page_retires_its_own_link(self):
        page = _page("test", "C1")
        register_page_route(self.routes, page)
        self.assertTrue(deregister_page_route(self.routes, page))
        self.assertIsNone(self.routes.find_by_id("C1"))

    def test_the_other_modes_copy_cannot_retire_it(self):
        live, test = _page("live", "SHARED00001"), _page("test", "SHARED00001")
        register_page_route(self.routes, live)
        self.assertFalse(deregister_page_route(self.routes, test, page_in_mode=Pages(live, test).lookup))
        self.assertEqual(self.routes.find_by_id("SHARED00001")["stripe_mode"], "live")

    def test_another_page_or_tenant_cannot_retire_it(self):
        register_page_route(self.routes, _page("test", "C1"))
        self.assertFalse(deregister_page_route(self.routes, _page("test", "C1", page_id="page_other")))
        self.assertFalse(deregister_page_route(self.routes, _page("test", "C1", tenant="t2")))
        self.assertIsNotNone(self.routes.find_by_id("C1"))

    def test_a_route_with_no_mode_is_retired_only_when_no_other_copy_holds_it(self):
        self.routes.put({"tenant_id": "t1", "short_code": "C1", "document_type": "route", "target_type": "page",
                         "target_page_id": "page_1"})
        test, live = _page("test", "C1"), _page("live", "C1")
        self.assertFalse(deregister_page_route(self.routes, test, page_in_mode=Pages(test, live).lookup))
        self.assertFalse(deregister_page_route(self.routes, test))               # cannot be verified
        self.assertTrue(deregister_page_route(self.routes, test, page_in_mode=Pages(test).lookup))


class EachLinkServesItsOwnMode(unittest.TestCase):
    """Ordinary commerce pages and webinar pages are served by the same primitive: this is both."""

    def setUp(self):
        self.routes = FakeDocumentRepository("short_code")
        objects = {}
        for prefix, label in (("test/", "TEST"), ("", "LIVE")):
            for sub, view in (("", "standard"), ("sale/", "sale"), ("flash-sale/", "flash")):
                objects[f"{prefix}page_1/{sub}index.html"] = f"<html>{label} {view}</html>"
        self.s3 = _FakeS3(objects)
        test, live = _page("test", "TESTCODE001"), _page("live", "LIVECODE001")
        register_page_route(self.routes, test)
        register_page_route(self.routes, live)

    def serve(self, code, view=""):
        params = {"code": code, **({"view": view} if view else {})}
        return serve_handler({"httpMethod": "GET", "resource": "/published/{code}", "pathParameters": params}, None,
                             repository=self.routes, s3_client=self.s3, pages_bucket="pages", preview_bucket="preview")

    def test_every_view_of_each_link_is_its_own_modes_artifact(self):
        for code, label in (("TESTCODE001", "TEST"), ("LIVECODE001", "LIVE")):
            for view, name in (("", "standard"), ("sale", "sale"), ("flash-sale", "flash")):
                with self.subTest(code=code, view=view):
                    response = self.serve(code, view)
                    self.assertEqual(response["statusCode"], 200)
                    self.assertEqual(response["body"], f"<html>{label} {name}</html>")

    def test_an_existing_published_link_keeps_working(self):
        """A route written before this change, mode and all, serves exactly what it served."""
        self.routes.put({"tenant_id": "t1", "short_code": "OLDLINK0001", "document_type": "route",
                         "target_type": "page", "target_page_id": "page_1", "stripe_mode": "test"})
        self.assertEqual(self.serve("OLDLINK0001")["body"], "<html>TEST standard</html>")

    def test_a_route_with_no_mode_is_not_served(self):
        """It was read as LIVE, on the host whose purpose is test pages."""
        self.routes.put({"tenant_id": "t1", "short_code": "NOMODE00001", "document_type": "route",
                         "target_type": "page", "target_page_id": "page_1"})
        with self.assertLogs("handlers.test_page_serve", "ERROR"):
            response = self.serve("NOMODE00001")
        self.assertEqual(response["statusCode"], 404)
        self.assertNotIn("LIVE", response["body"])

    def test_the_redirect_resolver_gives_a_modeless_route_no_destination(self):
        route = {"tenant_id": "t1", "target_type": "page", "target_page_id": "page_1"}
        self.assertEqual(destination_url(route, pages_domain="pages.example.com", api_base_url=""), "")
        self.assertIn("/test/page_1/", destination_url({**route, "stripe_mode": "test"},
                                                       pages_domain="pages.example.com", api_base_url=""))

    def test_a_route_made_by_hand_records_the_requests_mode(self):
        made = FakeDocumentRepository("short_code")
        for sent, stored in (("live", "live"), ("test", "test"), ("", "test")):
            with self.subTest(sent=sent):
                response = routes_handler(
                    {"httpMethod": "POST", "pathParameters": {},
                     "requestContext": {"authorizer": {"claims": {"sub": "t1", "custom:tenant_id": "t1"}}},
                     "headers": {"X-Stripe-Mode": sent} if sent else {},
                     "body": json.dumps({"tenant_id": "t1", "target_type": "page", "target_page_id": "page_1"})},
                    None, repository=made)
                self.assertEqual(response["statusCode"], 201, response["body"])
                self.assertEqual(json.loads(response["body"])["route"]["stripe_mode"], stored)


# ---------------------------------------------------------------------------------------------------------
# 2. The session lifecycle
# ---------------------------------------------------------------------------------------------------------

def _registration(email, mode, *, lead_id=None, registered=START - 3 * DAY, occurrence_id="o1"):
    lead = {"schema_version": "1.0.0", "document_type": "lead_submission", "tenant_id": TENANT,
            "lead_id": lead_id or f"lead_{email}", "offer_id": "off_reg", "created_at": registered,
            "event_id": "ev_1", "occurrence_id": occurrence_id, "page_id": "pg_1",
            "fields": {"email": email, "name": email.split("@")[0]}}
    if mode:
        lead["stripe_mode"] = mode
    return lead


class Sessions(unittest.TestCase):
    def setUp(self):
        self.events = FakeDocumentRepository("event_id")
        self.events.put(_event())
        self.leads = FakeDocumentRepository("lead_id")
        self.store = InMemorySittingStore()
        self.offers = FakeDocumentRepository("offer_id")
        self.offers.put(_offer())
        self.products = FakeDocumentRepository("product_id")
        self.products.put(_product())
        self.sent = []

    def catalog(self, mode):
        return (self.offers, self.products) if mode == "test" else (FakeDocumentRepository("offer_id"),
                                                                   FakeDocumentRepository("product_id"))

    def key(self, mode):
        return ws.sitting_key(mode, "ev_1", "o1")

    def book(self, mode, now=START - 5 * DAY):
        event = self.events.get(TENANT, "ev_1")
        offers, products = self.catalog(mode)
        return ws.book_session(self.store, tenant_id=TENANT, mode=mode, event=event,
                               occurrence=event["occurrences"][0], offers_repo=offers, products_repo=products, now=now)

    def register(self, email, mode, **kw):
        self.leads.put(_registration(email, mode, **kw))
        if mode:
            self.book(mode)

    def sweep(self, now):
        return event_reminders.handler(
            {}, None, events_repo=self.events, leads_repo=self.leads, now_fn=lambda: now, sittings=self.store,
            catalog_for=self.catalog, recording_check=lambda url: True,
            send_fn=lambda ev, occ, who, lead, tenant: self.sent.append((who["email"], who["stripe_mode"], lead)))


class NothingIsWrittenForAModeNobodyUses(Sessions):
    def test_the_sweep_freezes_nothing_in_a_mode_that_has_no_session(self):
        self.register("a@x.co", "test")
        self.assertEqual(self.sweep(START - 1700)["frozen"], 1)
        self.assertTrue(ws.is_frozen(self.store.get(TENANT, self.key("test"))))
        self.assertIsNone(self.store.get(TENANT, self.key("live")))

    def test_a_session_used_only_in_test_never_gets_a_live_record(self):
        """Through its whole life: booked, reminded a day ahead, frozen, reminded an hour ahead."""
        self.register("a@x.co", "test")
        for now in (START - DAY + 60, START - 1700, START - 600):
            self.sweep(now)
        self.assertEqual([key for (_tenant, key) in self.store.items if "#live#" in key], [])
        self.assertEqual([mode for _who, mode, _lead in self.sent], ["test", "test"])

    def test_a_registration_outside_the_freeze_window_books_an_unfrozen_session_in_its_mode(self):
        sitting = self.book("test", now=START - 5 * DAY)
        self.assertFalse(ws.is_frozen(sitting))
        self.assertEqual((sitting["stripe_mode"], sitting[ws.SEATS], sitting["starts_at"]), ("test", 1, START))
        self.assertIsNone(self.store.get(TENANT, self.key("live")))

    def test_a_first_registration_inside_the_freeze_window_creates_the_session_frozen_in_one_write(self):
        before = self.store.transactions
        sitting = self.book("test", now=START - 600)
        self.assertEqual(self.store.transactions - before, 1)
        self.assertEqual(sitting["terms"]["offer"]["regular"]["unit_amount"], 49700)
        self.assertEqual(sitting["terms"]["recording"]["url"], RECORDING)
        self.assertEqual(sitting[ws.SEATS], 1)
        self.assertIsNone(self.store.get(TENANT, self.key("live")))

    def test_a_later_registration_inside_the_window_takes_a_seat_and_leaves_the_terms(self):
        first = self.book("test", now=START - 600)
        self.products.put(_product(status="archived"))        # the catalog moved after the freeze
        second = self.book("test", now=START - 300)
        self.assertEqual(second["terms"], first["terms"])
        self.assertEqual(second[ws.SEATS], 2)

    def test_a_session_booked_before_sessions_had_records_is_frozen_from_its_registrants_modes(self):
        """No record in either mode, the event says one person registered, and they recorded test."""
        self.leads.put(_registration("old@x.co", "test"))
        event = _event()
        event["occurrences"][0]["registered_count"] = 1
        self.events.put(event)
        self.assertEqual(self.sweep(START - 1700)["frozen"], 1)
        self.assertIsNone(self.store.get(TENANT, self.key("live")))


class RegisteringThroughTheEndpoint(unittest.TestCase):
    """The real handler. Each registration is made on that mode's own page, which is where its mode comes
    from (the claim in the request is only compared with it: tests/test_registration_authorization.py)."""

    def setUp(self):
        self.leads = FakeDocumentRepository("lead_id")
        self.offers = FakeDocumentRepository("offer_id")
        self.offers.put(_reg_offer())
        self.products = FakeDocumentRepository("product_id")
        self.products.put(registering_product())
        self.events = FakeDocumentRepository("event_id")
        self.events.put({"schema_version": "1.0.0", "document_type": "event", "tenant_id": "t1", "event_id": "ev_1",
                         "title": "Live training",
                         "occurrences": [{"occurrence_id": "o1", "starts_at": START + DAY, "capacity": 1}]})
        self.store = store_over(self.leads, self.events)
        self.now = START

    def register(self, email, mode):
        said, headers = from_page(mode)
        return leads_handler.handler(
            {"httpMethod": "POST", "requestContext": {"identity": {"sourceIp": "1.2.3.4"}}, "headers": headers,
             "body": json.dumps({"tenant_id": "t1", "offer_id": "off_1", "page_id": "pg_1", **said,
                                 "fields": {"email": email}, "event_id": "ev_1", "occurrence_id": "o1"})},
            None, leads_repo=self.leads, offers_repo=self.offers, products_repo=self.products,
            notifications_repo=FakeDocumentRepository("notification_id"), events_repo=self.events,
            now_fn=lambda: self.now, sittings=self.store, **VERIFIED)

    def seats(self, mode):
        return (self.store.get("t1", ws.sitting_key(mode, "ev_1", "o1")) or {}).get(ws.SEATS)

    def test_a_test_registration_does_not_change_the_live_seat_count(self):
        self.assertEqual(self.register("tester@x.co", "test")["statusCode"], 201)
        self.assertEqual((self.seats("test"), self.seats("live")), (1, None))
        # One seat, taken in test. The real session is still open, and takes its own one.
        self.assertEqual(self.register("buyer@x.co", "live")["statusCode"], 201)
        self.assertEqual((self.seats("test"), self.seats("live")), (1, 1))

    def test_each_mode_is_full_on_its_own(self):
        self.register("tester@x.co", "test")
        refused = self.register("second@x.co", "test")
        self.assertEqual((refused["statusCode"], json.loads(refused["body"])["error"]), (409, "registration_full"))
        self.assertEqual(self.register("buyer@x.co", "live")["statusCode"], 201)

    def test_registrations_made_before_modes_were_counted_apart_close_the_door_in_both(self):
        """They cannot be placed, so they count against both modes: early, never open."""
        event = self.events.get("t1", "ev_1")
        event["occurrences"][0]["registered_count"] = 1          # one older registration, mode unknown
        self.events.put(event)
        for mode in ("test", "live"):
            with self.subTest(mode=mode):
                self.assertEqual(self.register(f"{mode}@x.co", mode)["statusCode"], 409)

    def test_the_registration_records_its_mode_and_books_only_that_mode(self):
        self.register("tester@x.co", "test")
        self.assertEqual(registration_mode(self.leads.list_for_tenant("t1")[0]), "test")
        self.assertEqual([key for (_tenant, key) in self.store.items], [ws.sitting_key("test", "ev_1", "o1")])

    def test_giving_the_seat_back_frees_it_in_the_mode_it_was_taken_in(self):
        reply = json.loads(self.register("tester@x.co", "test")["body"])
        self.register("buyer@x.co", "live")
        response = leads_handler.handler(
            {"httpMethod": "POST", "body": json.dumps({"tenant_id": "t1", "lead_id": reply["lead_id"],
                                                       "attend_token": reply["attend_token"], "action": "unregister"})},
            None, leads_repo=self.leads, offers_repo=self.offers, products_repo=self.products,
            events_repo=self.events, now_fn=lambda: self.now, sittings=self.store)
        self.assertEqual(response["statusCode"], 202)
        self.assertEqual((self.seats("test"), self.seats("live")), (0, 1))


class RemindersBelongToOneMode(Sessions):
    def test_each_modes_registrants_get_their_own_notice_marked_on_their_own_session(self):
        self.register("tester@x.co", "test")
        self.register("buyer@x.co", "live")
        self.sweep(START - 1700)
        self.assertEqual(sorted(self.sent), [("buyer@x.co", "live", 60), ("tester@x.co", "test", 60)])
        for mode in ("test", "live"):
            marks = ws.reminder_summary(self.store.get(TENANT, self.key(mode)))
            self.assertEqual([(m["lead_minutes"], m["state"], m["recipients"]) for m in marks],
                             [(1440, "superseded", 0), (60, "sent", 1)])
        # ...and not on the event both modes share.
        self.assertNotIn("reminders", self.events.get(TENANT, "ev_1")["occurrences"][0])

    def test_one_modes_sent_mark_does_not_silence_the_other(self):
        self.register("tester@x.co", "test")
        self.sweep(START - DAY + 60)
        self.assertEqual(self.sent, [("tester@x.co", "test", 1440)])
        self.register("buyer@x.co", "live", registered=START - 2 * DAY)
        self.sweep(START - DAY + 120)
        self.assertEqual(self.sent, [("tester@x.co", "test", 1440), ("buyer@x.co", "live", 1440)])

    def test_nothing_is_sent_twice_in_a_mode(self):
        self.register("tester@x.co", "test")
        self.sweep(START - 1700)
        self.sweep(START - 1600)
        self.assertEqual(self.sent, [("tester@x.co", "test", 60)])

    def test_a_mark_written_on_the_event_before_isolation_still_means_sent(self):
        event = _event()
        event["occurrences"][0]["reminders"] = [{"lead_minutes": 1440, "status": "sent", "sent_at": 1, "recipients": 1}]
        self.events.put(event)
        self.register("tester@x.co", "test")
        self.sweep(START - DAY + 60)
        self.assertEqual(self.sent, [])

    def test_someone_who_registered_after_a_notices_moment_is_not_sent_it_late(self):
        self.register("late@x.co", "test", registered=START - 7200)
        self.sweep(START - 7000)                      # the day-ahead notice is "due"; they registered since
        self.assertEqual(self.sent, [])
        self.sweep(START - 1700)                      # the hour-ahead one is theirs
        self.assertEqual(self.sent, [("late@x.co", "test", 60)])


class ARegistrationWithNoRecordedModeIsNeverTreatedAsLive(Sessions):
    def test_the_rule(self):
        self.assertEqual([registration_mode(lead) for lead in
                          ({"stripe_mode": "live"}, {"stripe_mode": "TEST "}, {}, {"stripe_mode": "prod"}, None)],
                         ["live", "test", "", "", ""])

    def test_it_is_reported_and_not_reminded(self):
        self.register("tester@x.co", "test")
        self.leads.put(_registration("unknown@x.co", ""))
        with self.assertLogs("handlers.event_reminders", "ERROR") as logs:
            result = self.sweep(START - 1700)
        self.assertEqual(self.sent, [("tester@x.co", "test", 60)])
        self.assertEqual(result["unplaced"], 1)
        self.assertIn("no recorded mode", "\n".join(logs.output))
        self.assertNotIn("unknown@x.co", "\n".join(logs.output))      # reported without the address

    def test_alone_it_puts_no_mode_in_use(self):
        self.leads.put(_registration("unknown@x.co", ""))
        event = _event()
        event["occurrences"][0]["registered_count"] = 1
        self.events.put(event)
        result = self.sweep(START - 1700)
        self.assertEqual((self.sent, result["frozen"], self.store.items), ([], 0, {}))

    def test_a_cancellation_is_announced_in_each_registrations_own_mode_and_not_to_an_unplaced_one(self):
        for email, mode in (("tester@x.co", "test"), ("buyer@x.co", "live"), ("unknown@x.co", "")):
            self.leads.put(_registration(email, mode))
        deps = events_handler._Deps(self.events, self.leads, self.store, None, None, None, None, None, owner="test")
        with self.assertLogs("handlers.events", "ERROR"):
            told = [who for who in deps.audience(TENANT, "ev_1", "o1") if events_handler._placed(who, "o1")]
        self.assertEqual(sorted((r["email"], r["stripe_mode"]) for r in told),
                         [("buyer@x.co", "live"), ("tester@x.co", "test")])

    def test_no_reminder_or_event_path_reads_an_absent_mode_as_live(self):
        import pathlib
        src = pathlib.Path(__file__).resolve().parents[1] / "src" / "handlers"
        for name in ("event_reminders.py", "events.py", "test_page_serve.py", "routes_resolve.py"):
            with self.subTest(file=name):
                self.assertNotIn('or "live"', (src / name).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
