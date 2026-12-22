"""The crop dialog fits the window in both directions, and the crop does not depend on how large it is drawn.

Author, 2026-12-21 (plans/WEBINAR_SALES.md §26.81): cropping a portrait photograph as "Original", the picture
was taller than the window and the zoom, Cancel and "Use this photo" were below the fold. The frame was sized
by the window's WIDTH alone -- 420 wide and as tall as the shape made it, 630 for a 2:3 portrait.

Two sizes are now kept apart (dashboard/src/composables/cropFrame.js): the REFERENCE frame the crop is worked
out on, always 420 wide, and the size that frame is DRAWN at, which is what the window leaves room for. So
these tests are of two kinds: the drawn frame always fits, and the crop never changes with it.
"""
import json
import pathlib
import re
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
DASHBOARD = ROOT / "dashboard" / "src"
CROPPER = (DASHBOARD / "components/shared/ImageCropper.vue").read_text(encoding="utf-8")
FRAMES = (DASHBOARD / "composables/cropFrame.js").read_text(encoding="utf-8")
UPLOADS = (DASHBOARD / "api/uploads.js").read_text(encoding="utf-8")
RATIOS = json.loads((ROOT / "src/stripe_link/image_ratios.json").read_text(encoding="utf-8"))

# Shapes: the catalogue's own, the walkthrough's portrait (1066 x 1600), and far beyond anything offered.
SHAPES = {"16:9": 16 / 9, "4:3": 4 / 3, "1:1": 1, "4:5": 0.8, "the walkthrough's portrait": 0.66625, "9:16": 9 / 16,
          "a banner, 4:1": 4, "a ribbon, 10:1": 10, "a strip, 1:4": 0.25, "a sliver, 1:10": 0.1}
# Windows: (width, height) of the visible area. The chrome is what the title, shapes, zoom and buttons take.
WINDOWS = {"a large desktop": (1920, 1080), "a laptop": (1440, 800), "a short desktop window": (1280, 600),
           "a very short window": (1024, 480), "a phone": (390, 844), "a small phone": (320, 568),
           "a phone on its side": (844, 390), "a tablet": (768, 1024)}
CHROME = 262           # measured in the dashboard: title, four shapes, zoom, buttons, the panel's padding
EDGES = 20             # the backdrop's own padding, top and bottom (1rem each; the dashboard's rem is 10px)
PHOTO = {"width": 4000, "height": 3000}
TALL_PHOTO = {"width": 3000, "height": 4000}


def run(cases):
    done = subprocess.run([NODE, str(ROOT / "tests/crop_frame_harness.mjs")], input=json.dumps({"cases": cases}),
                          capture_output=True, text=True, check=False, cwd=ROOT)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def room(window, chrome=CHROME):
    width, height = WINDOWS[window] if isinstance(window, str) else window
    return {"roomWidth": width, "roomHeight": height - EDGES, "chromeHeight": chrome}


@unittest.skipUnless(NODE, "node is not installed")
class TheFrameFitsTheWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys = [(shape, window) for shape in SHAPES for window in WINDOWS]
        cls.out = dict(zip(cls.keys, run([{"ratio": SHAPES[shape], "room": room(window)} for shape, window in cls.keys])))

    def test_the_whole_dialog_fits_every_window_that_can_hold_it(self):
        """Frame + everything else <= the room, down; frame + the sides <= the room, across. The only
        exception is a window too small for a usable frame at all, which scrolls as it always could."""
        for (shape, window), got in self.out.items():
            with self.subTest(shape=shape, window=window):
                width, height = WINDOWS[window]
                drawn = got["drawn"]
                at_the_floor = min(drawn["width"], drawn["height"]) <= 96 and drawn["factor"] < 1
                if not at_the_floor:
                    self.assertLessEqual(drawn["height"] + CHROME, height - EDGES + 1, "the buttons are on screen")
                self.assertLessEqual(drawn["width"] + 96, width + 1, "never wider than the window, floor or not")
                # The height never shrinks it below a usable size. (What the WIDTH allows is what it always
                # was: a 10:1 ribbon is 42 tall at full size and less on a phone, before and after.)
                by_width = drawn["width"] >= min(420, width - 96) - 1
                self.assertTrue(min(drawn["width"], drawn["height"]) >= 95 or by_width, drawn)
                self.assertLessEqual(drawn["width"], 420)

    def test_the_reported_case_a_portrait_in_a_laptop_window(self):
        got = self.out[("the walkthrough's portrait", "a laptop")]
        self.assertEqual(got["frame"], {"width": 420, "height": 630})       # what it was drawn at before: 630 + 262 > 780
        self.assertLessEqual(got["drawn"]["height"] + CHROME, 780)
        self.assertLess(got["drawn"]["height"], 630)

    def test_the_drawn_frame_keeps_the_shape(self):
        for (shape, window), got in self.out.items():
            with self.subTest(shape=shape, window=window):
                drawn = got["drawn"]
                self.assertAlmostEqual(drawn["width"] / drawn["height"], got["frame"]["width"] / got["frame"]["height"],
                                       delta=0.03 * max(1, SHAPES[shape], 1 / SHAPES[shape]))

    def test_where_there_was_room_before_nothing_is_drawn_differently(self):
        """A landscape or square shape in an ordinary desktop window is the 420-wide frame it always was."""
        for shape in ("16:9", "4:3", "1:1", "a banner, 4:1"):
            for window in ("a large desktop", "a laptop"):
                with self.subTest(shape=shape, window=window):
                    got = self.out[(shape, window)]
                    self.assertEqual((got["drawn"]["width"], got["drawn"]["height"], got["drawn"]["factor"]),
                                     (420, round(420 / SHAPES[shape]), 1))

    def test_a_phone_is_as_wide_as_it_was(self):
        for window in ("a phone", "a small phone"):
            with self.subTest(window=window):
                self.assertEqual(self.out[("16:9", window)]["drawn"]["width"], WINDOWS[window][0] - 96)

    def test_more_in_the_dialog_means_a_smaller_frame_not_hidden_buttons(self):
        """A refusal's line, or shapes that wrap onto a second row, take room the frame gives up."""
        plain, more = run([{"ratio": 0.8, "room": room("a short desktop window")},
                           {"ratio": 0.8, "room": room("a short desktop window", CHROME + 48)}])
        self.assertEqual(plain["drawn"]["height"] - more["drawn"]["height"], 48)

    def test_with_nothing_measured_yet_it_is_the_reference_frame(self):
        (got,) = run([{"ratio": 16 / 9, "room": {}}])
        self.assertEqual((got["drawn"]["width"], got["drawn"]["factor"]), (420, 1))


@unittest.skipUnless(NODE, "node is not installed")
class TheCropDoesNotDependOnTheWindowTests(unittest.TestCase):
    """The same framing -- shape, zoom, place -- in every window, and through a resize."""

    FRAMINGS = [{"zoom": 0, "at": {"x": 0.5, "y": 0.5}}, {"zoom": 0.4, "at": {"x": 0.2, "y": 0.9}},
                {"zoom": 1, "at": {"x": 1, "y": 0}}, {"zoom": 0.73, "at": {"x": 0, "y": 1}}]

    def test_the_rect_and_the_shape_are_the_same_in_every_window(self):
        for shape, ratio in SHAPES.items():
            for photo in (PHOTO, TALL_PHOTO):
                for framing in self.FRAMINGS:
                    with self.subTest(shape=shape, photo=photo["width"], **framing):
                        got = run([{"ratio": ratio, "natural": photo, "room": room(window), **framing} for window in WINDOWS])
                        rects = {json.dumps(one["rect"], sort_keys=True) for one in got}
                        self.assertEqual(len(rects), 1, rects)
                        self.assertEqual({(one["least"], one["most"]) for one in got}.__len__(), 1, "the zoom's range too")

    def test_what_is_drawn_is_the_same_picture_only_smaller(self):
        """In a short window the image and its position shrink by exactly the frame's factor."""
        framing = {"ratio": 0.66625, "natural": TALL_PHOTO, "zoom": 0.4, "at": {"x": 0.3, "y": 0.6}}
        large, small = run([{**framing, "room": room("a large desktop")}, {**framing, "room": room("a short desktop window")}])
        factor = small["drawn"]["factor"] / large["drawn"]["factor"]
        self.assertLess(factor, 1)
        for key in ("width", "height", "x", "y"):
            self.assertAlmostEqual(small["image"][key], large["image"][key] * factor, places=6)
        self.assertEqual(small["rect"], large["rect"])

    def test_resizing_while_it_is_open_changes_nothing_that_is_stored(self):
        """Opened large, dragged, shrunk, dragged back the same distance ON SCREEN scaled: one crop."""
        base = {"ratio": 0.8, "natural": PHOTO, "zoom": 0.5, "at": {"x": 0.5, "y": 0.5}}
        sizes = [(1920, 1080), (1280, 600), (700, 500), (390, 844), (1920, 1080)]
        got = run([{**base, "room": room(size)} for size in sizes])
        self.assertEqual(len({json.dumps(one["rect"], sort_keys=True) for one in got}), 1)
        self.assertGreater(len({one["drawn"]["height"] for one in got}), 2, "it really was drawn at different sizes")

    def test_a_drag_moves_the_crop_by_what_the_finger_covered_of_the_picture(self):
        """A quarter of the drawn frame's width is a quarter of the frame, whatever size it is drawn at."""
        base = {"ratio": 1, "natural": PHOTO, "zoom": 0, "at": {"x": 0, "y": 0}}
        got = run([{**base, "room": room(window)} for window in ("a large desktop", "a very short window")])
        moved = run([{**base, "room": room(window), "drag": {"x": -one["drawn"]["width"] / 4, "y": 0}}
                     for window, one in zip(("a large desktop", "a very short window"), got)])
        self.assertNotEqual(got[0]["drawn"]["width"], got[1]["drawn"]["width"])
        # Within the rounding of the drawn frame to whole pixels.
        self.assertAlmostEqual(moved[0]["rect"]["x"], moved[1]["rect"]["x"], delta=0.002)
        self.assertAlmostEqual(moved[0]["rect"]["x"] - got[0]["rect"]["x"], moved[0]["rect"]["w"] / 4, delta=0.002)
        self.assertGreater(moved[0]["rect"]["x"], 0.15)

    def test_a_stored_crop_reopens_as_itself_in_every_window(self):
        stored = {"x": 0.21, "y": 0.1, "w": 0.45, "h": 0.6, "ar": 1}
        got = run([{"ratio": 1, "natural": PHOTO, "crop": stored, "room": room(window)} for window in WINDOWS])
        for one in got:
            self.assertEqual((one["rect"]["x"], one["rect"]["y"], one["rect"]["w"], one["rect"]["h"]), (0.21, 0.1, 0.45, 0.6))

    def test_what_the_desktop_cropper_produced_before_it_still_produces(self):
        """The arithmetic the component had inline, at the 420 frame it had on a desktop, by hand."""
        (got,) = run([{"ratio": 4 / 3, "natural": PHOTO, "zoom": 0, "room": room("a large desktop")},])
        self.assertEqual(got["rect"], {"x": 0, "y": 0, "w": 1, "h": 1, "ar": 1.33333})
        (wide,) = run([{"ratio": 16 / 9, "natural": PHOTO, "zoom": 0, "room": room("a large desktop")}])
        # 4000 x 3000 covering 420 x 236: scale 0.105, 315 tall, centred -> y = 39.5/315, h = 236/315
        self.assertEqual(wide["rect"], {"x": 0, "y": 0.1254, "w": 1, "h": 0.74921, "ar": 1.77778})

    def test_zoom_never_goes_past_native_resolution_and_a_small_image_still_covers(self):
        big, small = run([{"ratio": 1, "natural": PHOTO}, {"ratio": 1, "natural": {"width": 200, "height": 300}}])
        self.assertEqual(big["most"], 1)
        self.assertEqual((small["least"], small["most"]), (2.1, 2.1))

    def test_the_output_size_comes_from_the_shape_alone(self):
        box = UPLOADS[UPLOADS.index("export function cropBox(aspectRatio, longEdge = 1600) {"):]
        box = box[:box.index("\n}\n")]
        self.assertNotIn("window", box)
        self.assertNotIn("frame", box.lower())
        self.assertNotIn("drawn", FRAMES[FRAMES.index("export function cropRect("):])


class TheDialogTests(unittest.TestCase):
    """The component: one place turns the reference frame into pixels, and nothing else knows the window."""

    def script(self):
        return CROPPER[:CROPPER.index("</script>")]

    def test_the_window_no_longer_sizes_the_crop(self):
        self.assertNotIn("frameWidth = ref(", CROPPER)
        self.assertIn("const frame = computed(() => referenceFrame(activeRatio.value));", CROPPER)
        self.assertIn("const drawn = computed(() => drawnFrame(activeRatio.value, room.value));", CROPPER)

    def test_only_the_drawing_and_the_pointer_use_the_drawn_size(self):
        uses = [line.strip() for line in self.script().splitlines() if "drawn.value" in line]
        self.assertEqual(len(uses), 7, uses)
        allowed = ("dragStart = {", "offset.value = clampOffset({ x: event.clientX / drawn.value.factor", "y: event.clientY / drawn.value.factor",
                   "width: `${", "height: `${", "transform: `translate(", "const frameStyle")
        for line in uses:
            self.assertTrue(line.startswith(allowed), line)
        apply = self.script()[self.script().index("function apply() {"):]
        self.assertNotIn("drawn.value", apply)
        self.assertNotIn("room.value", apply)
        self.assertIn('emit("apply", cropRect({ scale: scale.value, offset: offset.value }, natural.value, frame.value, activeRatio.value));', apply)

    def test_it_is_measured_when_the_window_or_the_dialogs_contents_change(self):
        script = self.script()
        self.assertIn('window.addEventListener("resize", measure);', script)
        self.assertIn('window.removeEventListener("resize", measure);', script)
        self.assertIn("const chromeHeight = panel.scrollHeight - frame.offsetHeight;", script)
        self.assertIn("watch([activeRatio, () => props.error, () => props.busy, loadFailed, () => natural.value.width, () => options.value.length],", script)

    def test_the_controls_are_outside_the_frame_and_in_the_panel(self):
        template = CROPPER[CROPPER.index("<template>"):CROPPER.index("<style scoped>")]
        frame_at = template.index('class="cropper-frame"')
        self.assertLess(template.index('class="cropper-ratios"'), frame_at)
        for below in ('class="cropper-zoom"', 'class="cropper-actions"', "Use this photo", ">Cancel</button>"):
            self.assertGreater(template.index(below), frame_at, below)
        self.assertIn(':style="frameStyle"', template)
        # The last resort for a window too small for any usable frame: the panel scrolls, as it always did.
        self.assertRegex(CROPPER, r"\.cropper-panel \{[^}]*max-height: 100%; overflow: auto;")

    def test_no_surface_gets_a_cropper_of_its_own(self):
        """One component, told nothing about who opened it: no webinar, product or page in it or its maths."""
        for source in (CROPPER, FRAMES):
            self.assertIsNone(re.search(r"\b(webinars?|products?|landing pages?)\b", source.split("<style scoped>")[0], re.I))
        props = CROPPER[CROPPER.index("const props = defineProps({"):CROPPER.index('const emit = defineEmits(["apply", "cancel"]);')]
        self.assertEqual(re.findall(r"^  (\w+): \{", props, re.M), ["src", "ratios", "crop", "shape", "title", "busy", "cancellable", "error"])

    def test_every_surface_that_opens_it_passes_what_it_passed_before(self):
        callers = {"shared/ImageUploadField.vue": 1, "shared/MediaListField.vue": 1, "products/ProductWizard.vue": 1}
        for name, count in callers.items():
            source = (DASHBOARD / "components" / name).read_text(encoding="utf-8")
            self.assertEqual(source.count("<ImageCropper"), count, name)
            tag = source[source.index("<ImageCropper"):]
            tag = tag[:tag.index("/>")]
            self.assertEqual(set(re.findall(r"[:@]([\w-]+)=", tag)) - {"src", "ratios", "crop", "shape", "title", "busy", "cancellable", "error", "apply", "cancel"},
                             set(), name)

    def test_every_shape_in_the_catalogue_is_one_the_frame_handles(self):
        shapes = set()

        def collect(value):
            if isinstance(value, dict):
                for inner in value.values():
                    collect(inner)
            elif isinstance(value, list):
                for inner in value:
                    collect(inner)
            elif isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
                shapes.add(value)
        collect(RATIOS)
        self.assertTrue(shapes)
        if NODE:
            for one in run([{"ratio": shape, "room": room("a very short window")} for shape in sorted(shapes)]):
                self.assertTrue(min(one["drawn"]["width"], one["drawn"]["height"]) >= 95 or one["drawn"]["factor"] == 1, one)
                self.assertLessEqual(one["drawn"]["width"], 420)


if __name__ == "__main__":
    unittest.main()
