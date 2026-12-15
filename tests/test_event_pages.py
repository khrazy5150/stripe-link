"""An event that changes must reach the pages that show it, and a reminder must carry the way in.

Both found on one real event, 2026-12-14. The tenant uploaded their recording after publishing the
registration page, and the page went on saying "the host has not posted the link yet": a page bakes its
event in at publish and nothing re-rendered it. And the reminder for an automated event said "we'll send
the link shortly" to every registrant, because it looked only for a join link, which such an event never
has.
"""
import json
import pathlib
import unittest

from stripe_link.domain.event_pages import pages_showing_event, republish_pages_for_event
from stripe_link.domain.registration_email import registration_reminder, watch_url

ROOT = pathlib.Path(__file__).resolve().parents[1]
TENANT = "t1"


class Repo:
    def __init__(self, rows, id_field):
        self.rows = {row[id_field]: dict(row) for row in rows}
        self.id_field = id_field
        self.puts = []

    def list_for_tenant(self, tenant_id):
        return [dict(row) for row in self.rows.values()]

    def get(self, tenant_id, document_id):
        row = self.rows.get(document_id)
        return dict(row) if row else None

    def put(self, document):
        self.rows[document[self.id_field]] = dict(document)
        self.puts.append(dict(document))
        return document


def world():
    products = Repo([
        {"product_id": "p_event", "lead_capture": {"event_id": "ev_1"}},
        {"product_id": "p_other_event", "lead_capture": {"event_id": "ev_2"}},
        {"product_id": "p_plain"},
    ], "product_id")
    offers = Repo([
        {"offer_id": "o_event", "items": [{"product_id": "p_event", "price_id": "x", "quantity": 1}]},
        {"offer_id": "o_other", "items": [{"product_id": "p_other_event", "price_id": "x", "quantity": 1}]},
        {"offer_id": "o_plain", "items": [{"product_id": "p_plain", "price_id": "x", "quantity": 1}]},
    ], "offer_id")
    pages = Repo([
        {"page_id": "pg_live", "offer_id": "o_event", "status": "published", "updated_at": 1},
        {"page_id": "pg_draft", "offer_id": "o_event", "status": "draft", "updated_at": 1},
        {"page_id": "pg_other", "offer_id": "o_other", "status": "published", "updated_at": 1},
        {"page_id": "pg_plain", "offer_id": "o_plain", "status": "published", "updated_at": 1},
    ], "page_id")
    return products, offers, pages


class WhichPagesShowAnEventTests(unittest.TestCase):
    def find(self, event_id):
        products, offers, pages = world()
        return pages_showing_event(TENANT, event_id, products_repo=products, offers_repo=offers,
                                   pages_repo=pages)

    def test_the_published_page_whose_offer_registers_for_it(self):
        self.assertEqual(["pg_live"], self.find("ev_1"))

    def test_a_draft_is_left_alone(self):
        self.assertNotIn("pg_draft", self.find("ev_1"))

    def test_another_events_page_is_not_touched(self):
        self.assertEqual(["pg_other"], self.find("ev_2"))

    def test_an_event_nothing_registers_for_finds_nothing(self):
        self.assertEqual([], self.find("ev_unknown"))

    def test_no_event_id_finds_nothing_rather_than_everything(self):
        """Every plain product has an EMPTY event id. Matching "" would republish the whole tenant."""
        self.assertEqual([], self.find(""))


class SavingAnEventRepublishesItsPagesTests(unittest.TestCase):
    def test_both_modes_are_walked_and_only_the_stamp_changes(self):
        worlds = {"test": world(), "live": world()}
        done = republish_pages_for_event(TENANT, "ev_1", repositories_for=worlds.__getitem__, now=500)
        self.assertEqual(["test:pg_live", "live:pg_live"], done)
        for mode in ("test", "live"):
            products, offers, pages = worlds[mode]
            self.assertEqual([{"page_id": "pg_live", "offer_id": "o_event", "status": "published",
                               "updated_at": 500}], pages.puts)
            self.assertEqual([], products.puts)
            self.assertEqual([], offers.puts)

    def test_one_mode_failing_does_not_stop_the_other(self):
        live = world()

        def repositories_for(mode):
            if mode == "test":
                raise RuntimeError("no table")
            return live

        with self.assertLogs("stripe_link.domain.event_pages", level="ERROR"):
            done = republish_pages_for_event(TENANT, "ev_1", repositories_for=repositories_for, now=5)
        self.assertEqual(["live:pg_live"], done)

    def test_the_handler_republishes_on_a_save_and_only_then(self):
        from handlers import events as handler_module

        class Events:
            def get(self, tenant_id, event_id):
                return None

            def put(self, document):
                return document

            def list_for_tenant(self, tenant_id):
                return []

        calls = []
        body = {"schema_version": "1.0", "document_type": "event", "tenant_id": TENANT,
                "event_id": "ev_1", "title": "Session", "occurrences": []}
        response = handler_module.handler(
            {"httpMethod": "POST", "body": json.dumps(body)}, None, events_repo=Events(),
            republish_fn=lambda tenant_id, event_id: calls.append((tenant_id, event_id)))
        self.assertEqual(201, response["statusCode"])
        self.assertEqual([(TENANT, "ev_1")], calls)

        calls.clear()
        refused = handler_module.handler(
            {"httpMethod": "POST", "body": json.dumps({"tenant_id": TENANT, "event_id": "ev_1"})}, None,
            events_repo=Events(), republish_fn=lambda *a: calls.append(a))
        self.assertNotEqual(201, refused["statusCode"])
        self.assertEqual([], calls, "a save that was refused changed nothing, so nothing is re-rendered")

        calls.clear()
        handler_module.handler(
            {"httpMethod": "GET", "queryStringParameters": {"tenant_id": TENANT}}, None,
            events_repo=Events(), republish_fn=lambda *a: calls.append(a))
        self.assertEqual([], calls)

    def test_a_failed_republish_does_not_fail_the_save(self):
        from stripe_link.document_route import save_document

        class Events:
            def put(self, document):
                return document

        def explode(saved):
            raise RuntimeError("pages table unreachable")

        with self.assertLogs("stripe_link.document_route", level="WARNING"):
            response = save_document({"body": json.dumps({"tenant_id": TENANT})}, Events(),
                                     lambda document: None, "event", "invalid_event", on_saved=explode)
        self.assertEqual(201, response["statusCode"])

    def test_the_events_function_is_granted_what_the_republish_reaches(self):
        template = (ROOT / "template.yaml").read_text(encoding="utf-8")
        block = template[template.index("  EventsFunction:"):template.index("  ReviewsPublicFunction:")]
        self.assertIn('DynamoDBCrudPolicy:\n            TableName: !ImportValue {Fn::Sub: '
                      '"${ProjectPrefix}-data-${Environment}:PagesTable"}', block)
        for table in ("ProductsTable", "OffersTable"):
            self.assertIn('DynamoDBReadPolicy:\n            TableName: !ImportValue {Fn::Sub: '
                          f'"${{ProjectPrefix}}-data-${{Environment}}:{table}"}}', block)


AUTO = {"title": "Session", "delivery": "auto", "video_url": "https://cdn.example/v.mp4"}
LIVE = {"title": "Session", "delivery": "live"}
OCCURRENCE = {"occurrence_id": "occ_1", "starts_at": 1_900_000_000, "timezone": "UTC"}


class TheReminderCarriesTheWayInTests(unittest.TestCase):
    def test_an_automated_event_links_back_to_the_registration_page(self):
        link = watch_url(AUTO, "https://shop.example/webinar", "lead_1", "tok")
        message = registration_reminder(AUTO, OCCURRENCE, 60, name="Sam", watch_url=link)
        self.assertEqual("https://shop.example/webinar?r=lead_1&k=tok", link)
        self.assertIn(link.replace("&", "&amp;"), message["html"])
        self.assertIn(f"Join here: {link}", message["text"])
        self.assertNotIn("send the link", message["text"])

    def test_an_automated_event_never_promises_a_link_that_is_not_coming(self):
        """A registration made before the page address was kept has nothing to build a link from."""
        message = registration_reminder(AUTO, OCCURRENCE, 60, watch_url=watch_url(AUTO, "", "lead_1", "tok"))
        for body in (message["text"], message["html"]):
            self.assertNotIn("send the link", body)
            self.assertIn("page you registered on", body)

    def test_a_live_event_keeps_its_join_link(self):
        event = {**LIVE, "join_url": "https://meet.example/room"}
        self.assertEqual("", watch_url(event, "https://shop.example/webinar", "lead_1", "tok"))
        message = registration_reminder(event, OCCURRENCE, 60)
        self.assertIn("Join here: https://meet.example/room", message["text"])

    def test_a_live_event_with_no_link_yet_still_says_one_is_coming(self):
        self.assertIn("We'll send the link shortly.", registration_reminder(LIVE, OCCURRENCE, 60)["text"])

    def test_the_sweep_hands_the_registrants_own_link_to_the_mail(self):
        from handlers import event_reminders

        class Leads:
            def list_for_tenant(self, tenant_id):
                return [{"lead_id": "lead_1", "attend_token": "tok", "occurrence_id": "occ_1",
                         "event_id": "ev_1", "page_id": "pg", "stripe_mode": "test", "status": "new",
                         "page_url": "https://shop.example/webinar",
                         "fields": {"email": "jane@example.com", "name": "Jane"}}]

        registrant = event_reminders._registrants_for(Leads(), TENANT, "occ_1", "ev_1")[0]
        self.assertEqual("https://shop.example/webinar?r=lead_1&k=tok",
                         watch_url(AUTO, registrant["page_url"], registrant["lead_id"],
                                   registrant["attend_token"]))
        source = (ROOT / "src/handlers/event_reminders.py").read_text(encoding="utf-8")
        self.assertIn("watch_url=watch_url(record,", source)


class TheRegistrationRemembersItsPageTests(unittest.TestCase):
    """The reminder sweep has no request to read an address from. The lead has to carry it."""

    def register(self, headers, **body):
        from handlers.leads import handler
        from tests.fakes import FakeDocumentRepository
        from tests.test_lead_capture import _offer, _product

        leads = FakeDocumentRepository("lead_id")
        offers = FakeDocumentRepository("offer_id")
        products = FakeDocumentRepository("product_id")
        events = FakeDocumentRepository("event_id")
        offers.put(_offer())
        products.put(_product())
        events.put({"schema_version": "1.0.0", "document_type": "event", "tenant_id": "t1",
                    "event_id": "ev_1", "title": "Session",
                    "occurrences": [{"occurrence_id": "o1", "starts_at": 1_800_086_400}]})
        payload = {"tenant_id": "t1", "offer_id": "off_1", "page_id": "pg_1",
                   "fields": {"email": "jane@example.com"}, **body}
        response = handler(
            {"httpMethod": "POST", "body": json.dumps(payload), "headers": headers,
             "requestContext": {"identity": {"sourceIp": "1.2.3.4"}}}, None,
            leads_repo=leads, offers_repo=offers, products_repo=products,
            notifications_repo=FakeDocumentRepository("notification_id"), events_repo=events,
            now_fn=lambda: 1_800_000_000)
        self.assertEqual(201, response["statusCode"])
        return leads.list_for_tenant("t1")[0]

    def test_a_registration_keeps_the_page_it_was_made_on(self):
        lead = self.register({"Referer": "https://shop.example/"}, event_id="ev_1", occurrence_id="o1",
                             page_url="https://shop.example/webinar?utm=x")
        self.assertEqual("https://shop.example/webinar", lead["page_url"])

    def test_an_ordinary_lead_does_not(self):
        lead = self.register({"Referer": "https://shop.example/"},
                             page_url="https://shop.example/webinar")
        self.assertNotIn("page_url", lead)


class ARegistrantArrivingEarlyIsNotAskedToRegisterTests(unittest.TestCase):
    """The mail says "Join the session" and lands on the registration page. Before the start that page
    showed the form again -- to the one visitor who already holds a seat -- and nowhere to watch."""

    @classmethod
    def setUpClass(cls):
        cls.source = (ROOT / "src/stripe_link/runtime/html.py").read_text(encoding="utf-8")

    def test_the_block_says_they_are_in_and_where_to_come_back(self):
        from stripe_link.runtime.html import render_event_registered

        block = render_event_registered(None)
        self.assertIn("You&#x27;re registered", block)
        self.assertIn("The session starts right here", block)
        self.assertIn("data-registered-when", block)
        self.assertIn("data-registered-countdown", block)
        self.assertNotIn("<form", block)

    def test_the_tenant_can_word_the_heading(self):
        from stripe_link.runtime.html import render_event_registered

        self.assertIn("Seat saved", render_event_registered({"registered_title": "Seat saved"}))

    def test_it_is_one_of_the_blocks_the_island_chooses_between(self):
        self.assertIn("""'      <div data-event-block="registered" hidden>',""", self.source)
        self.assertIn("const state = live ? 'live' : (mine ? 'registered'", self.source)

    def test_only_a_registrant_who_has_not_given_the_seat_back_gets_it(self):
        self.assertIn("const mine = (knownRegistrant && !seatGivenBack)", self.source)
        self.assertIn("seatGivenBack = true;", self.source)

    def test_the_link_opens_a_watch_view_not_the_sales_page(self):
        """The registrant landed at the top of the landing page, with the session screens below."""
        self.assertIn("stage.className = 'sl-watch-stage';", self.source)
        self.assertIn("stage.appendChild(eventCta);", self.source)
        self.assertIn("html.sl-watch main>:not(.sl-brand-label):not(.sl-watch-stage):not(.sl-legal)"
                      "{display:none}", self.source)

    def test_the_gate_hands_the_page_back_if_the_stage_never_appears(self):
        from stripe_link.runtime.html import WATCH_GATE_SCRIPT

        self.assertIn("classList.add('sl-watch')", WATCH_GATE_SCRIPT)
        self.assertIn("if(!document.querySelector('.sl-watch-stage'))d.classList.remove('sl-watch')",
                      WATCH_GATE_SCRIPT)

    def test_only_a_page_with_an_event_carries_the_gate(self):
        self.assertIn('(WATCH_GATE_SCRIPT if "data-event-cta" in body else ""),', self.source)

    def test_cancelling_hands_the_sales_page_back(self):
        self.assertIn("document.documentElement.classList.remove('sl-watch');", self.source)

    def test_the_link_names_the_sitting(self):
        self.assertEqual("https://shop.example/webinar?r=lead_1&k=tok&o=occ_1",
                         watch_url(AUTO, "https://shop.example/webinar", "lead_1", "tok", "occ_1"))


if __name__ == "__main__":
    unittest.main()
