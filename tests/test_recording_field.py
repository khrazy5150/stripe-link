"""The recording field's decisions (plans/WEBINAR_SALES.md §25.13): when an uploaded recording is ready,
what its card says, what can be tried again without uploading again, and how long it is.

`dashboard/src/composables/recording.js` is run here in Node, unmodified. The Events editor and the
Webinar Builder mount the same component over it (`shared/VideoUploadField.vue`), so this is the
behaviour of both; tests/test_webinar_builder_screen.py pins that neither keeps a copy.

The defect this file starts from, found in the signed-in walkthrough on DEV, 2026-12-17: a 1.18 GB
recording uploaded, a player appeared, and it never played. The image service's `pending` status row
carries the address the file WILL have; the dashboard took an address for "ready", and the player asked
for the file 12 seconds before it existed. One 403, and a <video> does not ask twice.
"""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import unittest

from stripe_link.domain import recording_check
from stripe_link.domain.documents import validate_event
from stripe_link.domain.events import duration_seconds, minutes_for

ROOT = pathlib.Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
URL = "https://images.juniorbay.com/events/0cKzpOu6ELY/original.mp4"
OTHER = "https://images.juniorbay.com/events/another/original.mp4"
ELSEWHERE = "https://videos.example/webinars/abc.mp4"
# What the image service really wrote for that upload (read from its table on DEV), in order.
PENDING = {"status": "pending", "urls": {"original": URL, "thumb": {"jpg": URL.replace("original.mp4", "thumb.jpg")}}}
PROCESSING = {"status": "processing", "urls": {}}
COMPLETE = {"status": "complete", "urls": {"original": URL}}


def run(*steps):
    done = subprocess.run([NODE, str(ROOT / "tests/recording_harness.mjs")], input=json.dumps({"steps": list(steps)}),
                          capture_output=True, text=True, check=False, cwd=ROOT)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    crashes = [row["crash"] for row in out if isinstance(row, dict) and row.get("crash")]
    assert not crashes, crashes[0]
    return out


def call(fn, *args):
    return run({"do": "call", "fn": fn, "args": list(args)})[0]


@unittest.skipUnless(NODE, "node is not installed")
class WhenAnUploadIsReady(unittest.TestCase):
    def test_a_pending_status_with_an_address_is_not_ready(self):
        self.assertEqual(call("videoStatusAnswer", PENDING), {"state": "waiting"})
        self.assertEqual(call("videoStatusAnswer", PROCESSING), {"state": "waiting"})
        self.assertEqual(call("videoStatusAnswer", {}), {"state": "waiting"})
        self.assertEqual(call("videoStatusAnswer", {"status": "complete", "urls": {}}), {"state": "waiting"},
                         "complete with no address is not an address either")

    def test_complete_is(self):
        self.assertEqual(call("videoStatusAnswer", COMPLETE), {"state": "ready", "url": URL})

    def test_the_wait_goes_on_through_pending_and_processing_until_complete(self):
        """The sequence DEV recorded: the address is there from the first answer, the file is not."""
        (out,) = run({"do": "poll", "answers": [PENDING, PENDING, PROCESSING, PROCESSING, COMPLETE]})
        self.assertEqual((out["url"], out["asked"]), (URL, 5))

    def test_a_failure_is_said_and_names_the_upload_to_ask_about_again(self):
        for status in ("failed", "error"):
            with self.subTest(status):
                (out,) = run({"do": "poll", "answers": [PENDING, {"status": status, "error": "copy failed"}]})
                self.assertEqual((out["code"], out["uploadId"]), ("processing_failed", "up_1"))
                self.assertIn("was uploaded", out["error"])

    def test_it_gives_up_after_its_time_and_can_be_asked_again(self):
        (out,) = run({"do": "poll", "answers": [PENDING], "timeoutMs": 20000})
        self.assertEqual((out["code"], out["uploadId"]), ("processing_timeout", "up_1"))
        self.assertGreaterEqual(out["waited"], 20000)
        self.assertGreater(out["asked"], 5)
        # Asked again by id, with nothing uploaded: the service has finished meanwhile.
        (again,) = run({"do": "poll", "answers": [COMPLETE]})
        self.assertEqual(again["url"], URL)

    def test_a_status_request_that_fails_is_asked_again_and_is_not_a_failed_recording(self):
        (out,) = run({"do": "poll", "answers": ["throw", "throw", PROCESSING, COMPLETE]})
        self.assertEqual((out["url"], out["asked"]), (URL, 4))


def card(*changes, new=""):
    steps = [{"do": "rec", "new": new, "set": changes[0] if changes else {}}]
    steps += [{"do": "rec", "set": change} for change in changes[1:]]
    return run(*steps)


@unittest.skipUnless(NODE, "node is not installed")
class TheCard(unittest.TestCase):
    """Four lines, each with its own evidence."""

    def test_an_upload_from_first_byte_to_ready(self):
        uploading, processing, arrived, answered, metadata, ready = card(
            {"source": "upload", "upload": "working", "percent": 40},
            {"upload": "done", "processing": "working", "uploadId": "up_1"},
            {"processing": "done", "url": URL, "media": "loading", "access": "checking"},
            {"access": "ok"},
            {"media": "metadata", "seconds": 3422},
            {"media": "ready"})
        self.assertEqual(uploading["rows"], {"upload": "working", "access": "waiting", "metadata": "waiting", "ready": "waiting"})
        self.assertEqual((uploading["status"], uploading["notes"]["upload"]), ("uploading", "40%"))
        # Uploading and processing are two different things, and are shown as two.
        self.assertEqual(processing["rows"], {"upload": "done", "access": "working", "metadata": "waiting", "ready": "waiting"})
        self.assertEqual((processing["status"], processing["notes"]["access"]), ("processing", "Processing…"))
        self.assertEqual(arrived["rows"]["access"], "working", "the service saying complete is not the address answering")
        self.assertEqual(answered["rows"], {"upload": "done", "access": "done", "metadata": "working", "ready": "working"})
        self.assertEqual(metadata["rows"], {"upload": "done", "access": "done", "metadata": "done", "ready": "working"})
        self.assertEqual((metadata["status"], ready["status"]), ("checking", "ready"))
        self.assertEqual(set(ready["rows"].values()), {"done"})

    def test_the_lines_are_named_for_what_was_actually_checked(self):
        (shown,) = card({"source": "upload", "upload": "working"})
        self.assertEqual(shown["labels"], ["Upload completed", "Recording processed and accessible",
                                           "Video metadata loaded", "Ready to play"])
        self.assertFalse(any("verified" in label.lower() for label in shown["labels"]))

    def test_processing_that_fails_or_runs_out_of_time_is_shown_and_retried_by_id(self):
        for state, said in (("failed", "Processing failed."), ("timeout", "longer than expected")):
            with self.subTest(state):
                (shown,) = card({"source": "upload", "upload": "done", "processing": state, "uploadId": "up_1"})
                self.assertEqual((shown["rows"]["upload"], shown["rows"]["access"], shown["status"]), ("done", "failed", "failed"))
                self.assertIn(said, shown["notes"]["access"])
                self.assertEqual(shown["retry"], "status", "ask the service again: nothing is uploaded again")

    def test_an_address_that_answers_403_is_shown_and_tried_again_without_an_upload(self):
        """What happened on DEV, as the card now sees it; and then the same address answering."""
        refused, playing = card({"media": "failed", "access": "failed", "mediaError": "Its address did not return a video."},
                                {"media": "ready", "access": "ok", "seconds": 3422}, new=URL)
        self.assertEqual(refused["rows"], {"upload": "done", "access": "failed", "metadata": "waiting", "ready": "waiting"})
        self.assertEqual((refused["status"], refused["retry"]), ("failed", "load"))
        self.assertEqual((playing["status"], playing["retry"]), ("ready", ""))

    def test_a_file_the_browser_cannot_play_is_not_ready(self):
        (shown,) = card({"access": "ok", "media": "failed", "mediaError": "The file is damaged."}, new=URL)
        self.assertEqual(shown["rows"], {"upload": "done", "access": "done", "metadata": "failed", "ready": "failed"})
        self.assertEqual((shown["status"], shown["notes"]["ready"], shown["retry"]), ("failed", "The file is damaged.", "load"))

    def test_a_recording_that_plays_but_does_not_say_its_length(self):
        (shown,) = card({"access": "ok", "media": "ready", "seconds": 0}, new=URL)
        self.assertEqual((shown["rows"]["metadata"], shown["rows"]["ready"]), ("failed", "done"))
        self.assertIn("Enter its length", shown["notes"]["metadata"])
        self.assertNotEqual(shown["status"], "ready")

    def test_another_sites_recording_is_judged_by_the_player_when_its_address_cannot_be_asked(self):
        waiting, loaded = card({"access": "unknown"}, {"media": "ready", "seconds": 600}, new=ELSEWHERE)
        self.assertEqual(waiting["rows"]["access"], "working")
        self.assertEqual((loaded["rows"]["access"], loaded["status"]), ("done", "ready"))

    def test_nothing_is_retried_before_the_bytes_are_uploaded_and_no_card_without_a_recording(self):
        (empty,) = card()
        self.assertEqual((empty["status"], empty["retry"]), ("empty", ""))
        (broken,) = card({"source": "upload", "upload": "failed"})
        self.assertEqual((broken["status"], broken["retry"]), ("failed", ""))

    def test_a_browsers_media_error_is_said_plainly(self):
        self.assertIn("did not return a video", call("mediaErrorText", 4))
        self.assertIn("connection", call("mediaErrorText", 2))
        self.assertIn("damaged", call("mediaErrorText", 3))


@unittest.skipUnless(NODE, "node is not installed")
class TheLength(unittest.TestCase):
    def test_57_01_55_is_3422_seconds_and_58_minutes(self):
        self.assertEqual(call("detectedSeconds", 3421.553991), 3422)
        self.assertEqual(call("minutesFor", 3422), 58)
        self.assertEqual(call("clockTime", 3422), "00:57:02")
        self.assertEqual(minutes_for(3422), 58, "the server rounds the same way")

    def test_rounding_is_up_and_float_noise_is_not_a_second(self):
        self.assertEqual([call("detectedSeconds", value) for value in (3422.0, 3422.0000001, 3422.4, 0.2)],
                         [3422, 3422, 3423, 1])

    def test_a_length_the_browser_cannot_give_is_none(self):
        steps = [{"do": "call", "fn": "detectedSeconds", "args": [value]} for value in (0, -1, None, "abc")]
        self.assertEqual(run(*steps), [0, 0, 0, 0])
        # Infinity (a stream) and NaN do not survive JSON; ask for them as JavaScript produces them.
        self.assertEqual(call("detectedSeconds", "Infinity"), 0)

    def form(self, *steps):
        return run(*[{"do": "form", **step} for step in steps])

    def test_a_detected_length_becomes_the_events_and_validates_on_the_server(self):
        (out,) = self.form({"new": {"video_url": URL, "duration_minutes": 60}, "detect": {"seconds": 3421.553991, "url": URL}})
        self.assertEqual(out["document"], {"duration_seconds": 3422, "duration_minutes": 58,
                                           "duration_detected_from": URL, "video_url": URL})
        self.assertEqual((out["seconds"], out["detected"]), (3422, True))
        saved = {"schema_version": "1.0.0", "document_type": "event", "tenant_id": "t1", "event_id": "ev_1",
                 "title": "Masterclass", "delivery": "auto", **out["document"]}
        validate_event(saved)
        self.assertEqual(duration_seconds(saved), 3422)

    def test_replacing_the_recording_drops_the_length_read_from_the_old_one(self):
        detected, replaced = self.form(
            {"new": {"video_url": URL, "duration_minutes": 60}, "detect": {"seconds": 3422, "url": URL}},
            {"set": {"video_url": OTHER}, "drop": True})
        self.assertTrue(replaced["result"])
        self.assertEqual(replaced["document"], {"duration_minutes": 58, "video_url": OTHER},
                         "no seconds and no source: the minutes stay as a typed value until the new file is read")
        self.assertEqual((replaced["seconds"], replaced["detected"]), (58 * 60, False))
        self.assertNotIn("duration_seconds", replaced["form"])

    def test_even_if_nothing_dropped_it_the_document_never_carries_a_stale_length(self):
        """Belt and braces: the document is built from the form's own claim, checked against its own address."""
        (out,) = self.form({"new": {"video_url": OTHER, "duration_minutes": 58, "duration_seconds": 3422,
                                    "duration_detected_from": URL}})
        self.assertEqual(out["document"], {"duration_minutes": 58, "video_url": OTHER})

    def test_removing_the_recording_drops_it_too(self):
        _, removed = self.form(
            {"new": {"video_url": URL, "duration_minutes": 60}, "detect": {"seconds": 3422, "url": URL}},
            {"set": {"video_url": ""}, "drop": True})
        self.assertEqual(removed["document"], {"duration_minutes": 58})
        self.assertFalse(removed["detected"])

    def test_a_length_is_not_taken_from_a_recording_the_form_does_not_hold(self):
        (out,) = self.form({"new": {"video_url": OTHER, "duration_minutes": 60}, "detect": {"seconds": 3422, "url": URL}})
        self.assertFalse(out["result"])
        self.assertEqual(out["document"], {"duration_minutes": 60, "video_url": OTHER})

    def test_a_length_entered_by_hand_is_exact_to_the_second(self):
        """§25.14 (R3): hours, minutes and seconds. Stored in seconds with the minutes that hold them, and
        with no `duration_detected_from`, because nothing detected it."""
        _, typed = self.form(
            {"new": {"video_url": ELSEWHERE, "duration_minutes": 60, "duration_seconds": 3600, "duration_detected_from": ELSEWHERE}},
            {"type": {"hours": 0, "minutes": 57, "seconds": 2}})
        self.assertEqual(typed["document"], {"duration_seconds": 3422, "duration_minutes": 58, "video_url": ELSEWHERE})
        self.assertEqual((typed["seconds"], typed["detected"]), (3422, False))
        self.assertEqual(typed["parts"], {"hours": 0, "minutes": 57, "seconds": 2})
        saved = {"schema_version": "1.0.0", "document_type": "event", "tenant_id": "t1", "event_id": "ev_1",
                 "title": "Masterclass", "delivery": "auto", **typed["document"]}
        validate_event(saved)
        self.assertEqual(duration_seconds(saved), 3422)

    def test_every_way_of_entering_it(self):
        for entered, seconds, minutes in (({"hours": 1, "minutes": 0, "seconds": 0}, 3600, 60),
                                          ({"hours": 1, "minutes": 2, "seconds": 3}, 3723, 63),
                                          ({"minutes": 45}, 2700, 45), ({"seconds": 30}, 30, 1),
                                          ({"minutes": 75, "seconds": 61}, 4561, 77),
                                          ({"hours": "", "minutes": "5", "seconds": ""}, 300, 5)):
            with self.subTest(entered=entered):
                _, typed = self.form({"new": {"video_url": ELSEWHERE, "duration_minutes": 60}}, {"type": entered})
                self.assertEqual((typed["document"]["duration_seconds"], typed["document"]["duration_minutes"]), (seconds, minutes))

    def test_nothing_entered_is_no_length_not_a_default(self):
        _, typed = self.form({"new": {"video_url": ELSEWHERE, "duration_minutes": 60}}, {"type": {"hours": 0, "minutes": 0, "seconds": 0}})
        self.assertEqual(typed["document"], {"video_url": ELSEWHERE})
        self.assertEqual(typed["seconds"], 0)

    def test_an_entered_length_does_not_stay_on_a_recording_that_replaced_it(self):
        _, _, after = self.form({"new": {"video_url": ELSEWHERE, "duration_minutes": 60}},
                                {"type": {"minutes": 57, "seconds": 2}},
                                {"forget": True, "set": {"video_url": OTHER}})
        self.assertTrue(after["result"])
        self.assertEqual(after["document"], {"duration_minutes": 58, "video_url": OTHER}, "its rough minutes stay; the exact seconds do not")

    def test_reading_the_stale_check_does_not_wipe_an_entered_length(self):
        _, _, after = self.form({"new": {"video_url": ELSEWHERE, "duration_minutes": 60}},
                                {"type": {"minutes": 57, "seconds": 2}}, {"drop": True})
        self.assertFalse(after["result"])
        self.assertEqual(after["document"]["duration_seconds"], 3422)

    def test_a_live_event_never_carries_seconds(self):
        _, typed = self.form({"new": {"delivery": "live", "duration_minutes": 60}}, {"type": {"minutes": 57, "seconds": 2}})
        self.assertNotIn("duration_seconds", typed["document"])

    def test_an_event_saved_before_the_field_existed_is_its_minutes(self):
        (out,) = self.form({"new": {"video_url": URL, "duration_minutes": 60}})
        self.assertEqual(out["document"], {"duration_minutes": 60, "video_url": URL})
        self.assertEqual((out["seconds"], out["detected"]), (3600, False))

    def test_a_live_event_has_no_recording_length(self):
        (out,) = self.form({"new": {"delivery": "live", "video_url": URL, "duration_minutes": 58, "duration_seconds": 3422,
                                    "duration_detected_from": URL}})
        self.assertEqual(out["document"], {"duration_minutes": 58})

    def test_the_room_offer_is_timed_against_the_exact_length(self):
        fits, late, clock = run(
            {"do": "timing", "offer": {"minutes": 57, "seconds": 1}, "length": 3422},
            {"do": "timing", "offer": {"minutes": 57, "seconds": 2}, "length": 3422},
            {"do": "timing", "offer": {"minutes": 47, "seconds": 3, "flash_minutes": 10}, "length": 3422})
        self.assertEqual(fits, {"reveal": "", "flash": ""})
        self.assertIn("57:02 long", late["reveal"])
        self.assertIn("must end before the recording does", clock["flash"])


@unittest.skipUnless(NODE, "node is not installed")
class WhichRecordingsAreOurs(unittest.TestCase):
    def test_the_dashboard_and_the_server_agree_on_every_address(self):
        """The dashboard decides whether to check a recording in the browser before Publish from the
        same question the server decides whether to check it itself. They must not differ."""
        urls = [URL, "https://images.juniorbay.net/events/abc/original.mp4", "https://IMAGES.JuniorBay.com/v/a.webm",
                ELSEWHERE, "http://images.juniorbay.com/events/a.mp4", "https://images.juniorbay.com.evil.example/a.mp4",
                "https://evilimages.juniorbay.com/a.mp4", "https://images.juniorbay.com:8443/a.mp4",
                "https://user:pw@images.juniorbay.com/a.mp4", "https://images.juniorbay.com@evil.example/a.mp4",
                "https://images.juniorbay.com", "https://images.juniorbay.com/", "", "not a url"]
        answers = run(*[{"do": "call", "fn": "isPlatformRecording", "args": [url]} for url in urls])
        self.assertEqual(answers, [recording_check.is_platform_recording(url) for url in urls])
        self.assertEqual(answers[:4], [True, True, True, False])


if __name__ == "__main__":
    unittest.main()
