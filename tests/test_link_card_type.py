"""Link cards: words that can be read, and no jump when the picture arrives (plans/WEBINAR_SALES.md §26.113).

Two corrections to the element, both in `runtime/html.py`:

* THE TYPE. The note was 9.5px (`.95rem` on pages where 1rem is 10px). It is 14px with room between its
  lines; a title is 16px in an upright card and 18px in a card lying flat. The note's ink is the card's own
  second-line ink, measured here against the card's ground for every preset.
* THE PICTURE'S ROOM. A card lying flat shows its picture whole, and used to be empty until the file
  loaded. Where the picture's size is recorded the box is now reserved from its own proportion.

The layout tests draw a REAL page (`render_page`, its own stylesheet) in headless Chrome, served by a local
server that sends every picture LATE, so the page is measured once before any picture has arrived and again
after all have. Phone widths are drawn in a frame of that width (see tests/test_link_card_layout.py).
"""
import http.server
import json
import os
import pathlib
import re
import shutil
import subprocess
import threading
import time
import unittest

from stripe_link.domain.section_theme import contrast_ratio
from stripe_link.runtime import html as html_module
from stripe_link.runtime.html import UNIVERSAL_BUNDLE_THEME_PRESETS, render_link_cards, render_page, theme_tokens

CHROME = next((path for path in (
    os.environ.get("CHROME_BIN", ""), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    shutil.which("google-chrome") or "", shutil.which("chromium") or "", shutil.which("chromium-browser") or "",
) if path and pathlib.Path(path).exists()), "")

SHAPES = {"portrait": (1066, 1600), "landscape": (1600, 900), "square": (800, 800),
          "tall": (300, 2400), "wide": (2400, 300), "small": (120, 90)}
LONG_TITLE = "A title long enough to need more than two whole lines of any ordinary card at any width at all, and then some"
LONG_NOTE = ("A description that goes on for a good deal longer than three lines of any card could ever hold, "
             "so that the clamp has something to cut and the card has something to prove about its own edges. ") * 2
DELAY = 0.7          # seconds every picture is held back
ORIGIN = "http://127.0.0.1:{port}"


def rendition(shape):
    """One of OUR renditions: `<base>/small.webp`. Drawn at the slot's width whatever the file's."""
    return f"{ORIGIN}/img/{shape}/small.webp"


def plain(shape):
    """Any other address: a picture with its own size."""
    return f"{ORIGIN}/pic/{shape}.svg"


def one(index, image=None, note="A line about where this goes and why you would go there.", title=None):
    item = {"url": f"https://github.com/acme/{index}", "label": title or f"Card {index}"}
    if image:
        item["image"] = image
    if note:
        item["description"] = note
    return item


def sections():
    found = [{"id": f"n{count}", "type": "link_cards",
              "items": [one(i + 1, rendition("portrait")) for i in range(count)]} for count in range(1, 8)]
    for shape in ("portrait", "landscape", "square", "tall", "wide"):
        found.append({"id": f"known-{shape}", "type": "link_cards", "items": [one(1, rendition(shape))]})
        found.append({"id": f"unknown-{shape}", "type": "link_cards", "items": [one(1, plain(shape))]})
    found += [
        {"id": "known-plain-small", "type": "link_cards", "items": [one(1, plain("small"))]},
        # A SMALL original served as one of our renditions: not stretched to fill the box either.
        {"id": "known-rendition-small", "type": "link_cards", "items": [one(1, rendition("small"))]},
        {"id": "none", "type": "link_cards", "items": [one(1)]},
        {"id": "long", "type": "link_cards", "items": [one(1, rendition("portrait"), LONG_NOTE, LONG_TITLE)]},
        {"id": "long-pair", "type": "link_cards", "items": [one(1, rendition("landscape"), LONG_NOTE, LONG_TITLE),
                                                             one(2, None, LONG_NOTE, LONG_TITLE)]},
        {"id": "long-three", "type": "link_cards", "items": [one(i, rendition("square"), LONG_NOTE, LONG_TITLE) for i in (1, 2, 3)]},
    ]
    return found


def page(preset=None):
    # Recorded sizes: every rendition's, by its base, and ONE plain picture's, by its address. The
    # `unknown-*` pictures have none, like a pasted address or an upload from before sizes were kept.
    dims = {f"{ORIGIN}/img/{shape}": list(size) for shape, size in SHAPES.items()}
    dims[plain("small")] = list(SHAPES["small"])
    # `unknown-*` use the same plain addresses for other shapes, which are NOT in the index.
    document = {"page_id": "type", "name": "Links", "status": "published", "image_dims": dims, "sections": [
        {"id": "hero", "type": "hero", "headline": "Everything in one place"},
        *sections(),
        {"id": "ribbon", "type": "page_ribbon", "headline": "A ribbon", "body": "Its body."},
        {"id": "legal", "type": "legal_footer"}]}
    if preset:
        document["theme"] = {"preset": preset}
    return document


MEASURE = """
<script>
(function () {
  var box = function (el) { var r = el.getBoundingClientRect(); return { l: r.left, t: r.top + scrollY, r: r.right, w: r.width, h: r.height }; };
  var read = function (typed) {
    var out = { width: innerWidth, height: document.documentElement.scrollHeight, pageScrolls: document.documentElement.scrollWidth > innerWidth, sections: {} };
    var ribbon = document.querySelector('[data-section-type="page_ribbon"]'); out.ribbonTop = box(ribbon).t;
    document.querySelectorAll('[data-section-type="link_cards"]').forEach(function (section) {
      out.sections[section.dataset.sectionId] = [].map.call(section.querySelectorAll(".sl-link-card"), function (el) {
        var img = el.querySelector("img"), title = el.querySelector(".sl-catalog-title"), note = el.querySelector(".sl-link-card-note");
        var seen = { box: box(el), flat: getComputedStyle(el).display === "grid" };
        if (img) { seen.img = box(img); seen.loaded = img.complete && img.naturalWidth > 0; seen.reserved = img.hasAttribute("style"); }
        if (typed) {
          var type = function (node) {
            var s = getComputedStyle(node), size = parseFloat(s.fontSize), line = parseFloat(s.lineHeight), b = box(node);
            return { size: size, line: line, ratio: Math.round(line / size * 100) / 100, lines: Math.round(b.h / line), colour: s.color,
                     inside: b.l >= seen.box.l - 1 && b.r <= seen.box.r + 1, clipped: node.scrollHeight > node.clientHeight + 1 };
          };
          seen.title = type(title); if (note) seen.note = type(note);
          seen.ground = getComputedStyle(el).backgroundColor;
        }
        return seen;
      });
    });
    return out;
  };
  // BEFORE: the document is parsed and every picture is still on its way (the server holds each one back).
  var before = read(false);
  addEventListener("load", function () {
    try { parent.postMessage(JSON.stringify({ before: before, after: read(true) }), "*"); }
    catch (error) { parent.postMessage(JSON.stringify({ error: String(error && error.stack || error) }), "*"); }
  });
})();
</script>
"""

FRAME = """<!doctype html><meta charset="utf-8"><body style="margin:0">
<iframe src="/page.html?{query}" style="width:{width}px;height:900px;border:0;display:block"></iframe>
<pre id="out" hidden></pre>
<script>addEventListener("message", function (e) {{ document.getElementById("out").textContent = e.data; }});</script>"""


def svg(width, height):
    return (f"<svg xmlns='http://www.w3.org/2000/svg' width='{width}' height='{height}' viewBox='0 0 {width} {height}'>"
            f"<rect width='{width}' height='{height}' fill='#37a'/></svg>").encode()


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        port = self.server.server_address[1]
        path, _, query = self.path.partition("?")
        kind, body = "text/html; charset=utf-8", b""
        if path == "/frame.html":
            width = re.search(r"w=(\d+)", query).group(1)
            body = FRAME.format(query=query, width=width).encode()
        elif path == "/page.html":
            preset = re.search(r"preset=([\w-]+)", query)
            html_module._RENDER_STATE["own_domain"] = True
            markup = render_page(json.loads(json.dumps(page(preset.group(1) if preset else None)).replace("{port}", str(port))), {}, {})
            if "strip=1" in query:   # the renderer as it was: no proportion on any picture
                markup = re.sub(r' style="--sl-ar:[^"]*"', "", markup)
            # The page's web fonts come from outside and arrive when they arrive: a font swapped in between
            # the two measurements re-wraps the words and moves the page for a reason that is not the
            # picture. Without them both measurements are in the fallback face, and nothing leaves the machine.
            markup = re.sub(r'<link rel="(?:stylesheet|preconnect)"[^>]*juniorbay\.com[^>]*>', "", markup)
            # A lazy picture below the fold never loads in a headless window; loading is not under test.
            body = markup.replace(' loading="lazy"', "").replace("</body>", MEASURE + "</body>").encode()
        elif path.startswith(("/img/", "/pic/")):
            shape = re.search(r"/(?:img|pic)/(\w+)", path).group(1)
            time.sleep(DELAY)
            kind, body = "image/svg+xml", svg(*SHAPES[shape])
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


_server = None
_seen = {}


def served():
    global _server
    if _server is None:
        _server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=_server.serve_forever, daemon=True).start()
    return _server.server_address[1]


def drawn(width, strip=False, preset=""):
    """Before and after the pictures arrive, at `width`, as Chrome draws it."""
    key = (width, strip, preset)
    if key not in _seen:
        query = f"w={width}" + ("&strip=1" if strip else "") + (f"&preset={preset}" if preset else "")
        done = subprocess.run(
            [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--window-size=1600,1000",
             "--virtual-time-budget=20000", "--dump-dom", f"http://127.0.0.1:{served()}/frame.html?{query}"],
            capture_output=True, text=True, timeout=180)
        found = re.search(r'<pre id="out"[^>]*>([^<]*)</pre>', done.stdout)
        if not found or not found.group(1):
            raise AssertionError(f"no measurement: {done.stderr[-400:]}")
        result = json.loads(found.group(1).replace("&quot;", '"').replace("&amp;", "&").replace("&gt;", ">"))
        if "error" in result:
            raise AssertionError(result["error"])
        if result["after"]["width"] != width:
            raise AssertionError(f"drawn at {result['after']['width']}, not {width}")
        _seen[key] = result
    return _seen[key]


def tearDownModule():
    if _server is not None:
        _server.shutdown()


WIDTHS = (1440, 800, 600, 390, 360, 320)
FLAT_WIDTHS = (1440, 800, 600, 390, 360)       # under 360px every card is upright
KNOWN = ("known-portrait", "known-landscape", "known-square", "known-tall", "known-wide", "known-plain-small",
         "known-rendition-small")
UNKNOWN = ("unknown-portrait", "unknown-landscape", "unknown-square", "unknown-tall", "unknown-wide")


@unittest.skipUnless(CHROME, "Chrome is not installed")
class ThePicturesReallyArriveLateTests(unittest.TestCase):
    """The measurement is only worth anything if `before` is before."""

    def test_no_picture_has_loaded_at_the_first_measurement_and_all_have_at_the_second(self):
        for width in (1440, 390):
            seen = drawn(width)
            for name, cards in seen["before"]["sections"].items():
                for card in cards:
                    if "img" in card:
                        self.assertFalse(card["loaded"], (width, name))
            for name, cards in seen["after"]["sections"].items():
                for card in cards:
                    if "img" in card:
                        self.assertTrue(card["loaded"], (width, name))


@unittest.skipUnless(CHROME, "Chrome is not installed")
class NothingMovesWhenAKnownPictureArrivesTests(unittest.TestCase):
    def test_the_box_kept_for_a_flat_picture_is_the_box_it_takes(self):
        for width in FLAT_WIDTHS:
            seen = drawn(width)
            # n4 has a card alone in its row only where there are three columns.
            for name in KNOWN + ("n1", "n7", "long") + (("n4",) if width > 700 else ("n3", "n5")):
                before, after = seen["before"]["sections"][name][-1], seen["after"]["sections"][name][-1]
                with self.subTest(width=width, section=name):
                    self.assertTrue(after["flat"])
                    self.assertTrue(after["reserved"])
                    self.assertAlmostEqual(before["img"]["w"], after["img"]["w"], delta=0.5)
                    self.assertAlmostEqual(before["img"]["h"], after["img"]["h"], delta=0.5)
                    self.assertAlmostEqual(before["box"]["h"], after["box"]["h"], delta=0.5)
                    self.assertGreater(before["img"]["h"], 10)

    def test_the_kept_box_is_the_pictures_own_shape_inside_the_limits(self):
        for width, (most_wide, most_tall) in {1440: (200, 200), 600: (110, 160), 390: (110, 160)}.items():
            seen = drawn(width)["before"]["sections"]
            for shape in ("portrait", "landscape", "square", "tall", "wide"):
                img = seen[f"known-{shape}"][0]["img"]
                w, h = SHAPES[shape]
                with self.subTest(width=width, shape=shape):
                    self.assertAlmostEqual(img["w"] / img["h"], w / h, delta=0.03 * max(1, w / h))
                    self.assertLessEqual(img["w"], most_wide + 0.5)
                    self.assertLessEqual(img["h"], most_tall + 0.5)
                    # As large as the limits allow for that shape: one of the two is reached.
                    self.assertTrue(abs(img["w"] - most_wide) < 1 or abs(img["h"] - most_tall) < 1, img)

    def test_a_picture_that_is_not_ours_is_never_drawn_larger_than_it_is(self):
        for width in (1440, 390):
            for when in ("before", "after"):
                img = drawn(width)[when]["sections"]["known-plain-small"][0]["img"]
                with self.subTest(width=width, when=when):
                    self.assertAlmostEqual(img["w"], min(120, 110 if width < 701 else 200), delta=0.5)
                    self.assertAlmostEqual(img["w"] / img["h"], 120 / 90, delta=0.05)

    def test_a_small_picture_that_is_ours_is_not_stretched_either(self):
        for width, most_wide in {1440: 120, 390: 110}.items():
            for when in ("before", "after"):
                img = drawn(width)[when]["sections"]["known-rendition-small"][0]["img"]
                with self.subTest(width=width, when=when):
                    self.assertAlmostEqual(img["w"], most_wide, delta=0.5)
                    self.assertAlmostEqual(img["w"] / img["h"], 120 / 90, delta=0.05)

    def test_a_whole_page_of_known_pictures_does_not_move(self):
        """With every unknown picture left out of the sum: the sections above the first of them stay put."""
        for width in WIDTHS:
            seen = drawn(width)
            for name in ("n1", "n2", "n3", "n4", "n5", "n6", "n7", "known-portrait"):
                with self.subTest(width=width, section=name):
                    for before, after in zip(seen["before"]["sections"][name], seen["after"]["sections"][name]):
                        self.assertAlmostEqual(before["box"]["t"], after["box"]["t"], delta=0.5)
                        self.assertAlmostEqual(before["box"]["h"], after["box"]["h"], delta=0.5)

    def test_upright_cards_never_moved_and_still_do_not(self):
        for width in WIDTHS:
            seen = drawn(width)
            for name in ("n2", "n3", "long-pair", "long-three"):
                for before, after in zip(seen["before"]["sections"][name], seen["after"]["sections"][name]):
                    if after["flat"]:
                        continue
                    with self.subTest(width=width, section=name):
                        self.assertAlmostEqual(before["box"]["h"], after["box"]["h"], delta=0.5)


@unittest.skipUnless(CHROME, "Chrome is not installed")
class AnUnknownPictureIsNotGivenAShapeTests(unittest.TestCase):
    """Accepted by the author: with no recorded size the card grows when the picture arrives."""

    def test_nothing_is_kept_for_it_and_the_card_grows(self):
        for width in (1440, 390):
            seen = drawn(width)
            for name in ("unknown-portrait", "unknown-square", "unknown-tall"):
                before, after = seen["before"]["sections"][name][0], seen["after"]["sections"][name][0]
                with self.subTest(width=width, section=name):
                    self.assertFalse(after["reserved"])
                    self.assertLess(before["img"]["h"], 2)
                    self.assertGreater(after["box"]["h"] - before["box"]["h"], 20)

    def test_once_loaded_it_is_drawn_exactly_like_a_known_one(self):
        for width in (1440, 600, 390):
            after = drawn(width)["after"]["sections"]
            for shape in ("portrait", "landscape", "square", "tall", "wide"):
                known, unknown = after[f"known-{shape}"][0]["img"], after[f"unknown-{shape}"][0]["img"]
                w, h = SHAPES[shape]
                with self.subTest(width=width, shape=shape):
                    self.assertAlmostEqual(unknown["w"] / unknown["h"], w / h, delta=0.03 * max(1, w / h))
                    # A plain picture is not enlarged past its own size; these are all larger than the box.
                    self.assertAlmostEqual(known["w"], unknown["w"], delta=1)
                    self.assertAlmostEqual(known["h"], unknown["h"], delta=1)

    def test_this_is_what_every_flat_picture_did_before(self):
        """The renderer as it was wrote no proportion. Stripped of it, a KNOWN picture moves the page too."""
        for width in (1440, 390):
            old, new = drawn(width, strip=True), drawn(width)
            with self.subTest(width=width):
                moved = old["after"]["sections"]["n1"][0]["box"]["h"] - old["before"]["sections"]["n1"][0]["box"]["h"]
                self.assertGreater(moved, 40)
                self.assertAlmostEqual(new["after"]["sections"]["n1"][0]["box"]["h"], new["before"]["sections"]["n1"][0]["box"]["h"], delta=0.5)
                # Loaded, the card is the same card.
                self.assertAlmostEqual(old["after"]["sections"]["n1"][0]["box"]["h"], new["after"]["sections"]["n1"][0]["box"]["h"], delta=0.5)


@unittest.skipUnless(CHROME, "Chrome is not installed")
class TheWordsCanBeReadTests(unittest.TestCase):
    def test_a_note_is_fourteen_pixels_with_room_between_its_lines(self):
        for width in WIDTHS:
            for name, cards in drawn(width)["after"]["sections"].items():
                for card in cards:
                    if "note" not in card:
                        continue
                    with self.subTest(width=width, section=name):
                        self.assertEqual(card["note"]["size"], 14)
                        self.assertAlmostEqual(card["note"]["ratio"], 1.45, delta=0.01)

    def test_a_title_is_sixteen_pixels_upright_and_eighteen_lying_flat(self):
        for width in WIDTHS:
            for name, cards in drawn(width)["after"]["sections"].items():
                for card in cards:
                    with self.subTest(width=width, section=name, flat=card["flat"]):
                        self.assertEqual(card["title"]["size"], 18 if card["flat"] else 16)
                        self.assertAlmostEqual(card["title"]["ratio"], 1.3, delta=0.01)

    def test_long_words_stop_at_two_lines_and_three_and_stay_inside_the_card(self):
        for width in WIDTHS:
            seen = drawn(width)["after"]
            self.assertFalse(seen["pageScrolls"], width)
            for name in ("long", "long-pair", "long-three"):
                for card in seen["sections"][name]:
                    with self.subTest(width=width, section=name, flat=card["flat"]):
                        self.assertEqual(card["title"]["lines"], 2)
                        self.assertEqual(card["note"]["lines"], 3)
                        self.assertTrue(card["title"]["inside"] and card["note"]["inside"])
                        self.assertTrue(card["title"]["clipped"] and card["note"]["clipped"])

    def test_a_short_note_is_not_cut(self):
        for width in WIDTHS:
            for name in ("n1", "n2", "n3"):
                for card in drawn(width)["after"]["sections"][name]:
                    with self.subTest(width=width, section=name):
                        self.assertLessEqual(card["note"]["lines"], 3)
                        self.assertFalse(card["title"]["clipped"])

    def test_the_ink_drawn_is_the_themes_own(self):
        """What the browser paints is the preset's token, on the preset's card: nothing is hardcoded."""
        rgb = lambda colour: "rgb({}, {}, {})".format(*(int(colour.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)))
        for preset in ("techno-green", "royal-velvet", "clean-slate"):
            tokens = theme_tokens({"theme": {"preset": preset}})
            card = drawn(1440, preset=preset)["after"]["sections"]["n1"][0]
            with self.subTest(preset=preset):
                self.assertEqual(card["note"]["colour"], rgb(tokens["price_description"]))
                self.assertEqual(card["title"]["colour"], rgb(tokens["price_title"]))
                self.assertEqual(card["ground"], rgb(tokens["price_card_bg"]))


# WCAG AA for ordinary text. A 14px note and a 16 or 18px title are not "large text", so 4.5:1 is the line.
AA = 4.5
# ONE preset does not reach it, and not because of this element: its `muted` ink is 3.28:1 on its own white
# card, and every muted line on that preset's cards has that ink. Correcting it is a change to the preset,
# not to the link card, and has not been made (plans/WEBINAR_SALES.md §26.113). Named here so that it is
# seen, and so that the test fails if it changes, in either direction.
BELOW_AA = {"instagram-gradient": 3.28}


class TheInkIsMeasuredAgainstTheCardTests(unittest.TestCase):
    def test_every_preset_is_measured(self):
        self.assertEqual(len(UNIVERSAL_BUNDLE_THEME_PRESETS), 16)

    def test_the_title_reaches_aa_on_every_presets_card(self):
        for preset in UNIVERSAL_BUNDLE_THEME_PRESETS:
            tokens = theme_tokens({"theme": {"preset": preset}})
            with self.subTest(preset=preset):
                self.assertGreaterEqual(contrast_ratio(tokens["price_title"], tokens["price_card_bg"]), AA)

    def test_the_note_reaches_aa_on_every_presets_card_but_one(self):
        for preset in UNIVERSAL_BUNDLE_THEME_PRESETS:
            tokens = theme_tokens({"theme": {"preset": preset}})
            measured = contrast_ratio(tokens["price_description"], tokens["price_card_bg"])
            with self.subTest(preset=preset):
                if preset in BELOW_AA:
                    self.assertAlmostEqual(measured, BELOW_AA[preset], delta=0.01)
                else:
                    self.assertGreaterEqual(measured, AA)

    def test_the_ink_it_had_failed_where_the_card_and_the_page_differ(self):
        """Why the token changed: the old one is the page's link ink, 1.85:1 on royal-velvet's white card."""
        tokens = theme_tokens({"theme": {"preset": "royal-velvet"}})
        self.assertLess(contrast_ratio(tokens["legal_link"], tokens["price_card_bg"]), 2)
        self.assertGreater(contrast_ratio(tokens["price_description"], tokens["price_card_bg"]), 7)

    def test_no_other_preset_changes_colour(self):
        for preset in UNIVERSAL_BUNDLE_THEME_PRESETS:
            tokens = theme_tokens({"theme": {"preset": preset}})
            with self.subTest(preset=preset):
                if preset != "royal-velvet":
                    self.assertEqual(tokens["price_description"], tokens["legal_link"])

    def test_the_rule_names_tokens_and_no_colour(self):
        rules = "\n".join(line for line in html_module.UNIVERSAL_BUNDLE_TEMPLATE_STYLES if ".sl-link-card" in line and ".sl-price-option" not in line)
        self.assertIn(".sl-link-card-note{margin:.2rem 0 0;font-size:1.4rem;line-height:1.45;color:var(--sl-price-description)}", rules)
        self.assertNotRegex(rules, r"#[0-9a-fA-F]{3,8}\b|rgba?\(")
        self.assertNotIn("font-size:.", rules)

    def test_every_page_carries_the_tokens_the_card_asks_for(self):
        for preset in UNIVERSAL_BUNDLE_THEME_PRESETS:
            markup = render_page({"page_id": "p", "name": "P", "status": "published", "theme": {"preset": preset},
                                  "sections": [{"id": "lc", "type": "link_cards", "items": [one(1)]}]}, {}, {})
            with self.subTest(preset=preset):
                for token in ("--sl-price-description:", "--sl-price-title:", "--sl-price-card-bg:"):
                    self.assertIn(token, markup)


class WhatIsWrittenTests(unittest.TestCase):
    """The proportion is the ONE thing added to a card, and only where a size is recorded."""

    def setUp(self):
        html_module._RENDER_STATE["own_domain"] = True
        self.index = dict(html_module._RENDER_DIMS_INDEX)

    def tearDown(self):
        html_module._RENDER_STATE["own_domain"] = False
        html_module._RENDER_DIMS_INDEX.clear()
        html_module._RENDER_DIMS_INDEX.update(self.index)

    def _card(self, image, dims=None):
        html_module._RENDER_DIMS_INDEX.clear()
        if dims:
            html_module._RENDER_DIMS_INDEX.update(dims)
        return render_link_cards({"id": "lc", "items": [{"url": "https://onlyfans.com/acme", "label": "More", "image": image}]})

    def test_a_rendition_with_a_recorded_size_carries_its_proportion(self):
        markup = self._card("https://images.juniorbay.com/offers/abc/small.webp", {"https://images.juniorbay.com/offers/abc": [800, 736]})
        self.assertIn('<img style="--sl-ar:800/736;--sl-nw:800px" src="https://images.juniorbay.com/offers/abc/', markup)
        self.assertIn(' width="800" height="736"', markup)

    def test_a_plain_picture_with_a_recorded_size_carries_the_same(self):
        markup = self._card("https://cdn.example.com/a.jpg", {"https://cdn.example.com/a.jpg": [120, 90]})
        self.assertIn('<img style="--sl-ar:120/90;--sl-nw:120px" src="https://cdn.example.com/a.jpg"', markup)

    def test_no_recorded_size_no_variable(self):
        for image in ("https://images.juniorbay.com/offers/abc/small.webp", "https://cdn.example.com/a.jpg"):
            with self.subTest(image=image):
                markup = self._card(image)
                self.assertNotIn("style=", markup)
                self.assertNotIn("width=", markup)

    def test_a_size_of_nought_is_not_a_size(self):
        markup = self._card("https://cdn.example.com/a.jpg", {"https://cdn.example.com/a.jpg": [0, 90]})
        self.assertNotIn("--sl-ar", markup)

    def test_everything_else_on_the_card_is_as_it_was(self):
        """Destination, rel, target, the counting id and the adult flag: the anchor with the variable taken out
        is the anchor a picture with no size gets."""
        known = self._card("https://cdn.example.com/a.jpg", {"https://cdn.example.com/a.jpg": [120, 90]})
        unknown = self._card("https://cdn.example.com/a.jpg")
        self.assertEqual(known.replace(' style="--sl-ar:120/90;--sl-nw:120px"', "").replace(' width="120" height="90"', ""), unknown)
        for part in ('href="https://onlyfans.com/acme"', 'rel="nofollow ugc noopener"', 'target="_blank"',
                     f'data-sl-link="{html_module.link_click_id("https://onlyfans.com/acme")}"', 'data-sl-adult="1"'):
            self.assertIn(part, known)

    def test_an_unlinked_tile_is_still_a_tile(self):
        html_module._RENDER_STATE["own_domain"] = False
        html_module._RENDER_DIMS_INDEX.clear()
        html_module._RENDER_DIMS_INDEX.update({"https://cdn.example.com/a.jpg": [120, 90]})
        # A payment handle is what a shared address still refuses (CREATOR_LINK_POLICY §4c).
        markup = render_link_cards({"id": "lc", "items": [{"url": "https://paypal.me/x", "label": "Shop", "image": "https://cdn.example.com/a.jpg"}]})
        self.assertIn('<div class="sl-catalog-card sl-link-card">', markup)
        self.assertNotIn("<a ", markup)
        self.assertIn("--sl-ar:120/90", markup)

    def test_only_the_link_card_writes_it_and_only_its_flat_rule_reads_it(self):
        source = (pathlib.Path(__file__).resolve().parents[1] / "src/stripe_link/runtime/html.py").read_text(encoding="utf-8")
        self.assertEqual(source.count("_link_card_picture("), 2)          # its definition and its one caller
        for line in html_module.UNIVERSAL_BUNDLE_TEMPLATE_STYLES:
            if "--sl-ar" in line:
                self.assertTrue(line.strip().startswith(("@media (min-width: 701px){.sl-link-cards", "@media (min-width: 360px) and (max-width: 700px){.sl-link-cards")), line[:80])

    def test_no_request_is_made_to_learn_a_size(self):
        source = (pathlib.Path(__file__).resolve().parents[1] / "src/stripe_link/runtime/html.py").read_text(encoding="utf-8")
        body = source.split("def _link_card_picture(", 1)[1].split("\ndef render_link_cards(", 1)[0]
        for forbidden in ("urlopen", "requests", "boto3", "http", "open("):
            self.assertNotIn(forbidden, body)


if __name__ == "__main__":
    unittest.main()
