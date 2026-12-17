"""The after-registration offer's image has three modes, and moving between them leaves nothing behind
(plans/WEBINAR_SALES.md §24.11).

    custom   the offer's own image
    product  the associated product's image; a previous custom image never overrides it
    none     no image, whatever was set before

Two halves are covered, for all six directions:

* the EDITOR (dashboard/src/components/Offers.vue): what a click turns the form into, what the save
  sends, and what a reload shows again. Its own functions are lifted out of the component and run in
  Node, so this tests the code that ships and not a copy of it;
* the SERVER and the PAGE: what is accepted, and what the rendered offer shows.

It also pins what the setting must never touch: the offer's hero image, which is what the Offers and
Landing Pages cards show.
"""

from __future__ import annotations

import itertools
import json
import pathlib
import re
import shutil
import subprocess
import unittest

from stripe_link.domain.documents import validate_offer_document
from stripe_link.domain.funnels import post_registration_image
from tests.test_post_registration_island import OFFER, PRODUCTS, render

NODE = shutil.which("node")
OFFERS_VUE = (pathlib.Path(__file__).resolve().parents[1] / "dashboard/src/components/Offers.vue").read_text(
    encoding="utf-8")

PRODUCT_IMAGE = "https://cdn.example.com/a/kit/medium.webp"
CUSTOM_IMAGE = "https://cdn.example.com/a/own/custom_1600x1200_ab12.webp"
HERO_IMAGE = "https://cdn.example.com/a/hero/small.webp"
PICTURED = {"prod_kit": {**PRODUCTS["prod_kit"], "images": [PRODUCT_IMAGE]}}

MODES = ("custom", "product", "none")
TRANSITIONS = [pair for pair in itertools.permutations(MODES, 2)]

# What the editor stores for each mode. "product" is stored as ABSENCE, so an offer nobody configured
# and one switched back to the product's image are the same document.
STORED = {
    "custom": {"image": "custom", "image_url": CUSTOM_IMAGE},
    "product": None,
    "none": {"image": "none"},
}


def stored_offer(mode: str, *, hero: str | None = HERO_IMAGE) -> dict:
    presentation = {"headline": "Class", **({"hero_image_url": hero} if hero else {})}
    if STORED[mode] is not None:
        presentation["post_registration"] = dict(STORED[mode])
    return {**OFFER, "presentation": presentation}


def shown(markup: str) -> str:
    """The one image the rendered offer shows, or "" for a text-only offer."""
    found = re.findall(r'<img[^>]*src="([^"]+)"', markup)
    assert len(found) <= 1, found
    return found[0] if found else ""


EXPECTED_ON_THE_PAGE = {"custom": "/a/own/", "product": "/a/kit/", "none": ""}


class EveryDirectionOnThePageTests(unittest.TestCase):
    def test_there_are_six_directions(self):
        self.assertEqual(len(TRANSITIONS), 6)

    def test_the_page_shows_the_mode_it_was_last_saved_with(self):
        for before, after in TRANSITIONS:
            with self.subTest(transition=f"{before} -> {after}"):
                self.assertIn(EXPECTED_ON_THE_PAGE[before] or "sl-pr-offer",
                              render(offer=stored_offer(before), products=PICTURED))
                saved = stored_offer(after)
                image = shown(render(offer=saved, products=PICTURED))
                if after == "none":
                    self.assertEqual(image, "")
                else:
                    self.assertIn(EXPECTED_ON_THE_PAGE[after], image)
                self.assertNotIn("/a/hero/", image)

    def test_a_custom_image_left_in_the_document_never_overrides_product_or_none(self):
        """The editor does not send one, but the rule must not depend on that: a document written by
        anything else may still carry the old address beside the new mode."""
        for mode, expected in (("product", "/a/kit/"), ("none", "")):
            with self.subTest(mode=mode):
                offer = {**OFFER, "presentation": {"post_registration": {"image": mode, "image_url": CUSTOM_IMAGE}}}
                validate_offer_document(_complete(offer))
                image = shown(render(offer=offer, products=PICTURED))
                self.assertNotIn("/a/own/", image)
                self.assertEqual(bool(image), bool(expected))
                if expected:
                    self.assertIn(expected, image)

    def test_every_stored_shape_is_accepted(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                validate_offer_document(_complete(stored_offer(mode)))

    def test_the_product_and_its_prices_are_only_read(self):
        before = json.dumps(PICTURED, sort_keys=True)
        for before_mode, after_mode in TRANSITIONS:
            render(offer=stored_offer(before_mode), products=PICTURED)
            render(offer=stored_offer(after_mode), products=PICTURED)
        self.assertEqual(json.dumps(PICTURED, sort_keys=True), before)


class TheHeroImageIsNotItsBusinessTests(unittest.TestCase):
    """The Offers and Landing Pages cards show the offer's hero image. Neither direction may leak."""

    def test_the_offers_hero_never_illustrates_the_after_registration_offer(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                found = {"product": PICTURED["prod_kit"], "price": PICTURED["prod_kit"]["prices"][0]}
                self.assertNotIn("/a/hero/", post_registration_image(stored_offer(mode), found))

    def test_an_unpictured_product_does_not_borrow_the_hero(self):
        self.assertEqual(shown(render(offer=stored_offer("product"), products=PRODUCTS)), "")

    def test_the_rendered_offer_is_the_same_with_or_without_a_hero(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                self.assertEqual(render(offer=stored_offer(mode), products=PICTURED),
                                 render(offer=stored_offer(mode, hero=None), products=PICTURED))

    def test_the_cards_thumbnail_does_not_read_the_setting(self):
        card = OFFERS_VUE.split("function offerImage(offer) {")[1].split("\n}\n")[0]
        self.assertNotIn("post_registration", card)
        self.assertNotIn("after_registration", card)
        self.assertIn("presentation?.hero_image_url", card)

    def test_the_saved_hero_does_not_read_the_setting(self):
        """The hero is derived from the offer's first landing item on every save -- an existing rule,
        and the reason a fixture whose landing product had no image lost its thumbnail (§24.11). It is
        pinned here so that it stays independent of the after-registration choice."""
        primary = OFFERS_VUE.split("function primaryOfferItemDisplay() {")[1].split("\n}\n")[0]
        self.assertNotIn("after_registration", primary)
        self.assertNotIn("registrationAddOn", primary)
        self.assertIn("hero_image_url: primary.image || undefined,", OFFERS_VUE)


def _complete(offer: dict) -> dict:
    return {
        "schema_version": "2026-05-29", "document_type": "offer", "tenant_id": "t1", "offer_id": "off_1",
        "name": "X", "product_intent": "transaction", "stripe_mode": "test", "status": "active",
        "items": [{"product_id": "p1", "price_id": "pr1", "quantity": 1}],
        "discount": {"mode": "none"}, "checkout": {"mode": "payment"},
        "presentation": offer["presentation"],
    }


# ---------------------------------------------------------------------------------------------------------
# The editor's own code, run in Node
# ---------------------------------------------------------------------------------------------------------

def _function(name: str) -> str:
    match = re.search(r"^function " + name + r"\(.*?^}\n", OFFERS_VUE, re.S | re.M)
    assert match, f"{name} is no longer a top-level function of Offers.vue"
    return match.group(0)


def _load_mapping() -> str:
    start = OFFERS_VUE.index("  const storedAfterRegistration = offer.presentation?.post_registration || {};")
    end = OFFERS_VUE.index("  form.image_dims = { ...(offer.image_dims || {}) };", start)
    return OFFERS_VUE[start:end] + "  form.image_dims = { ...(offer.image_dims || {}) };\n"


HARNESS = """
const form = { after_registration: { image: 'product', image_url: '', image_crop: null }, image_dims: {} };
const registrationAddOns = { value: [{ product_id: 'prod_kit' }] };
%(functions)s
function load(offer) {
%(load)s
}
// The save, as the component's payload builder does it: the setting, and dimensions only for ITS image.
function save(hero) {
  const afterRegistration = buildAfterRegistrationPresentation();
  const dims = {};
  for (const url of (afterRegistration && afterRegistration.image_url ? [afterRegistration.image_url] : [])) {
    const base = url.slice(0, url.lastIndexOf('/'));
    if (form.image_dims[base]) dims[base] = form.image_dims[base];
  }
  const presentation = { headline: 'Class', hero_image_url: hero };
  if (afterRegistration !== undefined) presentation.post_registration = afterRegistration;
  const offer = { presentation };
  if (Object.keys(dims).length) offer.image_dims = dims;
  return JSON.parse(JSON.stringify(offer));
}
const CUSTOM = %(custom)s; const HERO = %(hero)s;
const choose = {
  custom: () => { form.image_dims[CUSTOM.slice(0, CUSTOM.lastIndexOf('/'))] = [1600, 1200]; setAfterRegistrationImage(CUSTOM); },
  product: () => useProductImageAfterRegistration(),
  none: () => clearAfterRegistrationImage(),
};
const out = [];
for (const [before, after] of %(transitions)s) {
  load({ presentation: { hero_image_url: HERO } });
  choose[before]();
  const first = save(HERO);
  load(first);                                   // the dashboard reloaded
  const shownBefore = JSON.parse(JSON.stringify(form.after_registration));
  choose[after]();
  const second = save(HERO);
  load(second);                                  // and reloaded again
  out.push({ before, after, first, second, shownBefore, shownAfter: JSON.parse(JSON.stringify(form.after_registration)) });
}
// An offer with no after-registration product sends nothing at all.
registrationAddOns.value = [];
load({ presentation: { hero_image_url: HERO } });
out.push({ ordinary: save(HERO) });
console.log(JSON.stringify(out));
"""


@unittest.skipIf(NODE is None, "node is not installed; cannot run the editor's JavaScript")
class EveryDirectionInTheEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        script = HARNESS % {
            "functions": "\n".join(_function(name) for name in (
                "setAfterRegistrationImage", "useProductImageAfterRegistration",
                "clearAfterRegistrationImage", "buildAfterRegistrationPresentation")),
            "load": _load_mapping(),
            "custom": json.dumps(CUSTOM_IMAGE), "hero": json.dumps(HERO_IMAGE),
            "transitions": json.dumps(TRANSITIONS),
        }
        done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
        assert done.returncode == 0, done.stderr
        cls.runs = json.loads(done.stdout)
        cls.transitions = [run for run in cls.runs if "before" in run]

    def test_all_six_directions_ran(self):
        self.assertEqual({(run["before"], run["after"]) for run in self.transitions}, set(TRANSITIONS))

    def test_the_save_sends_exactly_the_chosen_mode(self):
        for run in self.transitions:
            with self.subTest(transition=f"{run['before']} -> {run['after']}"):
                sent = run["second"]["presentation"].get("post_registration")
                self.assertEqual(sent, STORED[run["after"]])
                validate_offer_document(_complete({"presentation": run["second"]["presentation"]}))

    def test_a_previous_custom_image_is_not_sent_with_product_or_none(self):
        for run in self.transitions:
            if run["before"] != "custom":
                continue
            with self.subTest(transition=f"custom -> {run['after']}"):
                self.assertNotIn(CUSTOM_IMAGE, json.dumps(run["second"]))
                self.assertNotIn("image_dims", run["second"])

    def test_a_reload_shows_the_mode_that_was_saved(self):
        for run in self.transitions:
            with self.subTest(transition=f"{run['before']} -> {run['after']}"):
                self.assertEqual(run["shownBefore"]["image"], run["before"])
                self.assertEqual(run["shownAfter"]["image"], run["after"])
                self.assertEqual(run["shownAfter"]["image_url"], CUSTOM_IMAGE if run["after"] == "custom" else "")

    def test_what_the_editor_saved_is_what_the_page_shows(self):
        for run in self.transitions:
            with self.subTest(transition=f"{run['before']} -> {run['after']}"):
                image = shown(render(offer={**OFFER, "presentation": run["second"]["presentation"]}, products=PICTURED))
                expected = EXPECTED_ON_THE_PAGE[run["after"]]
                self.assertEqual(bool(image), bool(expected))
                if expected:
                    self.assertIn(expected, image)

    def test_the_hero_is_the_same_through_every_direction(self):
        for run in self.transitions:
            with self.subTest(transition=f"{run['before']} -> {run['after']}"):
                self.assertEqual(run["first"]["presentation"]["hero_image_url"], HERO_IMAGE)
                self.assertEqual(run["second"]["presentation"]["hero_image_url"], HERO_IMAGE)

    def test_an_ordinary_offer_sends_no_setting_and_no_dimensions(self):
        ordinary = self.runs[-1]["ordinary"]
        self.assertNotIn("post_registration", ordinary["presentation"])
        self.assertNotIn("image_dims", ordinary)
        self.assertEqual(ordinary["presentation"]["hero_image_url"], HERO_IMAGE)


if __name__ == "__main__":
    unittest.main()
