"""A webinar's length to the second, and whether its recording is there (plans/WEBINAR_SALES.md §25.13).

Two things the walkthrough of 2026-12-17 asked for after a 57:02 recording sat in a builder that said
60 minutes over a player that had been pointed at a file 12 seconds before it existed:

* ONE definition of how long a session runs (`events.duration_seconds`): the recording's own length when
  the event has it, `duration_minutes` whole minutes when it does not. Everything that depends on the
  length asks that function, so this file pins each of those against a 3422-second recording and against
  an event saved before the field existed.
* A bounded check of a recording on the platform's own CDN, and nothing fetched from anywhere else.
"""
import io
import pathlib
import unittest
from datetime import datetime
from decimal import Decimal
from urllib import error
from zoneinfo import ZoneInfo

from stripe_link.domain import recording_check as rc
from stripe_link.domain import webinar_sales as ws
from stripe_link.domain.documents import DocumentValidationError, validate_event
from stripe_link.domain.event_schedule import ScheduleError, validate as validate_schedule
from stripe_link.domain.events import (LIVE, ENDED, duration_minutes, duration_seconds, elapsed_seconds, ends_at,
                                       joinable_until, minutes_for, replay_until, session_state)
from stripe_link.domain.ics import invite_for_occurrence
from stripe_link.repositories.recording_probe import _NoRedirect, probe_recording

NY = ZoneInfo("America/New_York")
START = int(datetime(2027, 1, 4, 19, 0, tzinfo=NY).timestamp())
NOW = int(datetime(2027, 1, 2, 9, 0, tzinfo=NY).timestamp())
VIDEO = "https://images.juniorbay.com/events/abc/original.mp4"
OCC = {"occurrence_id": "o1", "starts_at": START, "timezone": "America/New_York", "status": "scheduled"}
# 57:01.55 of video is 3422 seconds, rounded up; 58 minutes holds it.
EXACT = {"duration_seconds": 3422, "duration_minutes": 58}


def event(**extra):
    return {"schema_version": "1.0.0", "document_type": "event", "tenant_id": "t1", "event_id": "ev_w",
            "title": "Digital Marketing Masterclass", "delivery": "auto", "video_url": VIDEO,
            "duration_minutes": 60, "occurrences": [dict(OCC)], **extra}


class TheOneDefinition(unittest.TestCase):
    def test_the_recordings_own_length_wins_and_an_older_event_runs_its_minutes(self):
        self.assertEqual(duration_seconds(event(**EXACT)), 3422)
        self.assertEqual(duration_seconds(event()), 3600, "no duration_seconds: every event saved before the field existed")
        self.assertEqual(duration_seconds({}), 90 * 60, "and one with neither still gets the old default")
        self.assertEqual(duration_seconds(event(duration_seconds=Decimal("3422"), duration_minutes=Decimal("58"))), 3422,
                         "as DynamoDB gives it back")

    def test_a_value_that_is_not_a_length_falls_back_rather_than_ending_a_session_early(self):
        for bad in (0, -5, "", "soon", True, 12.5, Decimal("12.5"), None):
            with self.subTest(bad=bad):
                self.assertEqual(duration_seconds(event(duration_seconds=bad)), 3600)

    def test_minutes_are_the_seconds_rounded_up(self):
        self.assertEqual([minutes_for(s) for s in (1, 60, 61, 3421, 3422, 3480, 3481)], [1, 1, 2, 58, 58, 58, 59])
        self.assertEqual(duration_minutes(event(**EXACT)), 58)


class WhatIsSaved(unittest.TestCase):
    def refused(self, said, **extra):
        with self.assertRaisesRegex(DocumentValidationError, said):
            validate_event(event(**extra))

    def test_the_detected_length_is_saved_with_its_minutes_and_the_recording_it_came_from(self):
        validate_event(event(**EXACT, duration_detected_from=VIDEO))
        validate_event(event(**EXACT), )                       # typed in to the second: no source, still one length
        validate_event(event())                                # and an event with minutes alone, as ever

    def test_the_two_fields_cannot_say_two_lengths(self):
        for minutes in (57, 59, 60, None):
            with self.subTest(minutes=minutes):
                self.refused("rounded up to the minute \\(58\\)", duration_seconds=3422, duration_minutes=minutes)

    def test_it_is_a_whole_positive_number_of_seconds_within_a_day(self):
        for bad in (0, -1, 3422.5, "3422", True):
            with self.subTest(bad=bad):
                self.refused("duration_seconds", duration_seconds=bad, duration_minutes=58)
        self.refused("24 hours", duration_seconds=86_401, duration_minutes=1441)

    def test_a_detected_length_cannot_stay_on_a_recording_it_was_not_read_from(self):
        other = "https://images.juniorbay.com/events/xyz/original.mp4"
        said = "read from a different recording"
        self.refused(said, **EXACT, duration_detected_from=VIDEO, video_url=other)       # replaced
        self.refused(said, **EXACT, duration_detected_from=VIDEO, video_url="")          # removed
        self.refused(said, duration_detected_from=VIDEO)                                 # the source with no length


class WhenASessionIsOver(unittest.TestCase):
    def test_it_ends_when_the_recording_does(self):
        exact, legacy = event(**EXACT), event()
        self.assertEqual(ends_at(exact, OCC), START + 3422)
        self.assertEqual(ends_at(legacy, OCC), START + 3600)
        self.assertEqual(session_state(exact, OCC, now=START + 3421), LIVE)
        self.assertEqual(session_state(exact, OCC, now=START + 3422), ENDED)
        self.assertEqual(session_state(legacy, OCC, now=START + 3422), LIVE, "an older event is unchanged")

    def test_the_player_is_never_sent_past_the_end(self):
        self.assertEqual(elapsed_seconds(event(**EXACT), OCC, now=START + 5000), 3422)
        self.assertEqual(elapsed_seconds(event(**EXACT), OCC, now=START + 100), 100)

    def test_late_arrivals_and_the_replay_are_measured_from_the_same_end(self):
        exact = event(**EXACT, replay_days=2)
        self.assertEqual(joinable_until(exact, OCC), START + 3422)
        self.assertEqual(joinable_until({**exact, "late_join_minutes": 15}, OCC), START + 900)
        self.assertEqual(replay_until(exact, OCC), START + 3422 + 2 * 86_400)
        self.assertEqual(replay_until(event(replay_days=2), OCC), START + 3600 + 2 * 86_400)

    def test_the_calendar_entry_ends_with_the_recording(self):
        def end(doc):
            invite = invite_for_occurrence(doc, OCC, now=NOW)
            return next(line for line in invite.split("\r\n") if line.startswith("DTEND"))

        stamp = lambda moment: datetime.fromtimestamp(moment, ZoneInfo("UTC")).strftime("%Y%m%dT%H%M%SZ")  # noqa: E731
        self.assertIn(stamp(START + 3422), end(event(**EXACT)))
        self.assertIn(stamp(START + 3600), end(event()))

    def test_a_session_is_frozen_with_the_exact_length(self):
        self.assertEqual(ws.build_terms(event(**EXACT), None, {}, now=NOW)["recording"]["duration_seconds"], 3422)
        self.assertEqual(ws.build_terms(event(), None, {}, now=NOW)["recording"]["duration_seconds"], 3600)


class TheRoomOfferFitsTheRecording(unittest.TestCase):
    def offer(self, appears, flash=0, **extra):
        room = {"offer_id": "o_room", "appears_at_seconds": appears}
        if flash:
            room["flash_minutes"] = flash
        ws.validate_room_offer(event(room_offer=room, **extra))

    def test_it_must_appear_before_the_last_second(self):
        self.offer(3421, **EXACT)
        with self.assertRaisesRegex(ValueError, "before the recording ends"):
            self.offer(3422, **EXACT)
        with self.assertRaisesRegex(ValueError, "before the recording ends"):
            self.offer(3450, **EXACT)          # inside the 58th minute, after the recording: was allowed by minutes
        self.offer(3450)                       # an older 60-minute event is judged on its minutes, as before

    def test_the_limited_time_price_ends_by_the_last_second(self):
        self.offer(3422 - 600, 10, **EXACT)
        with self.assertRaisesRegex(ValueError, "must end before the recording does"):
            self.offer(3422 - 599, 10, **EXACT)
        self.offer(3600 - 600, 10)


class SessionsDoNotOverlap(unittest.TestCase):
    RULE = {"kind": "every_n_hours", "timezone": "America/New_York", "hours": 1, "first": "08:00", "last": "20:00"}

    def test_the_gap_is_measured_against_the_exact_length(self):
        validate_schedule(self.RULE, duration_seconds=3422, now=NOW)
        validate_schedule(self.RULE, duration_seconds=3600, now=NOW)
        with self.assertRaisesRegex(ScheduleError, "recording runs 61 minutes"):
            validate_schedule(self.RULE, duration_seconds=3601, now=NOW)

    def test_a_caller_with_minutes_alone_is_answered_as_before(self):
        validate_schedule(self.RULE, duration_minutes=60, now=NOW)
        with self.assertRaisesRegex(ScheduleError, "recording runs 61 minutes"):
            validate_schedule(self.RULE, duration_minutes=61, now=NOW)

    def test_an_event_is_validated_on_its_own_length(self):
        validate_event(event(schedule=self.RULE, occurrences=[], **EXACT))
        with self.assertRaisesRegex(DocumentValidationError, "overlap"):
            validate_event(event(schedule=self.RULE, occurrences=[], duration_seconds=3700, duration_minutes=62))


class WhichAddressesAreOurs(unittest.TestCase):
    def test_only_https_on_the_cdns_two_names(self):
        for url in (VIDEO, "https://images.juniorbay.net/events/abc/original.mp4", "https://IMAGES.JuniorBay.com/v/a.webm"):
            self.assertTrue(rc.is_platform_recording(url), url)

    def test_nothing_that_merely_looks_like_it(self):
        for url in ("http://images.juniorbay.com/events/a.mp4",
                    "https://images.juniorbay.com.evil.example/events/a.mp4",
                    "https://evilimages.juniorbay.com/events/a.mp4",
                    "https://cdn.images.juniorbay.com/events/a.mp4",
                    "https://images.juniorbay.com:8443/events/a.mp4",
                    "https://user:pw@images.juniorbay.com/events/a.mp4",
                    "https://images.juniorbay.com@evil.example/events/a.mp4",
                    "https://evil.example/?https://images.juniorbay.com/events/a.mp4",
                    "https://images.juniorbay.com", "https://images.juniorbay.com/",
                    "https://169.254.169.254/latest/meta-data", "//images.juniorbay.com/a.mp4", "", None, 7):
            with self.subTest(url=url):
                self.assertFalse(rc.is_platform_recording(url))

    def test_what_an_answer_means(self):
        self.assertEqual(rc.judge(206, "video/mp4"), rc.OK)
        self.assertEqual(rc.judge(200, "video/webm; codecs=vp9"), rc.OK)
        self.assertEqual(rc.judge(206, "application/xml"), rc.NOT_VIDEO)
        for status in (403, 404, 410, 301, 302, 307):
            self.assertEqual(rc.judge(status), rc.MISSING, status)
        for status in (500, 502, 503, 429, 0, 416):
            self.assertEqual(rc.judge(status), rc.UNAVAILABLE, status)
        self.assertEqual(rc.TEMPORARY, (rc.UNAVAILABLE,))


class Answer:
    def __init__(self, status=206, content_type="video/mp4", url=VIDEO):
        self.status, self.headers, self.url, self.read_sizes = status, {"Content-Type": content_type}, url, []

    def read(self, size=-1):
        self.read_sizes.append(size)
        return b"\0" * 16

    def getcode(self):
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TheRequestItself(unittest.TestCase):
    def ask(self, answer, url=VIDEO):
        seen = []

        def opener(req, timeout):
            seen.append((req, timeout))
            if isinstance(answer, Exception):
                raise answer
            return answer

        return probe_recording(url, opener=opener), seen

    def test_it_asks_for_the_first_kilobyte_and_waits_four_seconds(self):
        answer = Answer()
        state, ((req, timeout),) = self.ask(answer)
        self.assertEqual(state, rc.OK)
        self.assertEqual((req.get_method(), req.get_header("Range"), timeout), ("GET", "bytes=0-1023", 4))
        self.assertEqual(answer.read_sizes, [1024], "and reads no more than that, whatever was sent")

    def test_what_the_cdn_said_on_dev_when_the_file_was_not_there_yet(self):
        gone = error.HTTPError(VIDEO, 403, "Forbidden", {}, io.BytesIO(b"<Error/>"))
        self.assertEqual(self.ask(gone)[0], rc.MISSING)

    def test_no_answer_is_not_an_answer_about_the_recording(self):
        for name, problem in (("timeout", TimeoutError()), ("network", error.URLError("unreachable")),
                              ("reset", ConnectionResetError()),
                              ("server error", error.HTTPError(VIDEO, 503, "Unavailable", {}, io.BytesIO(b"")))):
            with self.subTest(name):
                self.assertEqual(self.ask(problem)[0], rc.UNAVAILABLE)

    def test_something_that_is_not_video_is_said_so(self):
        self.assertEqual(self.ask(Answer(200, "text/html"))[0], rc.NOT_VIDEO)

    def test_an_address_that_is_not_ours_is_never_requested(self):
        for url in ("https://videos.example/a.mp4", "http://images.juniorbay.com/a.mp4", "https://169.254.169.254/x.mp4"):
            with self.subTest(url=url):
                seen = []
                with self.assertRaises(ValueError):
                    probe_recording(url, opener=lambda req, timeout: seen.append(req))
                self.assertEqual(seen, [])

    def test_a_redirect_is_not_followed(self):
        self.assertIsNone(_NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://evil.example/a.mp4"))
        # And if an answer ever did arrive from somewhere else, it is not taken for the recording.
        self.assertEqual(self.ask(Answer(url="https://evil.example/a.mp4"))[0], rc.MISSING)

    def test_the_default_request_cannot_run_inside_the_test_suite(self):
        with self.assertRaisesRegex(AssertionError, "asked the real CDN"):
            probe_recording(VIDEO)


if __name__ == "__main__":
    unittest.main()


class TheCheckWhenASessionIsFrozen(unittest.TestCase):
    """§25.13 R9. The reminders sweep asks, once, whether a session's recording is there. It used to send
    a HEAD to whatever address the tenant had typed and follow its redirects."""

    OURS = "https://images.juniorbay.com/events/abc/original.mp4"

    def answers(self, url, state=None):
        from handlers.event_reminders import _recording_answers
        asked = []

        def probe(address):
            asked.append(address)
            return state
        return _recording_answers(url, probe=probe), asked

    def test_a_recording_on_our_cdn_is_asked_through_the_bounded_request(self):
        from stripe_link.domain import recording_check as rc
        self.assertEqual(self.answers(self.OURS, rc.OK), (True, [self.OURS]))
        for state in (rc.MISSING, rc.NOT_VIDEO, rc.UNAVAILABLE):
            self.assertEqual(self.answers(self.OURS, state), (False, [self.OURS]), state)

    def test_no_other_address_is_ever_requested(self):
        for url in ("https://example.com/talk.mp4", "http://images.juniorbay.com/events/abc/original.mp4",
                    "http://169.254.169.254/latest/meta-data/", "http://127.0.0.1:9001/2018-06-01/runtime/invocation/next",
                    "https://images.juniorbay.com.evil.example/a.mp4", "https://user@images.juniorbay.com/a.mp4",
                    "https://images.juniorbay.com:8443/a.mp4", "file:///etc/passwd", "ftp://example.com/a.mp4"):
            with self.subTest(url=url):
                self.assertEqual(self.answers(url, "ok"), (None, []), "not checked, and nothing was asked")

    def test_the_default_is_the_readiness_checks_own_request(self):
        from handlers.event_reminders import _recording_answers
        # tests/conftest.py refuses the real request; reaching it proves which function is used, and a
        # check that cannot run is "not there", as it always was.
        self.assertIs(_recording_answers(self.OURS), False)
        source = (pathlib.Path(__file__).resolve().parents[1] / "src/handlers/event_reminders.py").read_text()
        self.assertNotIn("urlopen", source)

    def test_a_recording_on_another_site_freezes_with_no_claim_about_it(self):
        from stripe_link.domain.webinar_sales import session_terms
        event = {"event_id": "ev_1", "delivery": "auto", "video_url": "https://example.com/talk.mp4", "duration_minutes": 30}
        terms = session_terms("t1", event, offers_repo=None, products_repo=None, now=1,
                              recording_check=lambda url: None)
        self.assertNotIn("reachable", terms["recording"])
        self.assertEqual(terms["recording"]["url"], "https://example.com/talk.mp4")
        for answer in (True, False):
            terms = session_terms("t1", event, offers_repo=None, products_repo=None, now=1,
                                  recording_check=lambda url, answer=answer: answer)
            self.assertIs(terms["recording"]["reachable"], answer)

