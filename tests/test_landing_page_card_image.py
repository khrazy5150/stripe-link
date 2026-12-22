"""A Landing Pages card shows the page's effective hero.

Author, signed in on DEV, 2026-12-22 (plans/WEBINAR_SALES.md §26.103): a page's hero was replaced in the
Landing Page editor and saved; the preview showed the new hero and the Landing Pages card went on showing
the old photograph. The card read `page.seo.image` first -- the SOCIAL image -- and the offer's image after
it, and never the page's hero. It had since the builder's first version.

The rule is dashboard/src/composables/heroMedia.js, run here in Node. It reads; it stores nothing.
"""
import json
import pathlib
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
DASHBOARD = ROOT / "dashboard" / "src"
LANDING = (DASHBOARD / "components/LandingPages.vue").read_text(encoding="utf-8")
FIELD = (DASHBOARD / "components/shared/MediaListField.vue").read_text(encoding="utf-8")
MEDIA = (DASHBOARD / "composables/heroMedia.js").read_text(encoding="utf-8")
RENDERER = (ROOT / "src/stripe_link/runtime/html.py").read_text(encoding="utf-8")

HERO = "https://images.example/offers/a/custom_1066x1600_aa.webp"
SECOND = "https://images.example/offers/b/large.webp"
SOCIAL = "https://images.example/products/s/custom_1600x900_bb.webp"
AUTOMATIC = "https://images.example/products/p/custom_1600x900_cc.webp"
FILM = "https://videos.example/v/intro.mp4"
POSTER = "https://images.example/posters/intro.webp"
YOUTUBE = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
VIMEO = "https://vimeo.com/123456789"


def page(images=None, social=SOCIAL, posters=None, extra=None, sections=None):
    doc = {"page_id": "page_x", "offer_id": "offer_x", "seo": {"image": social} if social else {}}
    doc["sections"] = sections if sections is not None else [
        {"type": "brand_label"},
        *([{"type": "hero_media", "images": images}] if images is not None else []),
        {"type": "hero", "headline": "A headline"},
    ]
    if posters:
        doc["video_posters"] = posters
    doc.update(extra or {})
    return doc


def run(cases=(), thumbs=()):
    done = subprocess.run([NODE, str(ROOT / "tests/hero_image_harness.mjs")],
                          input=json.dumps({"cases": list(cases), "thumbs": list(thumbs)}),
                          capture_output=True, text=True, timeout=60)
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


def card(doc, automatic=AUTOMATIC):
    return run([{"page": doc, "automatic": automatic}])["cards"][0]


@unittest.skipUnless(NODE, "node is not installed")
class TheCardShowsTheEffectiveHeroTests(unittest.TestCase):
    def test_the_pages_own_hero_comes_before_the_social_and_the_offers_image(self):
        """The walkthrough: blueberry hero, underwater social image, the product's picture behind both."""
        self.assertEqual(card(page([HERO])), HERO)

    def test_with_no_hero_of_its_own_it_is_the_automatic_one(self):
        """Removing an override restores the automatic picture, with nothing written."""
        for doc in (page([]), page(None), page(["", "  "])):
            with self.subTest(sections=doc["sections"]):
                self.assertEqual(card(doc), AUTOMATIC)

    def test_the_automatic_hero_comes_before_the_social_image(self):
        """A webinar's page: the wizard keeps the social image, the offer and the product in step, but a
        page whose social image has fallen behind its offer shows the offer's, as its hero does."""
        self.assertEqual(card(page([])), AUTOMATIC)
        self.assertNotEqual(card(page([])), SOCIAL)

    def test_with_neither_it_is_the_social_image(self):
        """No offer loaded, or an offer with no picture: what the card has always shown."""
        self.assertEqual(card(page([]), automatic=""), SOCIAL)
        self.assertEqual(run([{"page": page([])}])["cards"][0], SOCIAL)

    def test_with_nothing_at_all_it_is_empty_and_the_card_draws_its_placeholder(self):
        self.assertEqual(card(page([], social=None), automatic=""), "")
        self.assertEqual(card({}, automatic=""), "")
        self.assertEqual(run([{"page": None, "automatic": None}])["cards"][0], "")
        self.assertIn('<img v-else-if="pageImage(page)" :src="pageImage(page)"', LANDING)
        self.assertIn('<div v-else class="landing-page-placeholder" aria-hidden="true">', LANDING)

    def test_several_pictures_the_first_leads(self):
        self.assertEqual(card(page([HERO, SECOND])), HERO)
        self.assertEqual(card(page([SECOND, HERO])), SECOND)

    def test_only_the_hero_media_section_is_a_hero(self):
        """A photo element or a gallery further down the page is not what the page leads with."""
        doc = page(None, sections=[{"type": "photo", "images": [SECOND]}, {"type": "hero", "image": SECOND},
                                   {"type": "media_gallery", "images": [SECOND]}])
        self.assertEqual(card(doc), AUTOMATIC)

    def test_a_malformed_hero_is_no_hero(self):
        for images in ("not-a-list", None, [None, 7, {"url": HERO}], {"0": HERO}):
            with self.subTest(images=images):
                doc = page(None, sections=[None, "x", {"type": "hero_media", "images": images}])
                self.assertEqual(card(doc), AUTOMATIC)


@unittest.skipUnless(NODE, "node is not installed")
class VideoAndLinkedMediaTests(unittest.TestCase):
    def test_a_video_first_is_shown_by_its_poster(self):
        self.assertEqual(card(page([FILM, HERO], posters={FILM: POSTER})), POSTER)

    def test_a_video_first_with_no_poster_is_passed_over_for_the_next_picture(self):
        self.assertEqual(card(page([FILM, HERO])), HERO)

    def test_a_video_is_never_given_to_an_img(self):
        for images in ([FILM], [FILM, FILM.replace(".mp4", ".webm")], [FILM + "?t=3"], [FILM.upper()]):
            with self.subTest(images=images):
                self.assertEqual(card(page(images)), AUTOMATIC)

    def test_only_videos_and_no_offer_picture_falls_to_the_social_image(self):
        self.assertEqual(card(page([FILM]), automatic=""), SOCIAL)

    def test_a_youtube_link_is_shown_by_youtubes_own_thumbnail(self):
        self.assertEqual(card(page([YOUTUBE, HERO])), "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg")

    def test_a_poster_the_tenant_set_beats_youtubes(self):
        self.assertEqual(card(page([YOUTUBE], posters={YOUTUBE: POSTER})), POSTER)

    def test_a_vimeo_link_has_no_thumbnail_of_its_own(self):
        self.assertEqual(card(page([VIMEO, HERO])), HERO)
        self.assertEqual(card(page([VIMEO])), AUTOMATIC)
        self.assertEqual(card(page([VIMEO], posters={VIMEO: POSTER})), POSTER)

    def test_a_poster_for_another_entry_is_not_borrowed(self):
        self.assertEqual(card(page([FILM, HERO], posters={"https://videos.example/v/other.mp4": POSTER})), HERO)


@unittest.skipUnless(NODE, "node is not installed")
class OtherKindsOfPageTests(unittest.TestCase):
    def test_a_listicle_keeps_no_hero_and_shows_its_offers_picture(self):
        """Its hero is bound to the slide in view, so the builder stores none (`heroOverride`)."""
        self.assertEqual(card(page(None, extra={"goal": "listicle"})), AUTOMATIC)

    def test_an_ordinary_product_page_that_was_never_customised_is_unchanged(self):
        """Made by the builder: social image and offer image are one address, and there is no stored hero
        or the stored hero is that same address. Before and after, the same picture."""
        same = "https://images.example/products/p/small.webp"
        for images in (None, [], [same]):
            with self.subTest(images=images):
                self.assertEqual(card(page(images, social=same), automatic=same), same)

    def test_a_storefront_keeps_its_logo_rule(self):
        block = LANDING.split("function pageImage(page) {", 1)[1].split("\n}\n", 1)[0]
        self.assertLess(block.index("if (isStoreMarkPage(page)) {"), block.index("pageCardImage("))
        self.assertIn('find((s) => s && s.type === "brand_hero")?.logo_url || "";', block)

    def test_nothing_is_written(self):
        for banned in ("apiRequest", "fetch(", ".value =", "seo.image =", "method:"):
            self.assertNotIn(banned, MEDIA)
        block = LANDING.split("function pageImage(page) {", 1)[1].split("\n}\n", 1)[0]
        self.assertNotIn("apiRequest", block)
        self.assertNotIn(" = pageCardImage", block)


class WhatIsStoredDoesNotChangeTests(unittest.TestCase):
    """The card's function was also what the editor fell back to for a page's social image when loading
    it. The card changed; that must not, or the next save would store the hero as `seo.image`."""

    def test_the_editor_no_longer_borrows_the_cards_function_for_the_social_image(self):
        self.assertIn("seo_image: page.seo?.image || inheritedSocialImage(page),", LANDING)
        self.assertNotIn("|| pageImage(page)", LANDING)

    def test_nor_for_the_hero_it_seeds_on_a_page_that_has_no_hero_element(self):
        """A page with no hero list at all opens with one seeded from the social image, else the offer's.
        Seeding it from the card's rule would be circular, and would store a different picture."""
        self.assertIn('hero_media_text: (heroMedia.images || [page.seo?.image || inheritedSocialImage(page)]'
                      '.filter(Boolean)).join("\\n"),', LANDING)

    def test_the_two_places_that_show_a_page_as_a_card_use_the_card_rule(self):
        """The list, and the picker that chooses a page to promote. Both only display."""
        template = LANDING.split("<script setup>", 1)[0]
        self.assertEqual(template.count("pageImage(page)"), 7)
        self.assertIn(':image="pageImage(page)"', template)

    def test_the_inherited_social_image_is_what_it_always_was(self):
        """Storefront: the logo. Otherwise the offer's image. Never the hero."""
        block = LANDING.split("function inheritedSocialImage(page) {", 1)[1].split("\n}\n", 1)[0]
        self.assertEqual([line.strip() for line in block.strip().splitlines()], [
            "if (isStorefrontPage(page)) {",
            'return (page.sections || []).find((s) => s && s.type === "brand_hero")?.logo_url || "";',
            "}",
            "const offer = offers.value.find((item) => item.offer_id === page.offer_id);",
            'return offerImage(offer) || "";',
        ])

    def test_the_save_writes_the_social_image_as_before(self):
        self.assertIn("image: builder.seo_image || previewHeroImage.value,", LANDING)
        self.assertIn('const previewHeroImage = computed(() => heroMediaList.value[0] || offerImage(builderOffer.value) || "");', LANDING)

    def test_the_card_is_the_only_caller_of_the_card_rule(self):
        self.assertEqual(LANDING.count("pageCardImage("), 1)
        script = LANDING.split("<script setup>", 1)[1]
        self.assertEqual(script.count("pageImage(page)"), 1, "its own definition, and nothing else in the script")


class TheCardAndTheFieldAskTheSameQuestionTests(unittest.TestCase):
    def test_the_card_uses_the_shared_rule_with_the_offers_image_as_the_automatic_hero(self):
        block = LANDING.split("function pageImage(page) {", 1)[1].split("\n}\n", 1)[0]
        self.assertIn("return pageCardImage(page, offerImage(offer));", block)
        self.assertNotIn("page.seo?.image ||", block)
        self.assertIn('import { pageCardImage, showsStoreMark } from "../composables/heroMedia";', LANDING)

    def test_the_automatic_hero_is_the_one_the_editor_already_resolves(self):
        """`previewHeroImage` falls back to `offerImage(builderOffer)`; the card uses the same function."""
        self.assertIn('heroMediaList.value[0] || offerImage(builderOffer.value) || ""', LANDING)

    def test_the_media_field_draws_its_thumbnails_with_the_same_function(self):
        self.assertIn('import { VIDEO_LINK, isEmbed, isVideo, mediaThumb } from "../../composables/heroMedia";', FIELD)
        self.assertIn("return mediaThumb(url, props.posters);", FIELD)
        for moved in ("const VIDEO_EXTENSIONS", "const VIDEO_LINK", "function isVideo(", "function isEmbed(",
                      "function youtubeId("):
            self.assertNotIn(moved, FIELD, "one definition, in composables/heroMedia.js")

    def test_the_kinds_of_video_are_the_renderers(self):
        extensions = json.loads(MEDIA.split("export const VIDEO_EXTENSIONS = ", 1)[1].split(";", 1)[0])
        for extension in extensions:
            self.assertIn(f'"{extension}"', RENDERER.split("def is_video_url", 1)[0][-1500:] +
                          RENDERER.split("def is_video_url", 1)[1][:600])

    @unittest.skipUnless(NODE, "node is not installed")
    def test_what_the_field_drew_before_it_draws_now(self):
        """The move changed where the code lives, not what it answers."""
        entries = [{"url": HERO}, {"url": FILM}, {"url": FILM, "posters": {FILM: POSTER}}, {"url": YOUTUBE},
                   {"url": "https://youtu.be/dQw4w9WgXcQ"}, {"url": VIMEO}, {"url": VIMEO, "posters": {VIMEO: POSTER}},
                   {"url": ""}, {"url": "https://www.youtube.com/watch?v=x"}]
        out = run(thumbs=entries)
        self.assertEqual(out["thumbs"], [HERO, "", POSTER, "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg",
                                         "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg", "", POSTER, "", ""])
        self.assertEqual([k["video"] for k in out["kinds"]], [False, True, True, False, False, False, False, False, False])
        self.assertEqual([k["embed"] for k in out["kinds"]], [False, False, False, True, True, True, True, False, True])


if __name__ == "__main__":
    unittest.main()
