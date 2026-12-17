"""Registering for a webinar (plans/WEBINAR.md P1).

A registration is a LEAD carrying `event_id` + `occurrence_id`: one list of people, one export, one consent
story, one place PII lives.

The point of these tests is that the SERVER decides whether a session can still be registered for. The page
asks the same function at publish time, but a published page is a cached artifact and the visitor's copy may
be hours old — so a page offering a closed session must not be able to create a registration.
"""
import json
import unittest

from handlers.leads import handler
from stripe_link.domain import events
from tests.fakes import FakeDocumentRepository
from tests.test_lead_capture import _offer, _product
from tests.registration_fixtures import VERIFIED, from_page, registering_product, store_over
from stripe_link.domain import webinar_sales as ws

NOW = 1_800_000_000
SOON = NOW + 86_400
PAST = NOW - 86_400


def _event(*occurrences, event_id="ev_1"):
    return {"schema_version": "1.0.0", "document_type": "event", "tenant_id": "t1", "event_id": event_id,
            "title": "Live training", "occurrences": list(occurrences)}


def _occ(occurrence_id="o1", starts=SOON, **extra):
    return {"occurrence_id": occurrence_id, "starts_at": starts, **extra}


class RegistrationTests(unittest.TestCase):
    def setUp(self):
        self.leads = FakeDocumentRepository("lead_id")
        self.offers = FakeDocumentRepository("offer_id")
        self.products = FakeDocumentRepository("product_id")
        self.notifications = FakeDocumentRepository("notification_id")
        self.events = FakeDocumentRepository("event_id")
        self.offers.put(_offer())
        self.products.put(registering_product())
        self.store = store_over(self.leads, self.events)

    def seats(self, occurrence_id="o1", mode="test"):
        return (self.store.get("t1", ws.sitting_key(mode, "ev_1", occurrence_id)) or {}).get(ws.SEATS)

    def _post(self, body):
        said, headers = from_page("test")
        return handler(
            {"httpMethod": "POST", "body": json.dumps({**said, **body}), "headers": headers,
             "requestContext": {"identity": {"sourceIp": "1.2.3.4"}}},
            None,
            leads_repo=self.leads, offers_repo=self.offers, products_repo=self.products,
            notifications_repo=self.notifications, events_repo=self.events, now_fn=lambda: NOW,
            sittings=self.store, **VERIFIED,
        )

    def _register(self, **overrides):
        body = {"tenant_id": "t1", "offer_id": "off_1", "page_id": "pg_1",
                "fields": {"email": "jane@example.com"},
                "event_id": "ev_1", "occurrence_id": "o1"}
        body.update(overrides)
        return self._post(body)

    def test_an_open_session_accepts_the_registration(self):
        self.events.put(_event(_occ()))
        response = self._register()
        self.assertEqual(response["statusCode"], 201)
        lead = self.leads.list_for_tenant("t1")[0]
        self.assertEqual((lead["event_id"], lead["occurrence_id"]), ("ev_1", "o1"))

    def test_it_takes_a_seat(self):
        self.events.put(_event(_occ(capacity=2)))
        before = self.events.get("t1", "ev_1")
        self._register()
        # On the session's own record, in the mode registered in. The event document is not written:
        # nothing an editor saves can touch a seat count (plans/WEBINAR_SALES.md §5.5).
        self.assertEqual(self.seats(), 1)
        self.assertEqual(self.events.get("t1", "ev_1"), before)

    def test_a_session_that_has_started_is_refused(self):
        self.events.put(_event(_occ(starts=PAST)))
        response = self._register()
        self.assertEqual(response["statusCode"], 409)
        self.assertEqual(json.loads(response["body"])["error"], "registration_passed")
        self.assertEqual(self.leads.list_for_tenant("t1"), [])

    def test_a_full_session_is_refused(self):
        self.events.put(_event(_occ(capacity=1, registered_count=1)))
        response = self._register()
        self.assertEqual(json.loads(response["body"])["error"], "registration_full")
        self.assertEqual(json.loads(response["body"])["message"], "This session is full.")
        self.assertEqual(self.leads.list_for_tenant("t1"), [], "the count on the page was stale; no seat was sold")

    def test_the_page_tells_the_visitor_why_and_offers_the_sessions_still_open(self):
        """The seat count a page shows can be fifteen minutes old (§23.10). The server refuses; the page
        must say what the server said, not "something went wrong", and take that session away."""
        import inspect
        from stripe_link.runtime import html
        source = inspect.getsource(html)
        self.assertIn("if (response.status === 409) {", source)
        self.assertIn("indexOf('registration_') === 0) failure.refusal = refusal", source)
        self.assertIn("window.slRefusedSessions.add(payload.occurrence_id)", source)
        self.assertIn("' Please choose another available session.'", source)
        self.assertIn("sessions.forEach((s) => { if (refused.has(s.id)) s.open = 0; });", source)
        self.assertIn("document.addEventListener('sl:session-refused', applyEventState)", source)

    def test_a_cancelled_session_is_refused(self):
        self.events.put(_event(_occ(status="cancelled")))
        self.assertEqual(json.loads(self._register()["body"])["error"], "registration_cancelled")

    def test_the_refusal_says_which_so_the_page_can_explain(self):
        """"That session has already started" is actionable; "no" is not."""
        self.events.put(_event(_occ(starts=PAST)))
        self.assertIn("already started", json.loads(self._register()["body"])["message"])

    def test_an_unknown_occurrence_is_refused(self):
        self.events.put(_event(_occ("o1")))
        self.assertEqual(json.loads(self._register(occurrence_id="ghost")["body"])["error"],
                         "registration_unknown")

    def test_an_unknown_event_is_404(self):
        self.assertEqual(self._register()["statusCode"], 404)

    def test_the_last_seat_closes_the_session(self):
        """The check and the count are the same mechanism, so this must hold end to end."""
        self.events.put(_event(_occ(capacity=1)))
        self.assertEqual(self._register()["statusCode"], 201)
        second = self._register(fields={"email": "sam@example.com"})
        self.assertEqual(json.loads(second["body"])["error"], "registration_full")


class TheTwoIdsTravelTogether(unittest.TestCase):
    """An occurrence without its event cannot be resolved; an event without an occurrence does not say
    which session."""

    def setUp(self):
        RegistrationTests.setUp(self)

    _post = RegistrationTests._post

    def test_an_occurrence_alone_is_refused(self):
        response = self._post({"tenant_id": "t1", "offer_id": "off_1", "fields": {"email": "a@b.co"},
                               "occurrence_id": "o1"})
        self.assertEqual(json.loads(response["body"])["error"], "invalid_registration")

    def test_an_event_alone_is_refused(self):
        response = self._post({"tenant_id": "t1", "offer_id": "off_1", "fields": {"email": "a@b.co"},
                               "event_id": "ev_1"})
        self.assertEqual(json.loads(response["body"])["error"], "invalid_registration")

    def test_the_document_validator_agrees(self):
        from stripe_link.domain.documents import DocumentValidationError, validate_lead_submission
        from stripe_link.domain.leads import build_lead_submission
        half = build_lead_submission(tenant_id="t", lead_id="l", offer_id="o", page_id="p",
                                     fields={"email": "a@b.co"}, consent={}, provenance={},
                                     idempotency_key="", now=NOW, event_id="ev_1")
        with self.assertRaises(DocumentValidationError):
            validate_lead_submission(half)


class AnOrdinaryLeadIsUnaffected(unittest.TestCase):
    def setUp(self):
        RegistrationTests.setUp(self)

    _post = RegistrationTests._post

    def test_no_event_means_no_event_fields_and_no_events_table(self):
        """The common path must not depend on a table it has no business knowing about: this call passes
        no events repository at all, so building one would raise."""
        response = handler(
            {"httpMethod": "POST", "requestContext": {"identity": {"sourceIp": "1.2.3.4"}},
             "body": json.dumps({"tenant_id": "t1", "offer_id": "off_1",
                                 "fields": {"email": "jane@example.com"}})},
            None,
            leads_repo=self.leads, offers_repo=self.offers, products_repo=self.products,
            notifications_repo=self.notifications, now_fn=lambda: NOW,
        )
        self.assertEqual(response["statusCode"], 201)
        lead = self.leads.list_for_tenant("t1")[0]
        self.assertEqual((lead["event_id"], lead["occurrence_id"]), ("", ""))


if __name__ == "__main__":
    unittest.main()


class TellMeAboutTheNextSessionTests(unittest.TestCase):
    """Nothing left to register for: the page offers "tell me about the next one" (plans/WEBINAR_SALES.md
    §7.2). The request names the event and NO session, which is exactly what it means -- and which the
    stored-document check used to refuse, so everybody who asked got an error (reported 2026-12-16)."""

    _post = RegistrationTests._post

    def setUp(self):
        RegistrationTests.setUp(self)
        self.events.put(_event(_occ(starts=NOW - 86_400)))        # its only session has run

    def ask(self, **overrides):
        return self._post({"tenant_id": "t1", "offer_id": "off_1", "page_id": "pg_1",
                           "fields": {"email": "casey@example.com"}, "event_id": "ev_1", "wants_next": True,
                           **overrides})

    def test_the_request_is_accepted_and_kept_as_an_interest_not_a_registration(self):
        from unittest.mock import patch

        with patch("handlers.leads._send_registration_confirmation") as confirmation:
            response = self.ask()
        self.assertEqual(response["statusCode"], 201, response["body"])
        (lead,) = self.leads.list_for_tenant("t1")
        self.assertEqual((lead["wants_next"], lead["event_id"], lead["occurrence_id"], lead["stripe_mode"]),
                         (True, "ev_1", "", "test"))
        self.assertNotIn("GSI2PK", lead, "not a registrant of any session")
        self.assertNotIn("confirmation_pending", lead)
        self.assertEqual(self.store.items, {}, "no session record, no seat")
        confirmation.assert_not_called()

    def test_a_session_and_an_event_must_still_be_named_together_otherwise(self):
        from stripe_link.domain.documents import DocumentValidationError, validate_lead_submission

        (lead,) = [self.ask() and self.leads.list_for_tenant("t1")[0]]
        with self.assertRaises(DocumentValidationError):
            validate_lead_submission({**lead, "wants_next": False})
        with self.assertRaises(DocumentValidationError):
            validate_lead_submission({**lead, "event_id": "", "occurrence_id": "o1"})
        with self.assertRaises(DocumentValidationError):
            validate_lead_submission({**lead, "occurrence_id": "o1"})      # asked for the next AND a session

    def announce(self, previous, saved):
        import handlers.events as events_handler
        from unittest.mock import patch

        with patch.object(events_handler, "_notify_new_sitting") as mail:
            events_handler._announce_new_sitting(previous, saved, self.leads, now=NOW)
        return [call.args[2]["fields"]["email"] for call in mail.call_args_list]

    def test_somebody_who_asked_twice_is_told_once_when_a_session_is_added(self):
        self.ask()
        self.ask()
        previous = self.events.get("t1", "ev_1")
        saved = {**previous, "occurrences": previous["occurrences"] + [_occ("o2", starts=SOON)]}
        self.assertEqual(self.announce(previous, saved), ["casey@example.com"])
        self.assertTrue(all(lead["next_announced_at"] == NOW for lead in self.leads.list_for_tenant("t1")))
        self.assertEqual(self.announce(previous, saved), [], "told once, ever")

    def test_they_are_told_when_a_schedule_starts_producing_sessions(self):
        """A recurring event adds no rows, so "a new session" is its rule having a next one where
        there was none."""
        self.ask()
        previous = self.events.get("t1", "ev_1")
        rule = {"kind": "weekly_times", "timezone": "UTC", "days": [0, 1, 2, 3, 4, 5, 6], "times": ["10:00"]}
        recurring = {**previous, "occurrences": [], "schedule": rule, "duration_minutes": 60}
        self.assertEqual(self.announce(previous, recurring), ["casey@example.com"])
        self.leads.put({**self.leads.list_for_tenant("t1")[0], "next_announced_at": 0})
        self.assertEqual(self.announce(recurring, {**recurring, "title": "Renamed"}), [],
                         "a schedule that already had a next session has no news")
