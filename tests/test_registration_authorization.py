"""A webinar registration is recorded in the mode the SERVER establishes for the page it was made on.

The request's own mode is a claim. A test page claiming live and a live page claiming test are refused
alike, before anything is written: no registration, no session, no seat, no mail
(plans/WEBINAR_SALES.md §22.9).
"""
import json
import unittest
from unittest import mock

from handlers import leads as leads_handler
from stripe_link import return_url_policy
from stripe_link.domain import webinar_sales as ws
from stripe_link.domain.leads import (CONTEXT_UNVERIFIED, EVENT_NOT_ON_OFFER, MODE_MISMATCH, PAGE_NOT_FOR_OFFER,
                                      PAGE_NOT_FOUND, registration_mode, registration_refusal)
from tests.sitting_fakes import InMemorySittingStore
from tests.fakes import FakeDocumentRepository
from tests.registration_fixtures import ADDRESS, VERIFIED, from_page, page_in, registering_product, store_over
from tests.test_lead_capture import _offer

NOW = 1_800_000_000
ENV = {"PAGES_DISTRIBUTION_DOMAIN": "pages.cdn.example", "PREVIEW_DISTRIBUTION_DOMAIN": "preview.cdn.example",
       "CREATOR_HOSTING_DOMAIN": "jbay.page", "TEST_SERVE_DOMAIN": "dev-test.example"}


class TheDecision(unittest.TestCase):
    def decide(self, **changes):
        given = {"claimed_mode": "test", "served_mode": "test", "page": {"page_id": "pg_1", "offer_id": "off_1"},
                 "offer_id": "off_1", "event_id": "ev_1", "products_by_id": {"p": registering_product()}}
        return registration_refusal(**{**given, **changes})

    def test_everything_agreeing_is_accepted_in_either_mode(self):
        for mode in ("test", "live"):
            with self.subTest(mode=mode):
                self.assertEqual(self.decide(claimed_mode=mode, served_mode=mode), "")

    def test_a_claim_that_differs_from_the_served_mode_is_refused_in_both_directions(self):
        self.assertEqual(self.decide(claimed_mode="live", served_mode="test"), MODE_MISMATCH)
        self.assertEqual(self.decide(claimed_mode="test", served_mode="live"), MODE_MISMATCH)

    def test_a_mode_that_could_not_be_established_is_never_assumed(self):
        for claimed in ("test", "live"):
            self.assertEqual(self.decide(claimed_mode=claimed, served_mode=""), CONTEXT_UNVERIFIED)

    def test_the_things_named_must_belong_together(self):
        self.assertEqual(self.decide(page=None), PAGE_NOT_FOUND)
        self.assertEqual(self.decide(page={"page_id": "pg_1", "offer_id": "off_other"}), PAGE_NOT_FOR_OFFER)
        self.assertEqual(self.decide(event_id="ev_other"), EVENT_NOT_ON_OFFER)

    def test_an_offer_presented_by_a_section_counts(self):
        self.assertEqual(self.decide(page={"page_id": "pg_1", "sections": [{"type": "hero"}, {"offer_id": "off_1"}]}), "")


class ThroughTheEndpoint(unittest.TestCase):
    def setUp(self):
        self.leads = FakeDocumentRepository("lead_id")
        self.offers = FakeDocumentRepository("offer_id")
        self.offers.put(_offer())
        self.products = FakeDocumentRepository("product_id")
        self.products.put(registering_product())
        self.events = FakeDocumentRepository("event_id")
        self.events.put({"schema_version": "1.0.0", "document_type": "event", "tenant_id": "t1", "event_id": "ev_1",
                         "title": "Live training", "occurrences": [{"occurrence_id": "o1", "starts_at": NOW + 600}]})
        self.notifications = FakeDocumentRepository("notification_id")
        self.store = store_over(self.leads, self.events)

    def register(self, *, on, claiming, context=VERIFIED, **body):
        said, headers = from_page(on)
        payload = {"tenant_id": "t1", "offer_id": "off_1", "page_id": "pg_1", "fields": {"email": "jane@example.com"},
                   "event_id": "ev_1", "occurrence_id": "o1", **said, "mode": claiming, **body}
        with mock.patch.object(leads_handler, "_send_registration_confirmation") as mail:
            response = leads_handler.handler(
                {"httpMethod": "POST", "headers": headers, "body": json.dumps(payload),
                 "requestContext": {"identity": {"sourceIp": "1.2.3.4"}}},
                None, leads_repo=self.leads, offers_repo=self.offers, products_repo=self.products,
                notifications_repo=self.notifications, events_repo=self.events, now_fn=lambda: NOW,
                sittings=self.store, **context)
        return response, mail

    def assert_nothing_happened(self, response, mail, reason):
        self.assertEqual((response["statusCode"], json.loads(response["body"])["error"]), (403, f"registration_{reason}"))
        self.assertEqual(self.leads.list_for_tenant("t1"), [], "no registration")
        self.assertEqual(self.store.items, {}, "no session record in either mode")
        self.assertFalse(self.events.get("t1", "ev_1")["occurrences"][0].get("registered_count"), "no seat")
        self.assertEqual(self.notifications.list_for_tenant("t1"), [], "no notification")
        mail.assert_not_called()

    def test_a_test_page_claiming_live_is_refused_and_nothing_is_written(self):
        self.assert_nothing_happened(*self.register(on="test", claiming="live"), MODE_MISMATCH)

    def test_a_live_page_claiming_test_is_refused_and_nothing_is_written(self):
        self.assert_nothing_happened(*self.register(on="live", claiming="test"), MODE_MISMATCH)

    def test_a_valid_registration_is_recorded_in_its_pages_mode_in_both_modes(self):
        for mode in ("test", "live"):
            with self.subTest(mode=mode):
                self.setUp()
                response, mail = self.register(on=mode, claiming=mode)
                self.assertEqual(response["statusCode"], 201)
                (lead,) = self.leads.list_for_tenant("t1")
                self.assertEqual((registration_mode(lead), lead["page_url"]), (mode, ADDRESS[mode]))
                # Inside the freeze window: the session exists, frozen, with its seat, in this mode alone.
                self.assertEqual([key for (_tenant, key) in self.store.items], [ws.sitting_key(mode, "ev_1", "o1")])
                self.assertEqual(mail.call_args.kwargs["mode"], mode)

    def test_an_address_that_establishes_no_mode_is_refused_whatever_is_claimed(self):
        for claiming in ("test", "live"):
            with self.subTest(claiming=claiming):
                response, mail = self.register(on="test", claiming=claiming, page_url="https://elsewhere.example/w")
                # The declared address is on another origin than the Referer, so it is not believed, and
                # the Referer's own host is the test page's: the claim decides nothing either way.
                self.assertEqual(response["statusCode"], 201 if claiming == "test" else 403)
                self.setUp()
        said = {"served_mode": lambda *a: "", "page_in": page_in}
        self.assert_nothing_happened(*self.register(on="test", claiming="test", context=said), CONTEXT_UNVERIFIED)

    def test_a_page_that_does_not_exist_in_that_mode_is_refused(self):
        context = {**VERIFIED, "page_in": lambda mode, tenant, page: None}
        self.assert_nothing_happened(*self.register(on="live", claiming="live", context=context), PAGE_NOT_FOUND)

    def test_the_page_is_read_in_the_established_mode_and_no_other(self):
        asked = []
        context = {**VERIFIED, "page_in": lambda mode, tenant, page: asked.append(mode) or page_in(mode, tenant, page)}
        self.register(on="live", claiming="live", context=context)
        self.assertEqual(asked, ["live"])

    def test_a_page_presenting_another_offer_is_refused(self):
        context = {**VERIFIED, "page_in": lambda mode, tenant, page: page_in(mode, tenant, page, offer_id="off_other")}
        self.assert_nothing_happened(*self.register(on="test", claiming="test", context=context), PAGE_NOT_FOR_OFFER)

    def test_an_event_the_offer_does_not_register_for_is_refused(self):
        self.events.put({**self.events.get("t1", "ev_1"), "event_id": "ev_2"})
        response, mail = self.register(on="test", claiming="test", event_id="ev_2")
        self.assertEqual(json.loads(response["body"])["error"], f"registration_{EVENT_NOT_ON_OFFER}")
        self.assertEqual((self.leads.list_for_tenant("t1"), self.store.items), ([], {}))
        mail.assert_not_called()

    def test_asking_to_hear_about_the_next_session_is_checked_the_same_way(self):
        refused, _mail = self.register(on="test", claiming="live", occurrence_id="", wants_next=True)
        self.assertEqual(json.loads(refused["body"])["error"], f"registration_{MODE_MISMATCH}")
        self.assertEqual(self.leads.list_for_tenant("t1"), [])
        # Matching modes pass this check. (What the request meets after it is not this test's subject.)
        passed, _mail = self.register(on="live", claiming="live", occurrence_id="", wants_next=True)
        self.assertNotEqual(passed["statusCode"], 403)

    def test_an_ordinary_lead_names_no_event_and_is_not_asked_for_a_page(self):
        response = leads_handler.handler(
            {"httpMethod": "POST", "requestContext": {"identity": {"sourceIp": "1.2.3.4"}},
             "body": json.dumps({"tenant_id": "t1", "offer_id": "off_1", "fields": {"email": "jane@example.com"}})},
            None, leads_repo=self.leads, offers_repo=self.offers, products_repo=self.products,
            notifications_repo=self.notifications, now_fn=lambda: NOW,
            served_mode=lambda *a: self.fail("an ordinary lead must not be resolved"))
        self.assertEqual(response["statusCode"], 201)


class Routes:
    def __init__(self, *routes):
        self.routes = {(r["tenant_id"], r["short_code"]): r for r in routes}

    def get(self, tenant_id, code):
        return self.routes.get((tenant_id, code))


def _site(host, **hosting):
    return {"tenant_id": "t1", "hosting": {"platform_hostname": host, **hosting}}


class WhichModeAnAddressServes(unittest.TestCase):
    """`return_url_policy.served_mode`: the tenant's own hosts and the shared ones, from our records."""

    SITES = {"test": [_site("quill.jbay.be")], "live": [_site("quill.jbay.uk", creator_username="quill")]}
    ROUTES = Routes(
        {"tenant_id": "t1", "short_code": "Ctest", "target_type": "page", "target_page_id": "pg_1", "stripe_mode": "test"},
        {"tenant_id": "t1", "short_code": "Clive", "target_type": "page", "target_page_id": "pg_1", "stripe_mode": "live"},
        {"tenant_id": "t1", "short_code": "Cnone", "target_type": "page", "target_page_id": "pg_1"},
        {"tenant_id": "t1", "short_code": "Curl", "target_type": "url", "stripe_mode": "live"},
        {"tenant_id": "t2", "short_code": "Ctheirs", "target_type": "page", "target_page_id": "pg_1", "stripe_mode": "live"})

    def mode(self, url, *, tenant="t1", page_id="pg_1", sites=None):
        return return_url_policy.served_mode({}, tenant, url, page_id=page_id, environ=ENV,
                                             sites_by_mode=self.SITES if sites is None else sites, routes_repo=self.ROUTES)

    def test_a_site_host_serves_the_mode_its_site_is_stored_in(self):
        self.assertEqual(self.mode("https://quill.jbay.be/webinar"), "test")
        self.assertEqual(self.mode("https://quill.jbay.uk/webinar"), "live")

    def test_a_host_that_is_nobodys_or_another_tenants_establishes_nothing(self):
        self.assertEqual(self.mode("https://elsewhere.example/webinar"), "")
        self.assertEqual(self.mode("https://quill.jbay.uk/webinar", tenant="t2", sites={}), "")

    def test_a_host_stored_in_both_modes_establishes_nothing(self):
        both = {"test": [_site("quill.jbay.uk")], "live": [_site("quill.jbay.uk")]}
        self.assertEqual(self.mode("https://quill.jbay.uk/webinar", sites=both), "")

    def test_only_https_and_no_port_or_credentials(self):
        for url in ("http://quill.jbay.uk/w", "https://quill.jbay.uk:8443/w", "https://a@quill.jbay.uk/w", "", None):
            with self.subTest(url=url):
                self.assertEqual(self.mode(url), "")

    def test_the_test_viewer_serves_the_mode_its_route_records(self):
        self.assertEqual(self.mode("https://dev-test.example/published/Ctest"), "test")
        self.assertEqual(self.mode("https://dev-test.example/published/Clive/flash-sale"), "live")
        self.assertEqual(self.mode("https://dev-test.example/preview/Ctest"), "test")

    def test_a_route_with_no_mode_another_page_another_tenant_or_no_page_establishes_nothing(self):
        self.assertEqual(self.mode("https://dev-test.example/published/Cnone"), "", "never read as live")
        self.assertEqual(self.mode("https://dev-test.example/published/Ctest", page_id="pg_other"), "")
        self.assertEqual(self.mode("https://dev-test.example/published/Ctheirs"), "")
        self.assertEqual(self.mode("https://dev-test.example/published/Curl"), "")
        self.assertEqual(self.mode("https://dev-test.example/published/Cmissing"), "")
        self.assertEqual(self.mode("https://dev-test.example/"), "", "the origin alone names no route")

    def test_the_cdn_paths_state_their_mode_for_this_tenants_page(self):
        self.assertEqual(self.mode("https://pages.cdn.example/test/pg_1/index.html"), "test")
        self.assertEqual(self.mode("https://pages.cdn.example/pg_1/index.html"), "live")
        self.assertEqual(self.mode("https://pages.cdn.example/pg_other/index.html"), "")
        self.assertEqual(self.mode("https://preview.cdn.example/preview/test/t1/pg_1/index.html"), "test")
        self.assertEqual(self.mode("https://preview.cdn.example/preview/t1/pg_1/index.html"), "live")
        self.assertEqual(self.mode("https://preview.cdn.example/preview/t2/pg_1/index.html"), "")
        self.assertEqual(self.mode("https://pages.cdn.example/test/pg_1/../pg_2/index.html"), "")

    def test_a_creator_address_serves_the_mode_of_the_site_that_owns_the_username(self):
        sites = {"test": [_site("quill-test.jbay.be")], "live": [_site("quill.jbay.uk", creator_username="quill")]}
        self.assertEqual(self.mode("https://jbay.page/quill/webinar", sites=sites), "live")
        self.assertEqual(self.mode("https://jbay.page/somebody-else/webinar", sites=sites), "")
        # A username both modes' Sites answer to (the label is the fallback) settles nothing.
        self.assertEqual(self.mode("https://jbay.page/quill/webinar"), "")

    def test_a_shared_host_is_never_taken_for_a_tenants_own(self):
        claimed = {"test": [], "live": [_site("dev-test.example")]}
        self.assertEqual(self.mode("https://dev-test.example/anything", sites=claimed), "")

    def test_unreadable_records_establish_nothing(self):
        class Broken:
            def get(self, *a):
                raise RuntimeError("down")

        with self.assertLogs("stripe_link.return_url_policy", level="WARNING"):
            self.assertEqual(return_url_policy.served_mode(
                {}, "t1", "https://dev-test.example/published/Ctest", page_id="pg_1", environ=ENV,
                sites_by_mode=self.SITES, routes_repo=Broken()), "")


if __name__ == "__main__":
    unittest.main()
