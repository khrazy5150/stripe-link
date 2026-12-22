"""A crop is not asked for until the image has finished processing.

Author, 2026-12-21 (plans/WEBINAR_SALES.md §26.82 C, §26.86): a crop asked for at 9:03:52 PM was refused in a
tenth of a second, two seconds before the photograph finished processing. The upload had been reported
ready at 9:03:49, correctly FOR SHOWING IT: one rendition loaded. But the image service finds the original
through its newest record for the image, and the record its processor writes while it works does not say
where the original is. So between the start of processing and its end a crop is "Original not found".

The dashboard now asks the service whether processing has finished before it asks for a crop
(composables/imageReadiness.js), in the one function every crop goes through (api/uploads.js `cropImage`).
The rule is run in Node on a clock the test moves (tests/crop_readiness_harness.mjs); the shared image
field is run by tests/image_field_harness.mjs; the wiring is pinned by its source.
"""
import json
import pathlib
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
DASHBOARD = ROOT / "dashboard/src"
UPLOADS = (DASHBOARD / "api/uploads.js").read_text(encoding="utf-8")
READINESS = (DASHBOARD / "composables/imageReadiness.js").read_text(encoding="utf-8")
FIELD_LOGIC = (DASHBOARD / "composables/imageField.js").read_text(encoding="utf-8")
FIELD = (DASHBOARD / "components/shared/ImageUploadField.vue").read_text(encoding="utf-8")
HERO_LIST = (DASHBOARD / "components/shared/MediaListField.vue").read_text(encoding="utf-8")
PRODUCT_WIZARD = (DASHBOARD / "components/products/ProductWizard.vue").read_text(encoding="utf-8")
CROPPER = (DASHBOARD / "components/shared/ImageCropper.vue").read_text(encoding="utf-8")

IMAGE = "0cYaRsYLAtE"
DEV = "https://dev.api"
# What the service said about that upload, in order (§26.82 C): the record made at upload, the processor's
# first record (no files, and no location), files appearing, and the end.
PENDING = {"id": IMAGE, "status": "pending", "baseKey": f"products/{IMAGE}/", "urls": {"small": {"webp": "x"}}}
STARTED = {"id": IMAGE, "status": "processing", "urls": {}}
PARTLY = {"id": IMAGE, "status": "processing", "urls": {"small": {"webp": "x"}, "medium": {"webp": "y"}}}
COMPLETE = {"id": IMAGE, "status": "complete", "baseKey": f"products/{IMAGE}/", "urls": {"large": {"webp": "z"}}}
THE_RACE = [PENDING, STARTED, PARTLY, PARTLY, COMPLETE]
URL = f"applied https://cdn/{IMAGE}/custom_1600x1600.webp"


def run(steps, statuses=None, *, by_image=None, **more):
    payload = {"steps": steps, "statuses": by_image or {IMAGE: statuses if statuses is not None else [COMPLETE]}, **more}
    done = subprocess.run([NODE, str(ROOT / "tests/crop_readiness_harness.mjs")], input=json.dumps(payload),
                          capture_output=True, text=True, check=False, cwd=ROOT)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def field(steps, **more):
    payload = {"value": f"https://images.juniorbay.com/products/{IMAGE}/large.webp", "crop": None, "bake": True,
               "steps": steps, "fakes": more.pop("fakes", {}), **more}
    done = subprocess.run([NODE, str(ROOT / "tests/image_field_harness.mjs")], input=json.dumps(payload),
                          capture_output=True, text=True, check=False, cwd=ROOT)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@unittest.skipUnless(NODE, "node is not installed")
class TheRaceTests(unittest.TestCase):
    def test_the_crop_of_9_03_52_waits_for_the_processor_and_is_then_asked_for_once(self):
        out = run([["press", IMAGE], ["tick"], ["tick"], ["snapshot"], ["tick"], ["tick"]], THE_RACE)
        attempt = out["attempts"]["field"]
        self.assertEqual(attempt["outcomes"], [URL])
        self.assertEqual(attempt["phases"], ["waiting", "sending", ""])
        self.assertEqual(len(out["sent"]), 1)
        # Five questions; the crop went out at the moment of the fifth answer, not before.
        self.assertEqual(len(out["asked"]), 5)
        self.assertEqual(out["sent"][0].split("@")[1], out["asked"][-1].split("@")[1])

    def test_nothing_is_asked_of_the_crop_endpoint_while_it_is_processing(self):
        for answered in range(1, 5):
            with self.subTest(status_answers_so_far=answered):
                out = run([["press", IMAGE], *[["tick"]] * (answered - 1)], THE_RACE)
                self.assertEqual(out["sent"], [])
                self.assertEqual(out["attempts"]["field"]["phases"], ["waiting"])
                self.assertEqual(out["attempts"]["field"]["outcomes"], [])
                self.assertEqual(out["waiting"], 1, "one timer, waiting on the service's next answer")

    def test_being_listed_and_loadable_is_not_being_ready(self):
        """`processing` with files listed -- what the upload's poll calls ready -- is not enough."""
        out = run([["press", IMAGE], ["tick", 3]], [PARTLY])
        self.assertEqual(out["sent"], [])


@unittest.skipUnless(NODE, "node is not installed")
class HowLongItWaitsTests(unittest.TestCase):
    def test_an_image_that_is_already_complete_is_cropped_at_once(self):
        out = run([["press", IMAGE]], [COMPLETE])
        self.assertEqual((out["attempts"]["field"]["outcomes"], out["sleeps"], out["clock"]), ([URL], [], 0))
        self.assertEqual(len(out["asked"]), 1)

    def test_an_image_the_upload_saw_complete_is_not_asked_about_at_all(self):
        out = run([["note", IMAGE], ["press", IMAGE]], [STARTED])
        self.assertEqual((out["asked"], out["attempts"]["field"]["outcomes"]), ([], [URL]))

    def test_re_cropping_an_image_already_known_complete_asks_nothing_more(self):
        out = run([["press", IMAGE], ["press", IMAGE], ["press", IMAGE]], [COMPLETE])
        self.assertEqual(out["attempts"]["field"]["outcomes"], [URL] * 3)
        self.assertEqual((len(out["asked"]), len(out["sent"])), (1, 3))

    def test_a_delayed_completion_is_waited_for_with_growing_bounded_pauses(self):
        out = run([["press", IMAGE], ["tick", 12]], [STARTED] * 11 + [COMPLETE])
        self.assertEqual(out["attempts"]["field"]["outcomes"], [URL])
        sleeps = out["sleeps"]
        self.assertEqual(sleeps[:4], [400, 520, 676, 879])
        self.assertEqual(sleeps, sorted(sleeps))
        self.assertEqual(max(sleeps), 3000)
        self.assertEqual(len(out["asked"]), len(sleeps) + 1, "one question per pause: no pause without a question")

    def test_the_wait_is_bounded(self):
        out = run([["press", IMAGE], ["tick", 200]], [STARTED])
        attempt = out["attempts"]["field"]
        self.assertEqual(attempt["outcomes"], [f"failed: image_not_ready: {out['words']['stillProcessing']}"])
        self.assertEqual(attempt["phases"], ["waiting", ""])
        self.assertEqual(out["sent"], [])
        self.assertLessEqual(out["clock"], out["words"]["timeout"])
        self.assertEqual(out["words"]["timeout"], 60000)
        self.assertEqual(out["waiting"], 0, "nothing is left polling afterwards")
        self.assertLess(len(out["asked"]), 40)

    def test_a_timeout_is_not_remembered_the_next_press_asks_again(self):
        # 5 seconds allows six questions (pauses of 400, 520, 676, 879 and 1143 ms); the seventh pause would pass it.
        out = run([["press", IMAGE], ["tick", 20], ["snapshot"], ["press", IMAGE], ["tick", 5]], [STARTED] * 8 + [COMPLETE], timeoutMs=5000)
        self.assertEqual(len(out["asked"]), 9)
        self.assertEqual(out["attempts"]["field"]["outcomes"][0].split(":")[1].strip(), "image_not_ready")
        self.assertEqual(out["attempts"]["field"]["outcomes"][1], URL)
        self.assertEqual(len(out["sent"]), 1)

    def test_a_status_request_that_fails_says_nothing_about_the_image(self):
        out = run([["press", IMAGE], ["tick", 3]], ["throw:Failed to fetch", "throw:Gateway timeout", STARTED, COMPLETE])
        self.assertEqual(out["attempts"]["field"]["outcomes"], [URL])


@unittest.skipUnless(NODE, "node is not installed")
class ItWillNeverBeReadyTests(unittest.TestCase):
    def test_a_processing_failure_ends_the_wait_at_once_with_its_reason(self):
        for status in ("error", "failed"):
            with self.subTest(status=status):
                out = run([["press", IMAGE], ["tick", 5]], [STARTED, {"id": IMAGE, "status": status, "error": "Failed to read image metadata"}])
                attempt = out["attempts"]["field"]
                self.assertEqual(attempt["outcomes"], [f"failed: image_processing_failed: {out['words']['failed']}"])
                self.assertEqual((out["sent"], len(out["asked"]), out["waiting"]), ([], 2, 0))
                self.assertFalse(attempt["busy"])

    def test_an_image_the_service_does_not_hold_is_said_so_without_waiting(self):
        out = run([["press", IMAGE], ["tick", 5]], ["throw:404"])
        self.assertEqual(out["attempts"]["field"]["outcomes"], [f"failed: image_not_found: {out['words']['missing']}"])
        self.assertEqual((out["sent"], len(out["asked"]), out["sleeps"]), ([], 1, []))

    def test_the_words_say_what_happened_what_was_kept_and_what_to_do(self):
        words = run([])["words"]
        for text in (words["stillProcessing"], words["failed"], words["missing"]):
            self.assertIn("Your image was not changed.", text)
            self.assertNotRegex(text, r"(?i)404|status|baseKey|record|exception|undefined")
        self.assertIn("Try again in a moment.", words["stillProcessing"])
        self.assertIn("Upload it again.", words["failed"])

    def test_a_crop_request_that_fails_once_the_image_is_ready_is_its_own_failure(self):
        out = run([["crop", "throw:The image is taking longer than expected to process. Please try applying the crop again."],
                   ["press", IMAGE], ["press", IMAGE]], [COMPLETE])
        first, second = out["attempts"]["field"]["outcomes"]
        self.assertIn("taking longer than expected", first)
        self.assertEqual(second, URL)                       # and the cropper is free to try again


@unittest.skipUnless(NODE, "node is not installed")
class CancelTests(unittest.TestCase):
    def test_cancel_while_waiting_means_the_crop_is_never_asked_for(self):
        out = run([["press", IMAGE], ["tick"], ["cancel"], ["tick", 6]], THE_RACE)
        attempt = out["attempts"]["field"]
        self.assertEqual((attempt["cancelled"], attempt["outcomes"]), ([True], ["cancelled"]))
        self.assertEqual(attempt["phases"], ["waiting", ""])
        self.assertEqual(out["sent"], [], "the image finished afterwards, and still nothing was asked for")
        self.assertFalse(attempt["busy"])

    def test_a_cancel_is_final_at_once_whatever_the_wait_goes_on_to_find(self):
        """Not when the service next answers: at the press. And a wait that then fails or times out says
        nothing -- the tenant cancelled, and a late "the crop was not applied" would be about nothing."""
        at_once = run([["press", IMAGE], ["cancel"]], [STARTED])
        self.assertEqual(at_once["attempts"]["field"]["outcomes"], ["cancelled"])
        for name, statuses in (("times out", [STARTED]), ("fails", [STARTED, {"id": IMAGE, "status": "error"}])):
            with self.subTest(name):
                out = run([["press", IMAGE], ["cancel"], ["tick", 200]], statuses)
                self.assertEqual(out["attempts"]["field"]["outcomes"], ["cancelled"])
                self.assertEqual(out["sent"], [])

    def test_the_answer_it_was_waiting_for_is_kept_for_the_next_crop(self):
        out = run([["press", IMAGE], ["cancel"], ["tick", 6], ["press", IMAGE]], THE_RACE)
        self.assertEqual(out["attempts"]["field"]["outcomes"], ["cancelled", URL])
        self.assertEqual((len(out["asked"]), len(out["sent"])), (5, 1))

    def test_a_crop_that_has_been_asked_for_cannot_be_called_back(self):
        out = run([["hold"], ["press", IMAGE], ["cancel"], ["release"]], [COMPLETE])
        attempt = out["attempts"]["field"]
        self.assertEqual((attempt["cancelled"], attempt["outcomes"]), ([False], [URL]))
        self.assertEqual(attempt["phases"], ["waiting", "sending", ""])

    def test_cancel_with_nothing_in_hand_just_closes(self):
        self.assertEqual(run([["cancel"]])["attempts"]["field"]["cancelled"], [True])

    def test_after_a_cancel_the_cropper_can_be_used_again_at_once(self):
        out = run([["press", IMAGE], ["cancel"], ["press", IMAGE], ["tick", 6]], THE_RACE)
        self.assertEqual(out["attempts"]["field"]["outcomes"], ["cancelled", URL])
        self.assertEqual(len(out["sent"]), 1)


@unittest.skipUnless(NODE, "node is not installed")
class OneCropTests(unittest.TestCase):
    def test_a_second_press_while_waiting_is_refused_and_one_crop_goes_out(self):
        out = run([["press", IMAGE], ["press", IMAGE], ["tick"], ["press", IMAGE], ["tick", 6]], THE_RACE)
        outcomes = out["attempts"]["field"]["outcomes"]
        self.assertEqual(sorted(outcomes), sorted(["refused: one already in hand"] * 2 + [URL]))
        self.assertEqual(len(out["sent"]), 1)

    def test_a_second_press_while_the_crop_is_in_flight_is_refused(self):
        out = run([["hold"], ["press", IMAGE], ["press", IMAGE], ["release"]], [COMPLETE])
        self.assertEqual(sorted(out["attempts"]["field"]["outcomes"]), sorted(["refused: one already in hand", URL]))
        self.assertEqual(len(out["sent"]), 1)

    def test_two_fields_waiting_on_one_image_share_the_question_not_the_crop(self):
        out = run([["press", IMAGE, "cover"], ["press", IMAGE, "hero"], ["tick", 6]], THE_RACE)
        self.assertEqual(len(out["asked"]), 5, "one stream of questions, not two")
        self.assertEqual((out["attempts"]["cover"]["outcomes"], out["attempts"]["hero"]["outcomes"]), ([URL], [URL]))
        self.assertEqual(len(out["sent"]), 2)

    def test_one_field_cancelling_does_not_cancel_the_other(self):
        out = run([["press", IMAGE, "cover"], ["press", IMAGE, "hero"], ["cancel", "cover"], ["tick", 6]], THE_RACE)
        self.assertEqual((out["attempts"]["cover"]["outcomes"], out["attempts"]["hero"]["outcomes"]), (["cancelled"], [URL]))
        self.assertEqual(len(out["sent"]), 1)


@unittest.skipUnless(NODE, "node is not installed")
class TheRightImageInTheRightPlaceTests(unittest.TestCase):
    def test_what_one_image_is_known_to_be_says_nothing_about_another(self):
        other = "0cOTHERimage"
        out = run([["press", IMAGE], ["press", other, "second"]], by_image={IMAGE: [COMPLETE], other: [STARTED]})
        self.assertEqual(out["attempts"]["field"]["outcomes"], [URL])
        self.assertEqual((out["attempts"]["second"]["outcomes"], out["attempts"]["second"]["phases"]), ([], ["waiting"]))

    def test_what_one_environment_said_is_not_believed_in_another(self):
        prod = "https://api.prod"
        out = run([["press", IMAGE], ["scope", prod], ["press", IMAGE], ["tick"]],
                  by_image={f"{DEV}|{IMAGE}": [COMPLETE], f"{prod}|{IMAGE}": [STARTED, COMPLETE]})
        self.assertEqual(out["asked"], [f"{DEV}|{IMAGE}@0", f"{prod}|{IMAGE}@0", f"{prod}|{IMAGE}@400"])
        self.assertEqual(out["sent"], [f"{DEV}|{IMAGE}@0", f"{prod}|{IMAGE}@400"])

    def test_a_note_from_the_upload_is_scoped_the_same_way(self):
        out = run([["note", IMAGE], ["scope", "https://api.prod"], ["press", IMAGE]], [STARTED])
        self.assertEqual(out["sent"], [])
        self.assertEqual(len(out["asked"]), 1)

    def test_the_dashboard_scopes_by_the_api_it_is_talking_to(self):
        made = UPLOADS[UPLOADS.index("const readiness = createReadiness({"):]
        made = made[:made.index("});")]
        self.assertIn("status: (imageId) => apiRequest(`/upload/status/${encodeURIComponent(imageId)}`),", made)
        self.assertIn("scope: () => getApiBase(),", made)
        self.assertEqual(UPLOADS.count("createReadiness("), 1, "one for the whole dashboard")


@unittest.skipUnless(NODE, "node is not installed")
class TheSharedImageFieldTests(unittest.TestCase):
    """composables/imageField.js: what the tenant sees while the crop waits, and what Cancel does."""

    def test_while_it_waits_the_cropper_is_busy_can_be_cancelled_and_nothing_is_changed(self):
        out = field(["open", "press"], gated=True)
        last = out["trail"][-1]
        self.assertEqual((last["cropping"], last["uploading"], last["waiting"], last["emits"], last["error"]), (True, True, True, 0, ""))
        self.assertNotIn("crop", [call[0] for call in out["calls"]])

    def test_cancel_while_it_waits_closes_the_cropper_and_the_crop_never_happens(self):
        out = field(["open", "press", "cancel", "ready"], gated=True)
        after_cancel, after_ready = out["trail"][2], out["trail"][3]
        self.assertEqual((after_cancel["cropping"], after_cancel["uploading"], after_cancel["waiting"]), (False, False, False))
        self.assertEqual((after_ready["emits"], after_ready["toasts"], after_ready["error"]), (0, 0, ""))
        self.assertNotIn("crop", [call[0] for call in out["calls"]], "the image became ready afterwards; nothing was asked for")
        self.assertEqual(out["parent"]["value"], f"https://images.juniorbay.com/products/{IMAGE}/large.webp")

    def test_when_the_image_is_ready_the_crop_goes_out_and_is_applied(self):
        out = field(["open", "press", "ready"], gated=True)
        self.assertEqual([call[0] for call in out["calls"] if call[0].startswith("crop")], ["crop-wait", "crop"])
        self.assertEqual([name for name, _ in out["emits"]], ["update:modelValue", "update:crop"])
        self.assertEqual((out["trail"][-1]["cropping"], out["trail"][-1]["uploading"]), (False, False))

    def test_once_the_crop_is_asked_for_cancel_does_nothing_as_before(self):
        out = field(["open", "press", "ready", "cancel", "release"], gated=True, held=True)
        sending, cancelled, done = out["trail"][2], out["trail"][3], out["trail"][4]
        self.assertEqual((sending["uploading"], sending["waiting"]), (True, False))
        self.assertEqual((cancelled["cropping"], cancelled["uploading"]), (True, True), "still open, still working")
        self.assertEqual([name for name, _ in out["emits"]], ["update:modelValue", "update:crop"])
        self.assertEqual(done["cropping"], False)

    def test_a_second_press_is_ignored(self):
        out = field(["open", "press", "press", "press", "ready"], gated=True)
        self.assertEqual([call[0] for call in out["calls"] if call[0].startswith("crop")], ["crop-wait", "crop"])
        self.assertEqual(len(out["emits"]), 2)

    def test_a_failure_is_said_in_the_cropper_and_as_a_toast_with_everything_kept(self):
        words = run([])["words"]
        for message in (words["stillProcessing"], words["failed"]):
            with self.subTest(message=message[:30]):
                out = field(["open", "press", "ready"], gated=True, fakes={"crop": [f"throw:{message}"]})
                last = out["trail"][-1]
                self.assertEqual((last["cropping"], last["error"], last["uploading"], last["waiting"]), (True, message, False, False))
                self.assertEqual(out["toasts"], [{"title": "The crop was not applied", "message": message}])
                self.assertEqual((out["emits"], out["parent"]["value"]), ([], f"https://images.juniorbay.com/products/{IMAGE}/large.webp"))

    def test_a_new_upload_that_fails_to_crop_leaves_the_previous_image_and_the_upload_still_chosen(self):
        out = field([["pick", "photo.png"], "press", "ready"], gated=True, fakes={"crop": ["throw:This image could not be processed."]})
        last = out["trail"][-1]
        self.assertEqual((last["cropping"], last["pending"], last["value"]), (True, True, f"https://images.juniorbay.com/products/{IMAGE}/large.webp"))
        self.assertEqual(out["emits"], [])

    def test_the_field_going_away_while_it_waits_means_no_crop_later(self):
        out = field(["open", "press", "leave", "ready"], gated=True)
        self.assertNotIn("crop", [call[0] for call in out["calls"]])
        self.assertEqual((out["emits"], out["toasts"]), ([], []))

    def test_after_a_cancel_the_next_crop_works(self):
        out = field(["open", "press", "cancel", "open", "press", "ready"], gated=True)
        self.assertEqual([call[0] for call in out["calls"] if call[0].startswith("crop")], ["crop-wait", "crop-wait", "crop"])
        self.assertEqual(len(out["emits"]), 2)


class TheWiringTests(unittest.TestCase):
    def test_every_crop_in_the_dashboard_goes_through_the_one_function(self):
        crop = UPLOADS[UPLOADS.index("export async function cropImage("):]
        crop = crop[:crop.index("\n}\n")]
        self.assertIn("const body = await readiness.whenReady(imageId, () => apiRequest(\"/upload/crop\", {", crop)
        self.assertIn("}), { signal, onSubmit });", crop)
        self.assertEqual(UPLOADS.count('"/upload/crop"'), 1)
        for name in ("components", "composables", "stores", "utils"):
            for path in (DASHBOARD / name).rglob("*"):
                if path.suffix in (".vue", ".js"):
                    self.assertNotIn("/upload/crop", path.read_text(encoding="utf-8"), path.name)

    def test_the_order_is_ready_then_still_wanted_then_sent(self):
        body = READINESS[READINESS.index("async function whenReady("):]
        body = body[:body.index("\n  }\n")]
        order = [body.index(part) for part in ("await until(imageId, { signal });", "if (signal?.aborted) throw new CropCancelled();",
                                               "onSubmit?.();", "return send();")]
        self.assertEqual(order, sorted(order))

    def test_showing_an_upload_early_is_as_it_was(self):
        """The upload still resolves on the first rendition that loads; only the crop waits for the end."""
        poll = UPLOADS[UPLOADS.index("async function pollImageUrl(imageId) {"):UPLOADS.index("function imageUrlCandidates(")]
        self.assertIn("for (const url of imageUrlCandidates(body.urls || {}, { allowOriginal: settled })) {", poll)
        self.assertIn("if (probe.ok) return { url, dims: dimsFromStatus(body, probe), imageId };", poll)
        self.assertNotIn("readiness.until", poll)
        self.assertIn("if (settled) readiness.note(imageId);", poll)
        upload = UPLOADS[UPLOADS.index("export async function uploadImage("):UPLOADS.index("const readiness = createReadiness({")]
        self.assertIn("return pollImageUrl(presigned.id);", upload)

    def test_no_fixed_delay_and_no_blind_retry(self):
        crop = UPLOADS[UPLOADS.index("export async function cropImage("):]
        crop = crop[:crop.index("\n}\n")]
        code = "\n".join(line for line in crop.splitlines() if not line.strip().startswith("//"))
        self.assertNotIn("sleep(", code)
        self.assertNotRegex(code, r"\bfor\b|\bwhile\b|retry|setTimeout")
        ask = READINESS[READINESS.index("async function ask("):READINESS.index("// Resolves once the image is complete.")]
        # Every pause is followed by a question, and the loop has exactly three ways out.
        self.assertEqual((ask.count("await sleep(delay);"), ask.count("await status(imageId)")), (1, 1))
        self.assertEqual(ask.count("throw problem("), 3)
        self.assertIn("if (now() + delay > deadline) throw problem(IMAGE_STILL_PROCESSING", ask)

    def test_the_three_surfaces_that_crop_all_let_the_wait_be_cancelled_and_say_why_it_failed(self):
        self.assertIn(':cancellable="state.waiting"', FIELD)
        self.assertIn("onBeforeUnmount(() => field.leave());", FIELD)
        self.assertIn("signal: mine.controller.signal,", FIELD_LOGIC)
        for name, source, cancel in (("hero list", HERO_LIST, "cancelCrop"), ("product wizard", PRODUCT_WIZARD, "cancelProductCrop")):
            with self.subTest(name):
                tag = source[source.index("<ImageCropper"):]
                tag = tag[:tag.index("/>")]
                for binding in (':busy="cropBusy"', ':cancellable="cropWaiting"', ':error="cropError"', f'@cancel="{cancel}"'):
                    self.assertIn(binding, tag)
                self.assertIn("const url = await cropAttempt.run(id, rect, cropBox(rect.ar));", source)
                self.assertNotIn("await cropImage(", source, "not straight to the request: through the attempt")
                self.assertIn("onBeforeUnmount(() => cropAttempt.cancel());", source)
                self.assertIn("if (!cropAttempt.cancel()) return;", source)
                self.assertIn('title: "The crop was not applied", message: cropError.value', source)
                self.assertRegex(source, r"if \(isCancelled\((err|error)\)\) return;")

    def test_the_cropper_lets_a_wait_be_cancelled_and_nothing_else(self):
        self.assertIn("cancellable: { type: Boolean, default: false },", CROPPER)
        self.assertIn('@click.self="(busy && !cancellable) || emit(\'cancel\')"', CROPPER)
        self.assertIn(':disabled="busy && !cancellable" @click="emit(\'cancel\')">Cancel</button>', CROPPER)
        self.assertIn(':disabled="!natural.width || busy" @click="apply">', CROPPER, "applying twice is still impossible")
        self.assertIn('{{ busy ? (cancellable ? "Preparing image…" : "Applying…") : "Use this photo" }}', CROPPER)

    def test_the_image_services_defect_is_written_down_where_the_workaround_is(self):
        self.assertIn("does not say where the original is", READINESS)
        self.assertIn("image\n * service's defect", READINESS)


if __name__ == "__main__":
    unittest.main()
