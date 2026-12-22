"""The hero keeps the shape of a picture the tenant cropped.

The landing page hero showed every picture in a 1:1 box and trimmed what did not fit, while the cropper
beside it offered 16:9, 4:3 and the picture's own shape. A tenant framed a 16:9 cover and the page cut 44%
of its width away (plans/WEBINAR_SALES.md 26.74). `image_ratios.json` already says what that is: "a cropper
framing a different shape than the page renders is worse than no cropper".

A crop is a decision about shape, so it is honoured and never trimmed a second time. Everything that is not
a decision about shape -- an uncropped upload, a pasted address, a video, a carousel of mixed shapes --
keeps the square it always had, in the markup it always had.
"""

import copy
import json
import pathlib
import re
import unittest

from stripe_link.runtime import html as H
from stripe_link.runtime.html import hero_crop_ratio, hero_shape, render_hero_media, render_page

ROOT = pathlib.Path(__file__).resolve().parents[1]
RENDERER = (ROOT / "src" / "stripe_link" / "runtime" / "html.py").read_text(encoding="utf-8")

CDN = "https://images.juniorbay.com/products/0cYFOwpTVWy"
WIDE = f"{CDN}/custom_1600x900_1f89524a2d.webp"        # 16:9
CLASSIC = f"{CDN}/custom_1600x1200_7b51a7c81e.webp"    # 4:3
SQUARE = f"{CDN}/custom_1600x1600_e158755c88.webp"
CUSTOM = f"{CDN}/custom_1600x1000_0123456789.webp"     # an Original from an 8:5 photograph
TALL = f"{CDN}/custom_1200x1600_abcdef0123.webp"       # an Original from a portrait photograph
PANORAMA = f"{CDN}/custom_2048x512_00ff00ff00.webp"    # 4:1
UNCROPPED = f"{CDN}/medium.webp"
PASTED = "https://example.com/photos/beach.jpg"
VIDEO = "https://images.juniorbay.com/videos/0cV1deo/original.mp4"
EMBED = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def hero(images, **section):
    return render_hero_media({"id": "hero-media", "type": "hero_media", "images": images, **section}, {}, {}, {})


def track(markup):
    return re.search(r"<div[^>]*sl-hero-track[^>]*>", markup).group(0)


def variables(markup):
    style = re.search(r'style="([^"]*)"', track(markup))
    return dict(pair.split(":") for pair in style.group(1).split(";")) if style else {}


def css_rule(selector):
    return next(line for line in H.DEFAULT_STYLES if selector + "{" in line) if hasattr(H, "DEFAULT_STYLES") else \
        next(line for line in RENDERER.splitlines() if f'"    {selector}{{' in line)


class ACropKeepsItsShapeTests(unittest.TestCase):
    def test_each_offered_shape_is_the_heros_shape(self):
        for url, ratio in ((WIDE, 16 / 9), (CLASSIC, 4 / 3), (CUSTOM, 1.6)):
            with self.subTest(url=url):
                markup = hero([url])
                self.assertIn("sl-hero-shaped", track(markup))
                self.assertAlmostEqual(float(variables(markup)["--sl-hero-ar"]), ratio, places=3)
                # Full width and its own box: nothing narrower, nothing letterboxed.
                self.assertEqual(set(variables(markup)), {"--sl-hero-ar"})

    def test_the_picture_is_never_trimmed_a_second_time(self):
        rule = css_rule(".sl-hero-shaped .sl-hero-slide img")
        self.assertIn("aspect-ratio:var(--sl-hero-ar)", rule)
        self.assertIn("object-fit:contain", rule)
        self.assertNotIn("cover", rule)

    def test_the_shape_is_on_the_element_before_the_picture_loads(self):
        # No layout shift: the ratio is an inline variable and the stylesheet is in the page, so the box is
        # reserved without a byte of the image; the size attributes are still there for everything else.
        markup = hero([WIDE])
        self.assertIn('style="--sl-hero-ar:1.7778"', track(markup))
        self.assertIn('width="1600" height="900"', markup)

    def test_a_square_crop_renders_as_it_always_did(self):
        self.assertEqual(track(hero([SQUARE])), '<div class="sl-hero-track">')


class TallAndVeryWideTests(unittest.TestCase):
    """The box is never taller than the square it was (a taller one pushes the headline off a phone) and
    never flatter than 3:1. Inside it the tenant's whole selection is shown; the picture gets smaller, not
    cut."""

    def test_a_tall_crop_is_given_a_width_not_a_taller_box(self):
        got = variables(hero([TALL]))
        self.assertAlmostEqual(float(got["--sl-hero-ar"]), 0.75, places=3)
        # 75% of the column wide at 3:4 is exactly as tall as the column is wide: the old square's height.
        self.assertEqual(got["--sl-hero-w"], "75%")
        self.assertNotIn("--sl-hero-box", got)

    def test_a_panorama_sits_whole_in_a_three_to_one_box(self):
        got = variables(hero([PANORAMA]))
        self.assertEqual((got["--sl-hero-ar"], got["--sl-hero-box"]), ("4", "3"))
        self.assertNotIn("--sl-hero-w", got)

    def test_exactly_three_to_one_needs_no_box(self):
        self.assertEqual(set(variables(hero([f"{CDN}/custom_1800x600_aaaaaaaaaa.webp"]))), {"--sl-hero-ar"})

    def test_the_space_left_over_is_the_pages_own_background(self):
        # The slide centres the picture and paints nothing itself; the frame (radius, border, the hero
        # background while loading) stays on the picture, so no bordered empty box is drawn around it.
        slide = css_rule(".sl-hero-shaped .sl-hero-slide")
        self.assertIn("justify-content:center", slide)
        self.assertIn("align-items:center", slide)
        self.assertIn("aspect-ratio:var(--sl-hero-box,auto)", slide)
        for paint in ("background", "border"):
            self.assertNotIn(paint, slide)
        self.assertIn("width:var(--sl-hero-w,100%)", css_rule(".sl-hero-shaped .sl-hero-slide img"))


class WhatStaysSquareTests(unittest.TestCase):
    """Not a decision about shape, so not a change: the track is the bare one it always was."""

    BARE = '<div class="sl-hero-track">'

    def test_uncropped_pasted_and_sizeless_pictures(self):
        for url in (UNCROPPED, f"{CDN}/original.jpg", PASTED, "https://example.com/a.png"):
            with self.subTest(url=url):
                self.assertEqual(track(hero([url])), self.BARE)

    def test_an_uncropped_picture_with_a_known_size_stays_square(self):
        # The size sidecar exists for uncropped uploads too. Knowing a size is not choosing a shape.
        H._RENDER_DIMS_INDEX[CDN] = (4000, 3000)
        try:
            markup = hero([UNCROPPED])
        finally:
            H._RENDER_DIMS_INDEX.pop(CDN, None)
        self.assertIn('width="4000" height="3000"', markup)
        self.assertEqual(track(markup), self.BARE)

    def test_videos_embeds_and_the_band(self):
        for url in (VIDEO, EMBED):
            with self.subTest(url=url):
                self.assertEqual(track(hero([url])), self.BARE)
        self.assertIsNone(hero_shape([H.HERO_BAND]))
        self.assertIsNone(hero_shape([H.PLACEHOLDER_IMAGE]))

    def test_the_square_rule_itself_is_untouched(self):
        rule = css_rule(".sl-hero-slide img,.sl-hero-slide video")
        self.assertIn("aspect-ratio:1/1;object-fit:cover", rule)
        # ...and the new rule cannot reach a video: it names images only.
        self.assertNotIn("video", css_rule(".sl-hero-shaped .sl-hero-slide img"))

    def test_no_hero_no_shape(self):
        self.assertIsNone(hero_shape([]))


class OnlyOurOwnCropsCountTests(unittest.TestCase):
    """This decides layout, so an address that merely LOOKS like a crop must not qualify."""

    def test_the_services_two_hosts_and_exact_file_name(self):
        self.assertAlmostEqual(hero_crop_ratio(WIDE), 16 / 9)
        self.assertAlmostEqual(hero_crop_ratio(WIDE.replace("juniorbay.com", "juniorbay.net")), 16 / 9)
        self.assertAlmostEqual(hero_crop_ratio(WIDE.replace(".webp", ".jpg")), 16 / 9)

    def test_everything_else_is_refused(self):
        name = "custom_1600x900_1f89524a2d"
        for url in (
                f"https://example.com/products/x/{name}.webp",                # someone else's host
                f"https://images.juniorbay.com.evil.example/p/x/{name}.webp",  # a host that only starts like ours
                f"https://evil.example/images.juniorbay.com/p/x/{name}.webp",  # ours in the path
                f"http://images.juniorbay.com/products/x/{name}.webp",         # not https
                f"//images.juniorbay.com/products/x/{name}.webp",
                f"{CDN}/{name}.mp4", f"{CDN}/{name}.webm", f"{CDN}/{name}.gif",  # not a picture
                f"{CDN}/custom_1600x900.webp",                                 # no crop rectangle in the name
                f"{CDN}/custom_1600x900_notahexname.webp",
                f"{CDN}/custom_1600x900_1F89524A2D.webp",                      # the service writes lower case
                f"{CDN}/custom_0x900_1f89524a2d.webp", f"{CDN}/custom_1600x0_1f89524a2d.webp",
                f"{CDN}/xcustom_1600x900_1f89524a2d.webp",
                f"{CDN}/{name}.webp/medium.webp",                              # a crop-like FOLDER
                f"https://images.juniorbay.com/x?file={name}.webp",            # in the query, not the path
                H.PLACEHOLDER_IMAGE, H.HERO_BAND, "", None, 7, {"url": WIDE}):
            with self.subTest(url=url):
                self.assertIsNone(hero_crop_ratio(url))
                self.assertIsNone(hero_shape([url]))

    def test_a_query_string_does_not_hide_a_real_crop(self):
        self.assertAlmostEqual(hero_crop_ratio(WIDE + "?v=2"), 16 / 9)


class CarouselTests(unittest.TestCase):
    def test_slides_cropped_to_one_shape_share_it(self):
        other = f"{CDN.replace('0cYFOwpTVWy', '0cOther')}/custom_1600x900_aaaaaaaaaa.webp"
        markup = hero([WIDE, other])
        self.assertIn("sl-hero-shaped", track(markup))
        self.assertIn("data-hero-track", track(markup))
        self.assertAlmostEqual(float(variables(markup)["--sl-hero-ar"]), 16 / 9, places=3)

    def test_a_pixel_of_rounding_is_still_one_shape(self):
        # The cropper rounds each edge to a whole pixel: 1600x900 and 1600x901, 2048x1152 and 1366x768.
        for a, b in ((WIDE, f"{CDN}/custom_1600x901_aaaaaaaaaa.webp"),
                     (f"{CDN}/custom_2048x1152_aaaaaaaaaa.webp", f"{CDN}/custom_1366x768_bbbbbbbbbb.webp")):
            with self.subTest(b=b):
                self.assertIsNotNone(hero_shape([a, b]))
                self.assertAlmostEqual(hero_shape([a, b]), 16 / 9, places=2)

    def test_more_than_rounding_is_a_different_shape(self):
        # 16:9 against 16:10 is 10% apart, 16:9 against 1.74 is 2%: both are choices, not rounding.
        for b in (f"{CDN}/custom_1600x1000_aaaaaaaaaa.webp", f"{CDN}/custom_1600x920_aaaaaaaaaa.webp"):
            with self.subTest(b=b):
                self.assertIsNone(hero_shape([WIDE, b]))

    def test_anything_mixed_keeps_the_square(self):
        bare = '<div class="sl-hero-track" data-hero-track>'
        for images in ([WIDE, CLASSIC], [WIDE, SQUARE], [WIDE, UNCROPPED], [WIDE, PASTED], [WIDE, VIDEO],
                       [WIDE, EMBED], [WIDE, H.PLACEHOLDER_IMAGE], [SQUARE, SQUARE]):
            with self.subTest(images=images):
                self.assertEqual(track(hero(images)), bare)

    def test_the_carousels_working_parts_are_the_same_either_way(self):
        def parts(markup):
            return (markup.count('class="sl-hero-slide"'), re.findall(r'data-conv-index="(\d+)"', markup),
                    markup.count("data-hero-dot"), markup.count("data-hero-prev"), markup.count("data-hero-next"),
                    re.search(r"data-hero-counter>([^<]*)<", markup).group(1),
                    re.search(r'data-media-count="(\d+)"', markup).group(1), "data-hero-carousel" in markup)

        other = f"{CDN}/custom_1600x900_aaaaaaaaaa.webp"
        self.assertEqual(parts(hero([WIDE, other, WIDE])), parts(hero([WIDE, UNCROPPED, WIDE])))

    def test_the_script_measures_widths_only(self):
        # A shaped track changes heights; the carousel and the slide-to-tier sync must not depend on one.
        script = "\n".join(line for line in RENDERER.splitlines() if "heroTrack" in line or "convTrack" in line)
        self.assertIn("scrollLeft / heroTrack.clientWidth", script)
        self.assertIn("scrollLeft / convTrack.clientWidth", script)
        for height in ("clientHeight", "offsetHeight", "scrollTop"):
            self.assertNotIn(height, script)

    def test_a_listicle_with_a_missing_picture_stays_square(self):
        def item(product_id, images):
            return {"product_id": product_id, "name": product_id, "images": images,
                    "default_price_id": f"price_{product_id}",
                    "prices": [{"price_id": f"price_{product_id}", "unit_amount": 2995, "currency": "usd"}]}

        offer = {"offer_id": "o1", "name": "Roundup", "offer_type": "listicle",
                 "items": [{"product_id": "a", "price_id": "price_a"}, {"product_id": "b", "price_id": "price_b"}]}
        both = render_hero_media({"id": "hero-media"}, offer, {"a": item("a", [WIDE]), "b": item("b", [WIDE])}, {})
        one = render_hero_media({"id": "hero-media"}, offer, {"a": item("a", [WIDE]), "b": item("b", [])}, {})
        self.assertEqual(re.findall(r'data-conv-index="(\d+)"', both), ["0", "1"])
        self.assertEqual(re.findall(r'data-conv-index="(\d+)"', one), ["0", "1"])
        self.assertIn("sl-hero-shaped", track(both))
        self.assertNotIn("sl-hero-shaped", track(one))


class OverlaysTests(unittest.TestCase):
    """The avatar hangs off the SECTION and the brand chip off the FIGURE. Neither is inside the track, so
    a shape on the track cannot move them out of their container; a shorter hero carries them up with its
    bottom edge."""

    def _without_track(self, markup):
        return markup.replace(track(markup), "<TRACK>")

    def test_the_markup_around_the_track_is_identical_at_every_shape(self):
        for placement in ("overlay", "overlay_bottom", "overlay_top", "inline", "centered"):
            for position in ("top-left", "top-right", "bottom-left", "bottom-right"):
                section = {"avatar_url": "https://img.example/a.jpg", "avatar_placement": placement,
                           "brand_overlay": True, "brand_text": "Acme", "brand_position": position}
                square = hero([SQUARE], **section)
                self.assertIn("sl-avatar", square)
                self.assertIn(f"sl-hero-brand--{position}", square)
                for url in (WIDE, CLASSIC, TALL, PANORAMA):
                    with self.subTest(placement=placement, position=position, url=url):
                        shaped = hero([url], **section)
                        self.assertEqual(self._without_track(shaped).replace(url, "U").replace(
                            re.search(r'width="\d+" height="\d+"', shaped).group(0), "D"),
                            self._without_track(square).replace(SQUARE, "U").replace('width="1600" height="1600"', "D"))

    def test_the_overlays_containers_are_not_the_track(self):
        markup = hero([TALL], avatar_url="https://img.example/a.jpg", brand_overlay=True, brand_text="Acme")
        inside = markup[markup.index(track(markup)):markup.index("</div>\n", markup.index("sl-hero-slide")) + 6]
        self.assertNotIn("sl-avatar", inside)
        self.assertNotIn("sl-hero-brand", inside)
        self.assertIn("position:relative", css_rule(".sl-hero-figure"))
        self.assertIn("position:relative", css_rule(".sl-hero-media"))

    def test_the_reserved_space_for_the_avatar_does_not_depend_on_the_shape(self):
        for url in (SQUARE, WIDE, TALL, PANORAMA):
            self.assertIn('class="sl-hero-media has-avatar"',
                          hero([url], avatar_url="https://img.example/a.jpg", avatar_placement="overlay"))


class EveryWidthTests(unittest.TestCase):
    """Desktop and phone are one layout here: a single column, everything relative to its width."""

    def test_the_shape_rules_are_not_inside_a_media_query_and_none_overrides_the_hero(self):
        for line in RENDERER.splitlines():
            if "@media" in line:
                self.assertNotIn("sl-hero-slide", line)
                self.assertNotIn("sl-hero-shaped", line)

    def test_nothing_in_them_is_a_fixed_length(self):
        for selector in (".sl-hero-shaped .sl-hero-slide", ".sl-hero-shaped .sl-hero-slide img"):
            self.assertIsNone(re.search(r"\d(px|rem|em|vw|vh)\b", css_rule(selector).split("{", 1)[1]), selector)
        # A tall picture's width is a share of the column, so it scales with the phone it is on.
        self.assertTrue(variables(hero([TALL]))["--sl-hero-w"].endswith("%"))


class TheWholePageTests(unittest.TestCase):
    """One renderer serves the editor's Live Preview and the stored customer page, and what it says ABOUT
    the picture -- size, priority, preload, sharing tags -- does not depend on the hero's shape."""

    def _page(self, image):
        load = lambda name: json.loads((ROOT / "schemas" / "examples" / name).read_text(encoding="utf-8"))
        page, offer, product = (load("page-creatine-standard.json"), load("offer-creatine-standard.json"),
                                load("product-creatine-gummies.json"))
        # The example page has no hero of its own; give it one, on a product whose picture is the same file
        # (the social image and the preload are read from the product).
        page = copy.deepcopy(page)
        page["sections"].insert(0, {"id": "hero-media", "type": "hero_media", "images": [image]})
        product = {**product, "images": [image]}
        return render_page(page, offer, {product["product_id"]: product})

    def test_only_the_track_differs_between_a_shaped_page_and_a_square_one(self):
        shaped, square = self._page(WIDE), self._page(SQUARE)
        self.assertIn('class="sl-hero-track sl-hero-shaped" style="--sl-hero-ar:1.7778"', shaped)
        self.assertNotIn('class="sl-hero-track sl-hero-shaped"', square)
        same = shaped.replace(' class="sl-hero-track sl-hero-shaped" style="--sl-hero-ar:1.7778"',
                              ' class="sl-hero-track"')
        self.assertEqual(same.replace(WIDE, "U").replace('width="1600" height="900"', "D"),
                         square.replace(SQUARE, "U").replace('width="1600" height="1600"', "D"))

    def test_what_the_page_says_about_the_picture_is_kept(self):
        page = self._page(WIDE)
        img = re.search(r'<div class="sl-hero-slide"[^>]*>(<img[^>]*>)', page).group(1)
        for kept in (f'src="{WIDE}"', 'width="1600" height="900"', 'loading="eager"', 'fetchpriority="high"'):
            self.assertIn(kept, img)
        self.assertIn(f'<link rel="preload" as="image" href="{WIDE}" fetchpriority="high">', page)
        self.assertIn(f'<meta property="og:image" content="{WIDE}">', page)

    def test_the_stylesheet_carries_both_rules_on_every_page(self):
        page = self._page(UNCROPPED)
        self.assertIn(".sl-hero-slide img,.sl-hero-slide video{width:100%;height:auto;aspect-ratio:1/1;object-fit:cover", page)
        self.assertIn(".sl-hero-shaped .sl-hero-slide img{", page)
        self.assertNotIn('class="sl-hero-track sl-hero-shaped"', page)

    def test_the_editors_preview_and_the_stored_page_are_one_renderer(self):
        from handlers import page_render
        from stripe_link.runtime import publishing

        self.assertIs(page_render.render_page, H.render_page)
        self.assertIs(publishing.render_page, H.render_page)
        # ...and the hero inside it has exactly one author.
        self.assertEqual(RENDERER.count("def render_hero_media("), 1)
        self.assertEqual(RENDERER.count("hero_track_attrs(images)"), 1)


if __name__ == "__main__":
    unittest.main()
