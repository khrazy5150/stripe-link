"""The crop dialog says when it is working.

Author, 2026-09-17: "when an image is cropped, the button doesn't disable/change while the process is taking
place. This gives the false impression to the user that nothing is happening."

Applying a crop is a round trip to the image service and the DIALOG STAYS OPEN for it. Every caller already
tracked that work for its own buttons -- `uploading` in ImageUploadField, `cropBusy` in the other two -- and
none of them passed it to the dialog, which is the only thing the tenant is looking at while it runs. The
state existed; it just never reached the screen.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1] / "dashboard" / "src" / "components"
CROPPER = (ROOT / "shared" / "ImageCropper.vue").read_text(encoding="utf-8")
# Every surface that opens the cropper, and the in-flight flag it already had.
CALLERS = {
    "shared/ImageUploadField.vue": "state.uploading",
    "shared/MediaListField.vue": "cropBusy",
    "products/ProductWizard.vue": "cropBusy",
}


class DialogTests(unittest.TestCase):
    def test_the_apply_button_disables_and_says_so(self):
        self.assertIn(':disabled="!natural.width || busy"', CROPPER)
        # "Preparing image…" while the parent waits for the image to finish processing, before the crop is
        # asked for (tests/test_crop_readiness.py); "Applying…" once it is.
        self.assertIn('busy ? (cancellable ? "Preparing image…" : "Applying…") : "Use this photo"', CROPPER)

    def test_a_second_click_cannot_upload_the_same_crop_twice(self):
        # Belt and braces with the disabled attribute, which a keyboard submit can still slip past.
        self.assertIn("if (props.busy) return;", CROPPER)

    def test_it_cannot_be_dismissed_mid_flight(self):
        """Cancelling does not abort the request.

        Closing the dialog would leave the tenant looking at the old image while the new one was still being
        written -- the same false impression, one step later.
        """
        # The one exception (2026-12-21): while the parent is only WAITING for the image to be ready, nothing
        # has been sent, so there is something to cancel. `cancellable` is false again once the crop goes out.
        self.assertIn("(busy && !cancellable) || emit('cancel')", CROPPER)
        self.assertIn('class="secondary-action" :disabled="busy && !cancellable"', CROPPER)
        self.assertIn("cancellable: { type: Boolean, default: false },", CROPPER)

    def test_assistive_tech_is_told_as_well(self):
        self.assertIn(':aria-busy="busy"', CROPPER)


# The shared field's flag moved, with the rest of what it does, into composables/imageField.js (§26.34):
# the component passes `state.uploading`, and the composable sets and clears it. Same three guarantees.
FIELD = "shared/ImageUploadField.vue"
FIELD_LOGIC = (ROOT.parent / "composables/imageField.js").read_text(encoding="utf-8")


class CallerTests(unittest.TestCase):
    def test_every_caller_passes_its_flag(self):
        for name, flag in CALLERS.items():
            source = (ROOT / name).read_text(encoding="utf-8")
            self.assertIn("<ImageCropper", source, name)
            self.assertIn(f':busy="{flag}"', source, name)

    def test_and_that_flag_is_a_real_ref_in_that_component(self):
        """A template referencing an undefined name builds clean and renders nothing.

        This dashboard has no linter (plans/TODO.md), so the one thing a test can do cheaply is check that
        what the template reads is actually declared where it is read.
        """
        for name, flag in CALLERS.items():
            setup = (ROOT / name).read_text(encoding="utf-8").rsplit("<script setup>", 1)[-1]
            if name == FIELD:
                self.assertIn("const state = reactive(imageFieldState());", setup, name)
                self.assertRegex(FIELD_LOGIC, r"export function imageFieldState\(\) \{[^}]*\buploading: false,")
                continue
            self.assertRegex(setup, r"\b(?:const|let)\s+" + flag + r"\s*=\s*ref\(", name)

    def test_the_flag_is_held_for_the_whole_round_trip(self):
        # Set before the await and cleared in a finally, or the dialog would flicker rather than wait.
        for name, flag in CALLERS.items():
            if name == FIELD:
                handler = re.search(r"async function apply\(rect\) \{(.+?)\n  \}", FIELD_LOGIC, re.S).group(1)
                self.assertLess(handler.index("state.uploading = true"), handler.index("await deps.crop("), name)
                self.assertIn("state.uploading = false", handler.split("finally", 1)[-1], name)
                self.assertIn("crop: cropImage,", (ROOT / name).read_text(encoding="utf-8"), name)
                continue
            # The other two hold it through one crop attempt (composables/imageReadiness.js): set when the
            # attempt starts, before anything is awaited, and cleared in the attempt's own finally.
            source = (ROOT / name).read_text(encoding="utf-8")
            self.assertIn("onPhase: (phase) => { " + flag + ".value = Boolean(phase);", source, name)
            handler = re.search(r"async function apply\w*\(rect\) \{(.+?)\n\}", source, re.S).group(1)
            self.assertIn("await cropAttempt.run(", handler, name)
            attempt = (ROOT.parent / "composables/imageReadiness.js").read_text(encoding="utf-8")
            run = attempt[attempt.index("  async function run(imageId, rect, box) {"):attempt.index("  function cancel() {")]
            self.assertLess(run.index('onPhase("waiting");'), run.index("await crop("), name)
            self.assertIn('onPhase("");', run.split("finally", 1)[-1], name)

    def test_the_shared_field_refuses_a_second_apply_and_a_cancel_mid_flight(self):
        apply = re.search(r"async function apply\(rect\) \{(.+?)\n  \}", FIELD_LOGIC, re.S).group(1)
        self.assertIn("if (state.uploading) return;", apply)
        # Cancel mid-flight is still refused -- once the crop has been asked for. While the field is only
        # waiting for the image to be ready there is nothing in flight, and Cancel abandons the wait.
        cancel = re.search(r"function cancel\(\) \{(.+?)\n  \}", FIELD_LOGIC, re.S).group(1)
        self.assertIn("if (!abandon()) return;", cancel)
        abandon = re.search(r"function abandon\(\) \{(.+?)\n  \}", FIELD_LOGIC, re.S).group(1)
        self.assertIn("if (!state.waiting) return false;", abandon)


if __name__ == "__main__":
    unittest.main()
