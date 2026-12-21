"""Who actually watched, and how far they got (plans/AUTO_WEBINAR.md P4).

Two things here are easy to get subtly wrong and impossible to notice afterwards, because the only symptom
is a number a tenant believes.

**Position is not attendance.** An auto-webinar seats a late arrival at the live edge, so somebody joining
forty minutes in starts at 2400 seconds having watched nothing at all. Crediting position as watch time
would report the latest arrivals as the most engaged audience in the room.

**The first beacon of a sitting measures nothing.** There is no interval yet, so crediting one would hand
every drive-by visitor a free chunk of attendance.
"""
import json
import secrets
import unittest

from stripe_link.domain.leads import (
    ATTENDANCE_GAP_SECONDS,
    attendance_token,
    build_lead_submission,
    record_attendance,
)

NOW = 1_800_000_000


def _lead(**overrides):
    base = build_lead_submission(
        tenant_id="ten_1", lead_id="lead_1", offer_id="off_1", page_id="page_1",
        fields={"email": "jane@example.com"}, consent={}, provenance={},
        idempotency_key="idem_1", now=NOW, event_id="evt_1", occurrence_id="occ_1",
    )
    base.update(overrides)
    return base


class WhatCountsAsWatchingTests(unittest.TestCase):
    def test_the_first_beacon_credits_nothing(self):
        lead = record_attendance(_lead(), position=0, now=NOW)
        self.assertEqual(lead["attendance"]["watched_seconds"], 0)
        self.assertEqual(lead["attendance"]["first_seen_at"], NOW)

    def test_the_second_beacon_credits_the_interval(self):
        lead = record_attendance(_lead(), position=0, now=NOW)
        lead = record_attendance(lead, position=30, now=NOW + 30)
        self.assertEqual(lead["attendance"]["watched_seconds"], 30)

    def test_a_late_arrival_is_not_credited_for_the_part_they_missed(self):
        # Joining forty minutes in: position 2400, watched 0. The whole trap in one test.
        lead = record_attendance(_lead(), position=2400, now=NOW)
        self.assertEqual(lead["attendance"]["watched_seconds"], 0)
        self.assertEqual(lead["attendance"]["furthest_position"], 2400)

    def test_presence_stops_at_the_end_of_a_scheduled_session(self):
        # §26.52: a report that arrives after the end adds the time up to the end, and no position.
        end = NOW + 40
        lead = record_attendance(_lead(), position=0, now=NOW, until=end)
        lead = record_attendance(lead, position=30, now=NOW + 30, until=end)
        late = record_attendance(lead, position=500, now=NOW + 48, until=end)
        self.assertEqual(late["attendance"], {"watched_seconds": 40, "furthest_position": 30,
                                               "first_seen_at": NOW, "last_seen_at": end})
        self.assertIs(record_attendance(late, position=900, now=NOW + 100, until=end), late, "nothing to write")
        self.assertIs(record_attendance(_lead(), position=900, now=NOW + 100, until=end).get("attendance"), None)

    def test_an_event_with_no_scheduled_session_is_counted_as_it_always_was(self):
        lead = record_attendance(_lead(), position=0, now=NOW)
        lead = record_attendance(lead, position=60, now=NOW + 60, until=None)
        self.assertEqual(lead["attendance"]["watched_seconds"], 60)
        self.assertEqual(lead["attendance"]["furthest_position"], 60)

    def test_a_gap_longer_than_the_tolerance_is_not_credited(self):
        # They closed the tab and came back an hour later. The hour is not watch time.
        lead = record_attendance(_lead(), position=0, now=NOW)
        lead = record_attendance(lead, position=60, now=NOW + ATTENDANCE_GAP_SECONDS + 1)
        self.assertEqual(lead["attendance"]["watched_seconds"], 0)

    def test_an_ordinary_hiccup_is_forgiven(self):
        lead = record_attendance(_lead(), position=0, now=NOW)
        lead = record_attendance(lead, position=60, now=NOW + ATTENDANCE_GAP_SECONDS - 1)
        self.assertEqual(lead["attendance"]["watched_seconds"], ATTENDANCE_GAP_SECONDS - 1)

    def test_furthest_position_never_goes_backwards(self):
        # They seek back to re-hear something. How deep they got does not un-happen.
        lead = record_attendance(_lead(), position=1800, now=NOW)
        lead = record_attendance(lead, position=600, now=NOW + 30)
        self.assertEqual(lead["attendance"]["furthest_position"], 1800)

    def test_it_never_mutates_the_lead_it_was_given(self):
        original = _lead()
        record_attendance(original, position=99, now=NOW)
        self.assertNotIn("attendance", original)


class TheTokenTests(unittest.TestCase):
    def test_every_registration_gets_one(self):
        self.assertTrue(attendance_token(_lead()))

    def test_two_registrations_do_not_share_one(self):
        self.assertNotEqual(attendance_token(_lead()), attendance_token(_lead()))

    def test_a_lead_without_one_cannot_be_written_to(self):
        self.assertEqual(attendance_token({"lead_id": "lead_old"}), "")


class _FakeRepo:
    def __init__(self, lead=None):
        self.lead = lead
        self.written = None

    def get(self, tenant_id, lead_id):
        return self.lead

    def put(self, document):
        self.written = document


def _beacon(**body):
    import json

    return {"httpMethod": "POST", "body": json.dumps(body)}


class TheBeaconTests(unittest.TestCase):
    def setUp(self):
        from handlers.leads import registrant_action

        self.call = registrant_action
        self.lead = _lead()
        self.token = attendance_token(self.lead)

    def test_a_good_beacon_is_recorded(self):
        repo = _FakeRepo(self.lead)
        response = self.call(_beacon(tenant_id="ten_1", lead_id="lead_1", attend_token=self.token,
                                     position=120), leads_repo=repo, now=NOW + 30)
        self.assertEqual(response["statusCode"], 202)
        self.assertEqual(repo.written["attendance"]["furthest_position"], 120)

    def test_a_wrong_token_writes_nothing_and_says_nothing(self):
        repo = _FakeRepo(self.lead)
        response = self.call(_beacon(tenant_id="ten_1", lead_id="lead_1",
                                     attend_token=secrets.token_urlsafe(16), position=120),
                             leads_repo=repo, now=NOW)
        self.assertEqual(response["statusCode"], 202)
        self.assertIsNone(repo.written)

    def test_an_unknown_registration_is_indistinguishable_from_a_known_one(self):
        # The endpoint must not become an oracle for which registrations exist: to anybody WITHOUT the
        # registration's token, one that exists answers exactly as one that does not. (Since §26.22 that
        # answer says "unavailable" rather than nothing; it says it for both.)
        missing = _FakeRepo(None)
        known = _FakeRepo(self.lead)
        a = self.call(_beacon(tenant_id="ten_1", lead_id="nope", attend_token=self.token),
                      leads_repo=missing, now=NOW)
        b = self.call(_beacon(tenant_id="ten_1", lead_id="lead_1", attend_token=secrets.token_urlsafe(16)),
                      leads_repo=known, now=NOW)
        self.assertEqual(a, b)
        self.assertEqual(json.loads(a["body"]), {"status": "accepted", "room": {"phase": "unavailable", "now": NOW}})
        self.assertIsNone(known.written)

    def test_a_malformed_body_is_shrugged_off(self):
        repo = _FakeRepo(self.lead)
        response = self.call({"httpMethod": "POST", "body": "{nonsense"}, leads_repo=repo, now=NOW)
        self.assertEqual(response["statusCode"], 202)
        self.assertIsNone(repo.written)

    def test_a_repository_failure_never_reaches_the_viewer(self):
        class Broken(_FakeRepo):
            def get(self, *a):
                raise RuntimeError("table gone")

        response = self.call(_beacon(tenant_id="ten_1", lead_id="lead_1", attend_token=self.token),
                             leads_repo=Broken(), now=NOW)
        self.assertEqual(response["statusCode"], 202)


class ItRidesTheExistingEndpointTests(unittest.TestCase):
    def test_a_registration_post_is_still_a_registration(self):
        from handlers.leads import _is_attendance_beacon

        self.assertFalse(_is_attendance_beacon(_beacon(tenant_id="ten_1", offer_id="off_1")))

    def test_a_beacon_is_told_apart_by_its_payload(self):
        from handlers.leads import _is_attendance_beacon

        self.assertTrue(_is_attendance_beacon(_beacon(attend_token="abc")))

    def test_the_view_beacon_was_left_trivial(self):
        """It was the first design and the grant guard refused it: /t/view is kept deliberately small
        ("the floor matters more than any single handler: it is paid 74 times"), and reaching the leads
        table from there dragged ten tables into it."""
        import pathlib

        page_view = (pathlib.Path(__file__).resolve().parents[1] / "src" / "handlers"
                     / "page_view.py").read_text(encoding="utf-8")
        self.assertNotIn("leads", page_view.lower())

class TheConfirmationCarriesWhoYouAreTests(unittest.TestCase):
    """An auto event has no join_url and never will, so without a watch link the confirmation promised a
    link that was never coming -- and the registrant cannot tell that from an oversight until the session
    has already run."""

    def setUp(self):
        from handlers.leads import _watch_url

        self.url = _watch_url
        self.auto = {"delivery": "auto", "title": "The class"}

    def test_an_auto_event_gets_a_watch_link_naming_the_registrant(self):
        self.assertEqual(
            self.url(self.auto, "https://shop.example/webinar", "lead_1", "tok_1"),
            "https://shop.example/webinar?r=lead_1&k=tok_1",
        )

    def test_a_live_event_keeps_its_own_join_link(self):
        self.assertEqual(self.url({"delivery": "live"}, "https://shop.example/w", "lead_1", "tok_1"), "")

    def test_a_half_built_link_is_no_link(self):
        # Promising something that does not work is worse than promising nothing.
        for args in (("https://shop.example/w", "", "tok_1"),
                     ("https://shop.example/w", "lead_1", ""),
                     ("", "lead_1", "tok_1")):
            with self.subTest(args=args):
                self.assertEqual(self.url(self.auto, *args), "")

    def test_the_referer_is_not_trusted_just_because_it_arrived(self):
        # It is attacker-controlled: it decides where a confirmation email points.
        for hostile in ("javascript:alert(1)", "http://shop.example/w", "data:text/html,x", "/relative"):
            with self.subTest(url=hostile):
                self.assertEqual(self.url(self.auto, hostile, "lead_1", "tok_1"), "")

    def test_the_link_is_rebuilt_rather_than_concatenated(self):
        # A query or fragment already on the page URL must not survive into the one we send.
        built = self.url(self.auto, "https://shop.example/w?utm=x#frag", "lead_1", "tok_1")
        self.assertEqual(built, "https://shop.example/w?r=lead_1&k=tok_1")

    def test_the_watch_link_wins_over_a_stale_join_url(self):
        from stripe_link.domain.registration_email import registration_confirmation

        event = {"title": "The class", "join_url": "https://zoom.example/j/1", "duration_minutes": 60}
        sitting = {"occurrence_id": "occ_1", "starts_at": NOW, "timezone": "UTC"}
        message = registration_confirmation(event, sitting, watch_url="https://shop.example/w?r=a&k=b")
        self.assertIn("shop.example", message["text"])
        self.assertNotIn("zoom.example", message["text"])

class TheWatchLinkNamesThePageNotTheSiteTests(unittest.TestCase):
    """A cross-origin POST carries only the origin in its Referer, so the watch link pointed at the site
    root and the registrant's "Join the session" button was a 404."""

    def setUp(self):
        from handlers.leads import _registration_page_url

        self.page = _registration_page_url

    def test_the_declared_page_supplies_the_path_the_referer_lost(self):
        self.assertEqual(self.page("https://shop.example/webinar", "https://shop.example/"),
                         "https://shop.example/webinar")

    def test_a_page_on_another_origin_is_not_believed(self):
        # It decides where a confirmation email points.
        for said in ("https://evil.example/webinar", "http://shop.example/webinar", "javascript:alert(1)",
                     "//evil.example/x", ""):
            with self.subTest(said=said):
                self.assertEqual(self.page(said, "https://shop.example/"), "https://shop.example/")

    def test_no_referer_means_nothing_is_believed(self):
        self.assertEqual(self.page("https://shop.example/webinar", ""), "")

    def test_a_query_on_the_declared_page_does_not_travel(self):
        self.assertEqual(self.page("https://shop.example/w?utm=x#f", "https://shop.example/"),
                         "https://shop.example/w")

    def test_the_form_says_where_it_is(self):
        import pathlib

        html = (pathlib.Path(__file__).resolve().parents[1] / "src" / "stripe_link" / "runtime"
                / "html.py").read_text(encoding="utf-8")
        form = html[html.index("const leadForm = document.querySelector"):]
        self.assertIn("page_url: window.location.origin + window.location.pathname", form[:3000])


class _FakeEvents:
    def __init__(self, event=None):
        self.event = event
        self.written = None

    def get(self, tenant_id, event_id):
        return self.event

    def put(self, document):
        self.written = document


class GivingTheSeatBackTests(unittest.TestCase):
    """WEBINAR.md §12's unbuilt half. It proves the SAME token attendance does, so there is one
    verification rather than two that can drift."""

    def setUp(self):
        from handlers.leads import registrant_action

        self.call = registrant_action
        self.lead = _lead()
        self.token = attendance_token(self.lead)
        self.event = {"event_id": "evt_1", "tenant_id": "ten_1",
                      "occurrences": [{"occurrence_id": "occ_1", "starts_at": NOW,
                                       "registered_count": 4}]}

    def _cancel(self, repo, events, token=None):
        return self.call(_beacon(tenant_id="ten_1", lead_id="lead_1",
                                 attend_token=token or self.token, action="unregister"),
                         leads_repo=repo, events_repo=events, now=NOW)

    def test_the_row_is_marked_not_deleted(self):
        # Deleting would take the consent record and the provenance with it -- the evidence a complaint
        # has to be answered with.
        repo = _FakeRepo(self.lead)
        self._cancel(repo, _FakeEvents(self.event))
        self.assertEqual(repo.written["status"], "archived")
        self.assertEqual(repo.written["consent"], self.lead["consent"])
        self.assertEqual(repo.written["provenance"], self.lead["provenance"])
        self.assertEqual(repo.written["unregistered_at"], NOW)

    def test_the_seat_goes_back_on_the_session_in_its_own_mode_and_the_event_is_not_written(self):
        """One transaction: the registration marked, its marker gone, the seat returned
        (plans/WEBINAR_SALES.md §5.5). The event document holds no count to give back."""
        from stripe_link.domain import webinar_sales as ws
        from tests.fakes import FakeDocumentRepository
        from tests.sitting_fakes import InMemorySittingStore

        leads = FakeDocumentRepository("lead_id")
        lead = {**self.lead, "stripe_mode": "test", "email_normalized": "a@b.co"}
        leads.put(lead)
        store = InMemorySittingStore(leads_repo=leads)
        key = ws.sitting_key("test", lead["event_id"], lead["occurrence_id"])
        marker = ws.marker_key("test", lead["event_id"], lead["occurrence_id"], "a@b.co")
        store.items[("ten_1", key)] = {ws.SEATS: 4}
        store.markers[("ten_1", marker)] = {"lead_id": "lead_1"}
        events = _FakeEvents(self.event)
        for _tap in range(2):                         # a double tap gives back one seat, not two
            self.call(_beacon(tenant_id="ten_1", lead_id="lead_1", attend_token=self.token, action="unregister"),
                      leads_repo=leads, events_repo=events, now=NOW, sittings=store)
        self.assertEqual(store.items[("ten_1", key)][ws.SEATS], 3)
        self.assertEqual(store.markers, {})
        self.assertEqual(leads.get("ten_1", "lead_1")["status"], "archived")
        self.assertIsNone(events.written)

    def test_cancelling_twice_does_not_give_back_two_seats(self):
        already = {**self.lead, "status": "archived"}
        events = _FakeEvents(self.event)
        self._cancel(_FakeRepo(already), events)
        self.assertIsNone(events.written)

    def test_a_wrong_token_cancels_nothing(self):
        repo = _FakeRepo(self.lead)
        events = _FakeEvents(self.event)
        self._cancel(repo, events, token=secrets.token_urlsafe(16))
        self.assertIsNone(repo.written)
        self.assertIsNone(events.written)

    def test_the_cancellation_stands_even_if_the_seat_count_fails(self):
        class Broken(_FakeEvents):
            def get(self, *a):
                raise RuntimeError("events table gone")

        repo = _FakeRepo(self.lead)
        response = self._cancel(repo, Broken())
        self.assertEqual(response["statusCode"], 202)
        self.assertEqual(repo.written["status"], "archived")

    def test_it_is_indistinguishable_from_a_beacon_to_the_caller(self):
        # The endpoint must not confirm that a cancellation took, any more than it confirms a token.
        cancelled = self._cancel(_FakeRepo(self.lead), _FakeEvents(self.event))
        beaconed = self.call(_beacon(tenant_id="ten_1", lead_id="lead_1", attend_token=self.token),
                             leads_repo=_FakeRepo(self.lead), events_repo=None, now=NOW)
        self.assertEqual(cancelled, beaconed)


class TheSeatCountNeverGoesNegativeTests(unittest.TestCase):
    def test_releasing_more_than_were_taken_floors_at_zero(self):
        from stripe_link.domain.events import release_registration

        event = {"occurrences": [{"occurrence_id": "occ_1", "registered_count": 0}]}
        released = release_registration(event, "occ_1")
        # A negative count would make seats_left claim more room than the session has, and reopen a
        # session that is genuinely full. Drifting toward caution is the only safe direction.
        self.assertEqual(released["occurrences"][0]["registered_count"], 0)

    def test_it_does_not_mutate_what_it_was_given(self):
        from stripe_link.domain.events import release_registration

        event = {"occurrences": [{"occurrence_id": "occ_1", "registered_count": 2}]}
        release_registration(event, "occ_1")
        self.assertEqual(event["occurrences"][0]["registered_count"], 2)

class TellMeAboutTheNextOneTests(unittest.TestCase):
    """WEBINAR.md §12's third deferral. They are NOT registered -- they asked to be told, which has to
    read like a different thing, because the way they would discover otherwise is by turning up."""

    def setUp(self):
        import handlers.events as events

        self.announce = events._announce_new_sitting
        self.waiting = {**_lead(), "wants_next": True, "event_id": "evt_1", "stripe_mode": "live",
                        "occurrence_id": "", "fields": {"email": "casey@example.com", "name": "Casey"}}
        self.sent = []
        events._notify_new_sitting = lambda *a: self.sent.append(a)

    def _repo(self, leads):
        class Repo:
            written = []

            def list_for_tenant(self, _tenant, **_kw):
                return leads

            def put(self, document):
                Repo.written.append(document)

        Repo.written = []
        return Repo()

    def _event(self, occ_ids, starts=NOW + 86400):
        return {"event_id": "evt_1", "tenant_id": "ten_1", "title": "The class",
                "occurrences": [{"occurrence_id": o, "starts_at": starts} for o in occ_ids]}

    def test_a_new_sitting_reaches_the_people_who_asked(self):
        repo = self._repo([self.waiting])
        self.announce(self._event(["occ_1"]), self._event(["occ_1", "occ_2"]), repo, now=NOW)
        self.assertEqual(len(self.sent), 1)

    def test_resaving_the_event_announces_nothing(self):
        # A tenant fixing a typo must not re-send.
        repo = self._repo([self.waiting])
        same = self._event(["occ_1"])
        self.announce(same, same, repo, now=NOW)
        self.assertEqual(self.sent, [])

    def test_a_sitting_that_has_already_run_is_not_news(self):
        repo = self._repo([self.waiting])
        self.announce(self._event([]), self._event(["occ_2"], starts=NOW - 86400), repo, now=NOW)
        self.assertEqual(self.sent, [])

    def test_a_cancelled_new_sitting_is_not_announced(self):
        repo = self._repo([self.waiting])
        saved = self._event(["occ_2"])
        saved["occurrences"][0]["status"] = "cancelled"
        self.announce(self._event([]), saved, repo, now=NOW)
        self.assertEqual(self.sent, [])

    def test_each_person_is_told_once_ever(self):
        # Otherwise "tell me about the next one" becomes a subscription to every sitting the tenant ever
        # schedules, and the unsubscribe for that is a product nobody wants to build.
        repo = self._repo([self.waiting])
        self.announce(self._event([]), self._event(["occ_2"]), repo, now=NOW)
        self.assertEqual(repo.written[0]["next_announced_at"], NOW)
        told = [lead for lead in repo.written]
        repo2 = self._repo(told)
        self.sent.clear()
        self.announce(self._event([]), self._event(["occ_3"]), repo2, now=NOW)
        self.assertEqual(self.sent, [])

    def test_an_ordinary_registrant_is_not_on_this_list(self):
        repo = self._repo([_lead()])
        self.announce(self._event([]), self._event(["occ_2"]), repo, now=NOW)
        self.assertEqual(self.sent, [])

    def test_somebody_who_cancelled_is_not_told_either(self):
        repo = self._repo([{**self.waiting, "status": "archived"}])
        self.announce(self._event([]), self._event(["occ_2"]), repo, now=NOW)
        self.assertEqual(self.sent, [])

    def test_the_mail_does_not_imply_a_seat_they_do_not_have(self):
        from stripe_link.domain.registration_email import next_sitting_announced

        message = next_sitting_announced({"title": "The class", "duration_minutes": 60},
                                         {"starts_at": NOW, "timezone": "UTC"}, name="Casey")
        self.assertIn("not registered yet", message["text"])
        self.assertNotIn("You're registered", message["text"])


if __name__ == "__main__":
    unittest.main()
