"""Link cards fill their row, however many are in it (plans/WEBINAR_SALES.md §26.108).

One card used to sit in the middle third of the page. Now the last row -- the only one that can be partial --
is as wide as the page: three thirds, two halves, or one card lying flat with its picture beside its words.

The layout is style rules and nothing else, so most of this file draws a REAL page (the renderer's own
`render_page`, its own stylesheet) in headless Chrome and measures it. Those tests are skipped where Chrome
is not installed; the source tests below them always run.
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

from stripe_link.runtime import html as html_module
from stripe_link.runtime.html import render_link_cards, render_page

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "src/stripe_link/runtime/html.py").read_text(encoding="utf-8")
CHROME = next((path for path in (
    os.environ.get("CHROME_BIN", ""), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    shutil.which("google-chrome") or "", shutil.which("chromium") or "", shutil.which("chromium-browser") or "",
) if path and pathlib.Path(path).exists()), "")


def picture(width, height):
    return ("data:image/svg+xml," + f"%3Csvg xmlns='http://www.w3.org/2000/svg' width='{width}' height='{height}' "
            f"viewBox='0 0 {width} {height}'%3E%3Crect width='{width}' height='{height}' fill='%2337a'/%3E%3C/svg%3E")


PICTURES = {"portrait": (1066, 1600), "landscape": (1600, 900), "square": (800, 800),
            "very tall": (300, 2400), "very wide": (2400, 300)}
LONG = " with a title long enough to need more than two whole lines of any ordinary card at any width at all"


def card(index, kind="portrait", note=True, long=False):
    item = {"url": f"https://github.com/acme/{index}", "label": f"Card {index}" + (LONG if long else "")}
    if kind:
        item["image"] = picture(*PICTURES[kind])
    if note:
        item["description"] = "A line about where this goes and why you would want to go there."
    return item


def cards(count, **how):
    return {"id": f"n{count}", "type": "link_cards", "items": [card(i + 1, **how) for i in range(count)]}


# Every section is on ONE page, so one Chrome run per width measures them all.
SECTIONS = [cards(count) for count in range(1, 8)] + [
    {"id": "alone-" + kind.replace(" ", "-"), "type": "link_cards", "items": [card(1, kind)]} for kind in PICTURES
] + [
    {"id": "alone-no-picture", "type": "link_cards", "items": [card(1, None)]},
    {"id": "alone-no-note", "type": "link_cards", "items": [card(1, "portrait", note=False)]},
    {"id": "alone-bare", "type": "link_cards", "items": [card(1, None, note=False)]},
    {"id": "alone-long", "type": "link_cards", "items": [card(1, "portrait", long=True)]},
    {"id": "pair-no-picture", "type": "link_cards", "items": [card(1, None), card(2, None)]},
    {"id": "mixed", "type": "link_cards", "heading": "Find me here",
     "items": [card(1, "portrait"), card(2, None), card(3, "very wide"), card(4, "landscape", long=True)]},
]

# A link-in-bio page (the `lead_social` shape) and an ordinary page with the element among other sections.
LINK_IN_BIO = {"page_id": "bio", "name": "Links", "status": "published", "sections": [
    {"id": "brand", "type": "brand_label", "text": "Acme"},
    {"id": "hero", "type": "hero", "headline": "Everything in one place"},
    *SECTIONS,
    {"id": "ribbon", "type": "page_ribbon", "headline": "A ribbon", "body": "Its body."},
    {"id": "legal", "type": "legal_footer"}]}

MEASURE = """
<script>
addEventListener("load", function () {
 try {
  var box = function (el) { var r = el.getBoundingClientRect(); return { l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height }; };
  var hits = [];
  var out = { width: innerWidth, pageScrolls: document.documentElement.scrollWidth > innerWidth, sections: {} };
  document.querySelectorAll('[data-section-type="link_cards"]').forEach(function (section) {
    var grid = section.querySelector(".sl-catalog-cards"), g = box(grid);
    out.sections[section.dataset.sectionId] = { grid: g, cards: [].map.call(grid.children, function (el) {
      var c = box(el), img = el.querySelector("img"), title = el.querySelector(".sl-catalog-title"), note = el.querySelector(".sl-link-card-note");
      var seen = { box: c, tag: el.tagName, flat: getComputedStyle(el).display === "grid", inside: c.l >= g.l - 1 && c.r <= g.r + 1 };
      if (title) { seen.title = box(title); seen.titleLines = Math.round(seen.title.h / parseFloat(getComputedStyle(title).lineHeight)); }
      if (note) seen.note = box(note);
      if (img) { seen.img = box(img); seen.natural = img.naturalWidth / img.naturalHeight; seen.fit = getComputedStyle(img).objectFit; }
      // The whole card is the link: whatever is under the middle of the picture, the title, the note and
      // the card's own corner belongs to THIS anchor.
      hits.push(function () {
        seen.hits = [img, title, note, el].filter(Boolean).map(function (part) {
          part.scrollIntoView({ block: "center" });
          var r = part.getBoundingClientRect(), x = part === el ? r.right - 6 : r.left + r.width / 2, y = part === el ? r.bottom - 6 : r.top + r.height / 2;
          var hit = document.elementFromPoint(x, y);
          return Boolean(hit && hit.closest("a") === el);
        });
      });
      seen.href = el.getAttribute("href"); seen.target = el.getAttribute("target"); seen.rel = el.getAttribute("rel"); seen.track = el.getAttribute("data-sl-link");
      return seen;
    }) };
  });
  var ribbon = document.querySelector('[data-section-type="page_ribbon"]');
  out.ribbon = ribbon ? { w: box(ribbon).w, display: getComputedStyle(ribbon).display } : null;
  // Scrolling moves every box, so the cards are hit-tested only after all of them are measured.
  hits.forEach(function (test) { test(); });
  parent.postMessage(JSON.stringify(out), "*");
 } catch (error) { parent.postMessage(JSON.stringify({ error: String(error && error.stack || error) }), "*"); }
});
</script>
"""

WIDTHS = (1440, 1024, 800, 701, 700, 600, 390, 360, 359, 320)
_seen = {}


def page_html():
    html_module._RENDER_STATE["own_domain"] = True
    markup = render_page(LINK_IN_BIO, {}, {})
    html_module._RENDER_STATE["own_domain"] = True
    # A lazy picture below the fold never loads in a headless window, and an unloaded picture has no shape
    # to measure. Loading is not what is under test.
    # The web fonts come from outside; the layout is measured in the fallback face and nothing leaves the machine.
    markup = re.sub(r'<link rel="(?:stylesheet|preconnect)"[^>]*juniorbay\.com[^>]*>', "", markup)
    return markup.replace(' loading="lazy"', "").replace("</body>", MEASURE + "</body>")


FRAME = """<!doctype html><meta charset="utf-8"><body style="margin:0">
<iframe src="page.html" style="width:{width}px;height:900px;border:0;display:block"></iframe>
<pre id="out" hidden></pre>
<script>addEventListener("message", function (e) {{ document.getElementById("out").textContent = e.data; }});</script>"""


def drawn(width):
    """What Chrome lays out at `width`, measured by the page itself.

    Drawn in a FRAME of that width inside a larger window: headless Chrome will not open a window narrower
    than 500px, and media queries answer to the frame.
    """
    if width not in _seen:
        with tempfile.TemporaryDirectory() as folder:
            (pathlib.Path(folder) / "page.html").write_text(page_html(), encoding="utf-8")
            frame = pathlib.Path(folder) / "frame.html"
            frame.write_text(FRAME.format(width=width), encoding="utf-8")
            done = subprocess.run(
                [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--allow-file-access-from-files",
                 "--window-size=1600,1000", "--virtual-time-budget=5000", "--dump-dom", frame.as_uri()],
                capture_output=True, text=True, timeout=120)
        found = re.search(r'<pre id="out"[^>]*>([^<]*)</pre>', done.stdout)
        if not found or not found.group(1):
            raise AssertionError(f"no measurement: {done.stderr[-400:]}")
        _seen[width] = json.loads(found.group(1).replace("&quot;", '"').replace("&amp;", "&").replace("&gt;", ">"))
        if "error" in _seen[width]:
            raise AssertionError(_seen[width]["error"])
        if _seen[width]["width"] != width:
            raise AssertionError(f"drawn at {_seen[width]['width']}, not {width}")
    return _seen[width]


def rows(section):
    """The cards of a measured section, grouped into the rows they were drawn in."""
    found = {}
    for one in section["cards"]:
        found.setdefault(round(one["box"]["t"]), []).append(one)
    return [found[top] for top in sorted(found)]


def columns(width):
    return 3 if width > 700 else 2 if width >= 360 else 1


def expected_rows(count, width):
    per = columns(width)
    return [per] * (count // per) + ([count % per] if count % per else [])


@unittest.skipUnless(CHROME, "Chrome is not installed")
class EveryRowFillsThePageTests(unittest.TestCase):
    def test_the_rows_are_threes_then_what_is_left(self):
        for width in WIDTHS:
            for count in range(1, 8):
                with self.subTest(width=width, count=count):
                    self.assertEqual([len(row) for row in rows(drawn(width)["sections"][f"n{count}"])],
                                     expected_rows(count, width))

    def test_every_row_reaches_both_edges_and_its_cards_are_equal(self):
        for width in WIDTHS:
            for name, section in drawn(width)["sections"].items():
                for row in rows(section):
                    with self.subTest(width=width, section=name, cards=len(row)):
                        self.assertAlmostEqual(row[0]["box"]["l"], section["grid"]["l"], delta=1)
                        self.assertAlmostEqual(row[-1]["box"]["r"], section["grid"]["r"], delta=1)
                        widths = [one["box"]["w"] for one in row]
                        self.assertLess(max(widths) - min(widths), 1)

    def test_one_card_is_never_a_third_of_the_page(self):
        for width in WIDTHS:
            section = drawn(width)["sections"]["n1"]
            with self.subTest(width=width):
                self.assertAlmostEqual(section["cards"][0]["box"]["w"], section["grid"]["w"], delta=1)

    def test_nothing_is_wider_than_the_screen(self):
        for width in WIDTHS:
            with self.subTest(width=width):
                seen = drawn(width)
                self.assertFalse(seen["pageScrolls"])
                for name, section in seen["sections"].items():
                    for one in section["cards"]:
                        self.assertTrue(one["inside"], name)
                        for part in ("img", "title", "note"):
                            if part in one:
                                self.assertGreaterEqual(one[part]["l"], one["box"]["l"] - 1, (name, part))
                                self.assertLessEqual(one[part]["r"], one["box"]["r"] + 1, (name, part))


@unittest.skipUnless(CHROME, "Chrome is not installed")
class ACardAloneLiesFlatTests(unittest.TestCase):
    def test_only_a_card_alone_in_its_row_lies_flat(self):
        for width in WIDTHS:
            for name, section in drawn(width)["sections"].items():
                for row in rows(section):
                    for one in row:
                        with self.subTest(width=width, section=name):
                            self.assertEqual(one["flat"], len(row) == 1 and columns(width) > 1)

    def test_the_picture_is_on_the_left_and_the_words_on_the_right(self):
        for width in (1440, 800, 600, 390, 360):
            one = drawn(width)["sections"]["n1"]["cards"][0]
            with self.subTest(width=width):
                self.assertLessEqual(one["img"]["r"], one["title"]["l"])
                self.assertLessEqual(one["img"]["r"], one["note"]["l"])
                self.assertGreater(one["title"]["l"] - one["img"]["r"], 8)
                self.assertLess(one["title"]["b"], one["note"]["t"] + 1)

    def test_the_words_are_centred_against_the_picture(self):
        for width in (1440, 800, 390):
            for name in ("n1", "alone-no-note", "alone-very-tall"):
                one = drawn(width)["sections"][name]["cards"][0]
                with self.subTest(width=width, section=name):
                    words_top = one["title"]["t"]
                    words_bottom = one.get("note", one["title"])["b"]
                    middle = (one["img"]["t"] + one["img"]["b"]) / 2
                    self.assertAlmostEqual((words_top + words_bottom) / 2, middle, delta=2)

    def test_a_flat_picture_keeps_its_own_shape(self):
        for width in (1440, 800, 600, 390):
            for kind, (w, h) in PICTURES.items():
                one = drawn(width)["sections"]["alone-" + kind.replace(" ", "-")]["cards"][0]
                with self.subTest(width=width, kind=kind):
                    self.assertAlmostEqual(one["img"]["w"] / one["img"]["h"], w / h, delta=0.03 * max(1, w / h))
                    self.assertEqual(one["fit"], "contain")

    def test_an_unusually_tall_or_wide_picture_stops_at_the_box(self):
        for width, (most_wide, most_tall) in {1440: (200, 200), 800: (200, 200), 600: (110, 160), 390: (110, 160)}.items():
            for kind in PICTURES:
                one = drawn(width)["sections"]["alone-" + kind.replace(" ", "-")]["cards"][0]
                with self.subTest(width=width, kind=kind):
                    self.assertLessEqual(one["img"]["w"], most_wide + 0.5)
                    self.assertLessEqual(one["img"]["h"], most_tall + 0.5)
                    self.assertGreater(min(one["img"]["w"], one["img"]["h"]), 12)
                    # The words always keep the larger part of the card.
                    self.assertGreater(one["title"]["w"], one["box"]["w"] * 0.5)

    def test_a_flat_card_is_no_taller_than_its_picture_needs(self):
        one = drawn(1440)["sections"]["alone-very-tall"]["cards"][0]
        self.assertLess(one["box"]["h"], 200 + 40)
        one = drawn(1440)["sections"]["alone-very-wide"]["cards"][0]
        self.assertLess(one["box"]["h"], 140)

    def test_a_card_with_no_picture_leaves_no_hole(self):
        """No empty picture box and no indent where one would have been: the words start at the card's edge."""
        for width in (1440, 800, 390):
            for name in ("alone-no-picture", "alone-bare"):
                one = drawn(width)["sections"][name]["cards"][0]
                with self.subTest(width=width, section=name):
                    self.assertNotIn("img", one)
                    self.assertLess(one["title"]["l"] - one["box"]["l"], 16)
                    self.assertGreater(one["title"]["w"], one["box"]["w"] - 32)
                    self.assertLess(one["box"]["h"], 120)
            for one in drawn(width)["sections"]["pair-no-picture"]["cards"]:
                with self.subTest(width=width, section="pair-no-picture"):
                    self.assertLess(one["box"]["h"], 140)

    def test_a_long_title_is_still_two_lines(self):
        for width in WIDTHS:
            for name in ("alone-long", "mixed"):
                for one in drawn(width)["sections"][name]["cards"]:
                    with self.subTest(width=width, section=name):
                        self.assertLessEqual(one["titleLines"], 2)


@unittest.skipUnless(CHROME, "Chrome is not installed")
class UprightCardsAreAsTheyWereTests(unittest.TestCase):
    def test_an_upright_picture_is_a_square_that_fills_the_card(self):
        for width in WIDTHS:
            for name, section in drawn(width)["sections"].items():
                for one in section["cards"]:
                    if one["flat"] or "img" not in one:
                        continue
                    with self.subTest(width=width, section=name):
                        self.assertAlmostEqual(one["img"]["w"], one["img"]["h"], delta=1)
                        self.assertEqual(one["fit"], "cover")
                        self.assertGreater(one["img"]["w"], one["box"]["w"] - 32)
                        self.assertGreaterEqual(one["title"]["t"], one["img"]["b"])

    def test_three_in_a_row_are_thirds_and_two_are_halves(self):
        seen = drawn(1440)["sections"]
        grid = seen["n3"]["grid"]["w"]
        self.assertAlmostEqual(seen["n3"]["cards"][0]["box"]["w"], (grid - 2 * 14) / 3, delta=1)
        self.assertAlmostEqual(seen["n2"]["cards"][0]["box"]["w"], (grid - 14) / 2, delta=1)
        self.assertAlmostEqual(seen["n5"]["cards"][3]["box"]["w"], (grid - 14) / 2, delta=1)

    def test_the_narrowest_screens_are_one_upright_column(self):
        for width in (359, 320):
            for name, section in drawn(width)["sections"].items():
                with self.subTest(width=width, section=name):
                    self.assertTrue(all(len(row) == 1 for row in rows(section)))
                    self.assertFalse(any(one["flat"] for one in section["cards"]))

    def test_the_page_ribbon_is_drawn_as_before(self):
        for width in WIDTHS:
            with self.subTest(width=width):
                self.assertEqual(drawn(width)["ribbon"]["display"], "grid")
                # The ribbon and a row of link cards are the same column of the same page.
                self.assertAlmostEqual(drawn(width)["ribbon"]["w"], drawn(width)["sections"]["n1"]["grid"]["w"], delta=1)


@unittest.skipUnless(CHROME, "Chrome is not installed")
class TheWholeCardIsTheLinkTests(unittest.TestCase):
    def test_the_picture_the_words_and_the_corner_all_belong_to_the_anchor(self):
        for width in (1440, 800, 390, 320):
            for name, section in drawn(width)["sections"].items():
                for one in section["cards"]:
                    with self.subTest(width=width, section=name):
                        self.assertEqual(one["tag"], "A")
                        self.assertTrue(all(one["hits"]), one["hits"])

    def test_where_it_goes_and_how_it_is_counted(self):
        one = drawn(1440)["sections"]["n1"]["cards"][0]
        self.assertEqual(one["href"], "https://github.com/acme/1")
        self.assertEqual(one["target"], "_blank")
        self.assertEqual(one["rel"], "nofollow ugc noopener")
        self.assertEqual(one["track"], html_module.link_click_id("https://github.com/acme/1"))


# What render_link_cards wrote BEFORE the layout correction, byte for byte: taken from the renderer as it was,
# not written by hand. The layout is style rules alone. The second card was "shop.example.org" until
# 2026-12-23, when an unlisted destination stopped being an unlinked tile (CREATOR_LINK_POLICY §4c); a
# payment handle is what a shared address still refuses, and the tile it is drawn as is unchanged.
GOLDEN = '''    <section class="sl-catalog-grid sl-link-cards" data-section-id="lc" data-section-type="link_cards">
      <h2 class="sl-section-heading">Find Me</h2>
      <div class="sl-catalog-cards">
      <a class="sl-catalog-card sl-link-card" href="https://github.com/acme" rel="nofollow ugc noopener" target="_blank" data-sl-link="{github}">
        <img src="https://cdn.example.com/a.jpg" alt="Our code" loading="lazy" decoding="async">
        <h3 class="sl-catalog-title" title="Our code">Our Code</h3>
        <p class="sl-link-card-note" title="Where it lives">Where it lives</p>
      </a>
      <div class="sl-catalog-card sl-link-card">
        <h3 class="sl-catalog-title" title="My other shop">My Other Shop</h3>
      </div>
      </div>
    </section>'''
GOLDEN_SECTION = {"id": "lc", "heading": "Find Me", "items": [
    {"url": "https://github.com/acme", "label": "Our code", "description": "Where it lives", "image": "https://cdn.example.com/a.jpg"},
    {"url": "https://paypal.me/acme", "label": "My other shop"}]}


class TheMarkupDidNotChangeTests(unittest.TestCase):
    def tearDown(self):
        html_module._RENDER_STATE["own_domain"] = False

    def test_a_section_is_written_exactly_as_before(self):
        """An anchor on a shared address for an allowlisted host, an unlinked tile for the other."""
        html_module._RENDER_STATE["own_domain"] = False
        self.assertEqual(render_link_cards(GOLDEN_SECTION),
                         GOLDEN.replace("{github}", html_module.link_click_id("https://github.com/acme")))

    def test_no_class_says_how_many_cards_there_are(self):
        """The row a card is in is the stylesheet's to work out. Nothing about it is written or stored."""
        for count in range(1, 8):
            html_module._RENDER_STATE["own_domain"] = True
            markup = render_link_cards(cards(count))
            self.assertEqual(markup.count('class="sl-catalog-card sl-link-card"'), count)
            self.assertEqual(set(re.findall(r'class="([^"]*)"', markup)),
                             {"sl-catalog-grid sl-link-cards", "sl-catalog-cards", "sl-catalog-card sl-link-card",
                              "sl-catalog-title", "sl-link-card-note"})

    def test_an_adult_host_still_carries_its_warning(self):
        html_module._RENDER_STATE["own_domain"] = True
        markup = render_link_cards({"id": "lc", "items": [{"url": "https://onlyfans.com/acme", "label": "More"}]})
        self.assertIn('data-sl-adult="1"', markup)

    def test_a_link_in_bio_page_holds_the_section_and_the_ribbon_untouched(self):
        html_module._RENDER_STATE["own_domain"] = True
        markup = render_page(LINK_IN_BIO, {}, {})
        self.assertEqual(markup.count('data-section-type="link_cards"'), len(SECTIONS))
        self.assertIn('<section class="sl-page-ribbon is-image_left" data-section-id="ribbon"', markup)


class TheRulesTests(unittest.TestCase):
    STYLES = "\n".join(html_module.UNIVERSAL_BUNDLE_TEMPLATE_STYLES)
    # The page's one big 700px block also holds other elements' rules; it is looked at on its own below.
    LINK_RULES = "\n".join(line for line in html_module.UNIVERSAL_BUNDLE_TEMPLATE_STYLES
                           if ".sl-link-card" in line and ".sl-price-option" not in line)

    def test_the_flat_card_is_the_same_above_and_below_700px(self):
        """Two media queries, one set of declarations: only WHICH card is alone differs."""
        wide = re.search(r"@media \(min-width: 701px\)\{(.*)\}\s*$", self.STYLES, re.M).group(1)
        phone = re.search(r"@media \(min-width: 360px\) and \(max-width: 700px\)\{(.*)\}\s*$", self.STYLES, re.M).group(1)
        # The picture's limits and its gap are the only lengths that differ; every other declaration is one text.
        same = lambda text: re.sub(r"(max-(width|height):|margin-right:|min\(|calc\(|--sl-nw,)[\d.]+rem", r"\1N", text)
        self.assertEqual(same(wide).replace(":nth-child(3n+1):last-child", "X"),
                         same(phone).replace(":nth-child(2n+1):last-child", "X"))

    def test_the_one_column_rule_comes_after_the_two_column_rule(self):
        self.assertLess(self.STYLES.index("@media (max-width: 700px){.sl-price-option"),
                        self.STYLES.index("@media (max-width: 359px){.sl-link-cards"))

    def test_only_link_cards_are_touched(self):
        """Every new rule is scoped to `.sl-link-cards`; the catalog grid's and the ribbon's are as they were."""
        for rule in re.findall(r"([^{}]+)\{[^{}]*\}", self.LINK_RULES):
            for selector in rule.split(","):
                if "@media" in selector or not selector.strip():
                    continue
                self.assertIn(".sl-link-card", selector, selector)
        shared = next(line for line in html_module.UNIVERSAL_BUNDLE_TEMPLATE_STYLES if "@media (max-width: 700px){.sl-price-option" in line)
        for rule in re.findall(r"([^{}]+)\{[^{}]*\}", shared.split(".sl-ribbon-cta{", 1)[1].split("}", 1)[1]):
            for selector in rule.split(","):
                self.assertIn(".sl-link-cards .sl-catalog-cards", selector, selector)
        self.assertIn(".sl-catalog-cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(15rem,1fr));gap:1.4rem}", self.STYLES)
        self.assertIn(".sl-catalog-card > img{width:100%;height:auto;aspect-ratio:1/1;object-fit:cover;", self.STYLES)
        self.assertIn(".sl-page-ribbon.is-image_left,.sl-page-ribbon.is-compact{grid-template-columns:minmax(0,1fr)}", self.STYLES)

    def test_nothing_about_columns_is_stored_or_offered(self):
        builder = (ROOT / "dashboard/src/components/LandingPages.vue").read_text(encoding="utf-8")
        saved = builder.split('if (element.type === "link_cards") {', 1)[1].split('if (element.type === "page_ribbon")', 1)[0]
        self.assertEqual(sorted(re.findall(r"^\s{6}(\w+):", saved, re.M)), ["heading", "id", "items", "type"])


if __name__ == "__main__":
    unittest.main()
