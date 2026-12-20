"""The shared image control: confirm-first uploads, re-cropping from the original, failures said where the
tenant is looking (plans/WEBINAR_SALES.md §26.33 the finding, §26.34 the correction).

The finding (author, signed-in P5 acceptance, 2026-12-20): Crop on a webinar's existing cover said "This
image was added before cropping existed"; the message sat behind the cropping dialog; "Use this photo"
appeared to do nothing. The original was never missing: its id is in the stored URL and no screen read it.

The logic is composables/imageField.js and utils/imageAsset.js, run in Node against fakes by
tests/image_field_harness.mjs. The component and the cropper are pinned by their source.
"""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / "dashboard/src"
NODE = shutil.which("node")
FIELD = (DASHBOARD / "components/shared/ImageUploadField.vue").read_text(encoding="utf-8")
CROPPER = (DASHBOARD / "components/shared/ImageCropper.vue").read_text(encoding="utf-8")
TOASTS = (DASHBOARD / "components/ToastHost.vue").read_text(encoding="utf-8")
UPLOADS = (DASHBOARD / "api/uploads.js").read_text(encoding="utf-8")
DETAILS = (DASHBOARD / "components/events/builder/StepDetails.vue").read_text(encoding="utf-8")

# The author's cover as it is stored on DEV: a baked 4:3 crop, in the folder named after its upload.
COVER = "https://images.juniorbay.com/products/0cTApNAsa2a/custom_1600x1200_445f60c076.webp"
ORIGINAL = "https://images.juniorbay.com/products/0cTApNAsa2a/large.webp"
RECT = {"x": 0, "y": 0.1, "w": 1, "h": 0.5625, "ar": 1.77778}
STATUS = {"id": "0cTApNAsa2a", "status": "complete", "baseKey": "products/0cTApNAsa2a/",
          "urls": {"original": "https://images.juniorbay.com/products/0cTApNAsa2a/original.png",
                   "large": {"webp": ORIGINAL}, "small": {"webp": ORIGINAL.replace("large", "small")}}}


def run(payload):
    done = subprocess.run([NODE, str(ROOT / "tests/image_field_harness.mjs")], input=json.dumps(payload),
                          capture_output=True, text=True, check=False, cwd=ROOT)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def field(steps, *, value=COVER, crop=None, bake=True, **fakes):
    return run({"value": value, "crop": crop, "bake": bake, "steps": steps, "fakes": fakes})


@unittest.skipUnless(NODE, "node is not installed")
class TheIdIsInTheAddressTests(unittest.TestCase):
    def test_every_file_the_service_makes_names_its_upload(self):
        urls = [COVER, ORIGINAL, "https://images.juniorbay.net/offers/0cT9cRMhsMi/original.png",
                "https://images.juniorbay.com/products/0cSYQF4Cs6q/thumb.avif?v=2"]
        self.assertEqual(run({"ids": urls})["ids"], ["0cTApNAsa2a", "0cTApNAsa2a", "0cT9cRMhsMi", "0cSYQF4Cs6q"])

    def test_an_address_that_is_not_ours_names_nothing(self):
        urls = ["https://example.com/products/0cTApNAsa2a/large.webp",          # somebody else's host
                "https://images.juniorbay.com/products/0cTApNAsa2a/my-photo.jpg",  # not a file the service names
                "https://images.juniorbay.com/products/short/large.webp",        # not an id
                "https://images.juniorbay.com/large.webp", "not a url", ""]
        self.assertEqual(run({"ids": urls})["ids"], [""] * len(urls))

    def test_the_services_record_is_believed_only_for_the_same_folder(self):
        self.assertEqual(run({"url": COVER, "status": STATUS})["asset"], {"id": "0cTApNAsa2a", "originalUrl": ORIGINAL})
        elsewhere = dict(STATUS, baseKey="offers/0cTApNAsa2a/")
        self.assertIsNone(run({"url": COVER, "status": elsewhere})["asset"])
        self.assertIsNone(run({"url": COVER, "status": dict(STATUS, status="processing")})["asset"])
        self.assertIsNone(run({"url": COVER, "status": dict(STATUS, urls={})})["asset"])

    def test_the_cropper_is_shown_the_largest_rendition(self):
        only_original = dict(STATUS, urls={"original": STATUS["urls"]["original"]})
        self.assertEqual(run({"url": COVER, "status": only_original})["asset"]["originalUrl"], STATUS["urls"]["original"])


@unittest.skipUnless(NODE, "node is not installed")
class AStoredImageIsCroppedFromItsOriginalTests(unittest.TestCase):
    """The reported case: a webinar reopened, nothing known about its cover but the URL."""

    def test_crop_is_offered_for_a_stored_cover_with_no_id_kept(self):
        self.assertTrue(field([])["croppable"])

    def test_opening_finds_the_original_and_shows_it_whole(self):
        out = field(["open"])
        self.assertEqual(out["calls"], [["recover", COVER]])
        self.assertTrue(out["state"]["cropping"])
        self.assertEqual(out["trail"][0]["source"], ORIGINAL)
        self.assertEqual(out["state"]["error"], "")
        self.assertEqual(out["emits"], [])

    def test_the_crop_is_made_from_the_original_id_and_stored(self):
        out = field(["open", "apply"])
        crop = [call for call in out["calls"] if call[0] == "crop"]
        self.assertEqual(crop[0][1], "0cTApNAsa2a")
        self.assertEqual(crop[0][3], {"width": 1600, "height": 900})
        new = "https://images.juniorbay.com/products/0cTApNAsa2a/custom_1600x900_abc123.webp"
        self.assertEqual(out["emits"][0], ["update:modelValue", new])
        self.assertEqual(out["emits"][1], ["update:crop", dict(RECT, image_id="0cTApNAsa2a", original_url=ORIGINAL)])
        self.assertFalse(out["state"]["cropping"])

    def test_cropping_again_and_again_always_reads_the_same_original(self):
        out = field(["open", "apply", "open", "apply", "open", "apply"])
        ids = [call[1] for call in out["calls"] if call[0] == "crop"]
        self.assertEqual(ids, ["0cTApNAsa2a"] * 3)
        # The cropper shows the ORIGINAL each time, never the previous crop.
        self.assertEqual({row["source"] for row in out["trail"] if row["action"] == "open"}, {ORIGINAL})
        # Asked once: after that the field knows.
        self.assertEqual(len([call for call in out["calls"] if call[0] == "recover"]), 1)

    def test_a_remounted_field_recrops_its_own_crop(self):
        # A step change destroys the field. The new one has only the baked URL -- which still names the upload.
        baked = "https://images.juniorbay.com/products/0cTApNAsa2a/custom_1600x900_abc123.webp"
        out = field(["open", "apply"], value=baked)
        self.assertEqual([call[1] for call in out["calls"] if call[0] == "crop"], ["0cTApNAsa2a"])

    def test_a_crop_record_from_the_parent_needs_no_lookup(self):
        out = field(["open"], crop=dict(RECT, image_id="0cTApNAsa2a", original_url=ORIGINAL))
        self.assertEqual(out["calls"], [])
        self.assertEqual(out["trail"][0]["source"], ORIGINAL)

    def test_an_id_learned_for_one_image_is_not_used_for_another(self):
        other = "https://images.juniorbay.com/products/0cKzKCMg0KO/custom_1600x1000_8d7dd589a4.webp"
        out = field(["open", "cancel", ["swap", other], "open", "apply"])
        self.assertEqual([call[1] for call in out["calls"] if call[0] == "crop"], ["0cKzKCMg0KO"])


@unittest.skipUnless(NODE, "node is not installed")
class TheOriginalIsGenuinelyUnavailableTests(unittest.TestCase):
    def test_a_pasted_address_is_not_offered_crop_at_all(self):
        out = field([], value="https://example.com/photo.jpg")
        self.assertFalse(out["croppable"])
        self.assertIn("v-if=\"modelValue && croppable\"", FIELD)
        self.assertIn("This image was not uploaded here, so it cannot be cropped. Upload the image to crop it.", FIELD)

    def test_a_deleted_original_is_said_accurately_and_nothing_opens(self):
        out = field(["open"], recover=[None])
        words = out["words"]["ORIGINAL_UNAVAILABLE"]
        self.assertEqual(words, "The original of this image is not available, so it cannot be cropped again. "
                                "Upload the image again to crop it.")
        self.assertEqual(out["state"]["error"], words)
        self.assertFalse(out["state"]["cropping"])
        self.assertEqual(out["toasts"], [{"title": "This image cannot be cropped", "message": words}])
        self.assertEqual(out["emits"], [])

    def test_not_being_able_to_ask_is_not_reported_as_gone(self):
        out = field(["open"], recover=["throw:Failed to fetch"])
        self.assertEqual(out["state"]["error"], out["words"]["ORIGINAL_UNCHECKED"])
        self.assertNotIn("Upload the image again", out["state"]["error"])
        self.assertIn("Nothing was changed", out["state"]["error"])

    def test_the_old_untrue_message_is_gone(self):
        for source in (FIELD, UPLOADS, CROPPER):
            self.assertNotIn("throw new Error(\"This image was added before cropping existed", source)
        self.assertIn("if (!imageId) throw new Error(ORIGINAL_UNAVAILABLE);", UPLOADS)

    def test_a_missing_upload_is_null_and_a_failed_request_throws(self):
        self.assertIn("if (err?.status === 404) return null;\n    throw err;", UPLOADS)


@unittest.skipUnless(NODE, "node is not installed")
class NothingIsStoredUntilUseThisPhotoTests(unittest.TestCase):
    def test_picking_a_file_changes_nothing_stored(self):
        out = field([["pick", "new.png"]])
        self.assertEqual(out["emits"], [])
        self.assertEqual(out["parent"], {"value": COVER, "crop": None})
        self.assertTrue(out["state"]["cropping"])
        # The cropper shows the NEW upload.
        self.assertEqual(out["trail"][0]["source"], "https://images.juniorbay.com/products/0cNEWupload1/small.webp")

    def test_cancel_after_a_new_upload_keeps_the_previous_image_and_crop(self):
        kept = dict(RECT, image_id="0cTApNAsa2a", original_url=ORIGINAL)
        out = field([["pick", "new.png"], "cancel"], crop=kept)
        self.assertEqual(out["emits"], [])
        self.assertEqual(out["parent"], {"value": COVER, "crop": kept})
        self.assertFalse(out["state"]["cropping"])
        self.assertIsNone(out["state"]["pending"])

    def test_use_this_photo_stores_the_new_image_cropped_from_its_own_original(self):
        out = field([["pick", "new.png"], "apply"])
        self.assertEqual([call[1] for call in out["calls"] if call[0] == "crop"], ["0cNEWupload1"])
        self.assertEqual(out["emits"][0][0], "update:modelValue")
        self.assertIn("/0cNEWupload1/custom_1600x900_", out["emits"][0][1])
        self.assertEqual(out["emits"][1][1]["image_id"], "0cNEWupload1")
        self.assertEqual(len(out["emits"]), 2)

    def test_after_a_cancelled_upload_crop_still_means_the_stored_image(self):
        out = field([["pick", "new.png"], "cancel", "open", "apply"])
        self.assertEqual([call[1] for call in out["calls"] if call[0] == "crop"], ["0cTApNAsa2a"])

    def test_a_failed_upload_changes_nothing_and_opens_nothing(self):
        out = field([["pick", "new.png"]], upload=["throw:Use an image file up to 10MB."])
        self.assertEqual(out["emits"], [])
        self.assertFalse(out["state"]["cropping"])
        self.assertEqual(out["state"]["error"], "Use an image file up to 10MB.")
        self.assertEqual(out["toasts"], [{"title": "The image was not uploaded", "message": "Use an image file up to 10MB."}])

    def test_a_failed_crop_changes_nothing_and_keeps_the_cropper_open(self):
        kept = dict(RECT, image_id="0cTApNAsa2a", original_url=ORIGINAL)
        out = run({"value": COVER, "crop": kept, "steps": ["open", "apply"],
                   "fakes": {"crop": ["throw:HTTP Error 504: Gateway Timeout"]}})
        self.assertEqual(out["emits"], [])
        self.assertEqual(out["parent"], {"value": COVER, "crop": kept})
        self.assertTrue(out["state"]["cropping"])
        self.assertEqual(out["state"]["error"], "HTTP Error 504: Gateway Timeout")
        self.assertEqual(out["toasts"], [{"title": "The crop was not applied", "message": "HTTP Error 504: Gateway Timeout"}])

    def test_a_failed_crop_of_a_new_upload_keeps_the_upload_for_the_retry(self):
        out = run({"value": COVER, "steps": [["pick", "new.png"], "apply", "apply"],
                   "fakes": {"crop": ["throw:timed out"]}})
        self.assertEqual(len([call for call in out["calls"] if call[0] == "upload"]), 1)
        self.assertEqual([call[1] for call in out["calls"] if call[0] == "crop"], ["0cNEWupload1"] * 2)
        self.assertEqual(len(out["emits"]), 2)
        self.assertEqual(out["state"]["error"], "")

    def test_a_placement_crop_is_confirm_first_too(self):
        out = field([["pick", "new.png"], "cancel"], bake=False)
        self.assertEqual(out["emits"], [])
        out = field([["pick", "new.png"], "apply"], bake=False)
        self.assertEqual([name for name, _ in out["emits"]], ["update:modelValue", "update:crop"])
        self.assertEqual(out["emits"][1][1], RECT)
        self.assertEqual([call for call in out["calls"] if call[0] == "crop"], [])

    def test_the_first_image_of_an_empty_field_is_confirm_first_as_well(self):
        out = field([["pick", "new.png"], "cancel"], value="")
        self.assertEqual(out["parent"], {"value": "", "crop": None})


@unittest.skipUnless(NODE, "node is not installed")
class AMessageDoesNotOutliveItsCauseTests(unittest.TestCase):
    def fail_then(self, *steps):
        return run({"value": COVER, "steps": ["open", "apply", *steps], "fakes": {"crop": ["throw:timed out"]}})

    def test_retrying_withdraws_it(self):
        out = self.fail_then("apply")
        self.assertEqual([row["error"] for row in out["trail"]], ["", "timed out", ""])

    def test_cancelling_withdraws_it(self):
        self.assertEqual(self.fail_then("cancel")["state"]["error"], "")

    def test_opening_the_cropper_again_withdraws_it(self):
        out = run({"value": COVER, "steps": ["open", "open"], "fakes": {"recover": [None]}})
        self.assertEqual([row["error"] != "" for row in out["trail"]], [True, False])

    def test_choosing_another_file_withdraws_it(self):
        out = run({"value": COVER, "steps": ["open", ["pick", "new.png"]], "fakes": {"recover": [None]}})
        self.assertEqual(out["state"]["error"], "")

    def test_one_failure_is_one_toast(self):
        self.assertEqual(len(self.fail_then()["toasts"]), 1)


class WhereTheMessageIsDrawnTests(unittest.TestCase):
    def test_the_cropper_draws_the_message_inside_its_own_panel(self):
        self.assertIn("error: { type: String, default: \"\" },", CROPPER)
        panel = CROPPER.split('<div class="cropper-panel">')[1]
        self.assertIn('<p v-if="error" class="field-error cropper-error" role="alert">{{ error }}</p>', panel)

    def test_the_field_hands_its_message_to_the_cropper(self):
        self.assertIn(':error="state.error"', FIELD)
        self.assertIn('@apply="field.apply"', FIELD)
        self.assertIn('@cancel="field.cancel"', FIELD)

    def test_the_field_does_not_draw_it_behind_an_open_cropper(self):
        self.assertIn('<p v-if="state.error && !state.cropping" class="field-error" role="alert">', FIELD)

    def test_failures_go_to_the_existing_toast_store(self):
        self.assertIn('import { useToastsStore } from "../../stores/toasts";', FIELD)
        self.assertIn('toasts.push({ severity: "error", title, message })', FIELD)

    def test_toasts_are_above_every_dialog(self):
        import re
        layer = int(re.search(r"\.toast-host \{[^}]*?z-index: (\d+);", TOASTS, re.S).group(1))
        others = []
        for path in DASHBOARD.rglob("*"):
            if path.suffix in (".vue", ".css") and path.name != "ToastHost.vue":
                others += [int(n) for n in re.findall(r"z-index:\s*(\d+)", path.read_text(encoding="utf-8"))]
        self.assertGreater(layer, max(others))

    def test_the_cropper_opens_on_what_the_field_says_not_on_the_stored_image(self):
        # An empty field's first upload has no stored image; the cropper still has to open for it.
        self.assertIn('v-if="state.cropping && cropSource"', FIELD)
        # A new upload is framed fresh, not with the previous image's rectangle.
        self.assertIn(':crop="state.pending ? null : crop"', FIELD)

    def test_a_baked_image_is_shown_in_its_own_shape(self):
        self.assertIn('if (props.bake) return { width: "100%", height: "auto" };', FIELD)
        self.assertIn(""":style="bake ? {} : { aspectRatio: String(previewRatio) }">""", FIELD)

    def test_the_field_uses_no_native_dialog(self):
        for word in ("alert(", "confirm(", "prompt("):
            self.assertNotIn("window." + word, FIELD)


class TheWebinarBuilderUsesTheSharedFieldTests(unittest.TestCase):
    def test_the_cover_is_the_shared_field_with_its_crop_bound(self):
        self.assertIn('<ImageUploadField v-model="state.answers.cover_image" :crop="crop"', DETAILS)
        self.assertIn('@update:crop="(rect) => (crop = rect)"', DETAILS)

    def test_the_builder_has_no_cropping_code_of_its_own(self):
        self.assertNotIn("cropImage", DETAILS)
        self.assertNotIn("recoverImageAsset", DETAILS)


if __name__ == "__main__":
    unittest.main()
