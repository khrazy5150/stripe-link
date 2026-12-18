"""A product's OWN size, distinct from the box it ships in.

`fulfillment.dimensions` has always been the BOX — ProductVariantsField heads it "Package Dimensions" and
its docstring calls it "the box the thing ships in", and the default 10x8x4 is box-shaped. That works for a
single-item order and is exactly why a bundle cannot be packed: three products each declaring a box do not
compose, because boxes do not add.

So item_dimensions is ADDED rather than the existing field being reinterpreted. Every stored value out
there is a box; reading them as item sizes would choose a box big enough to hold a box and oversize every
parcel.
"""
import json
import pathlib
import unittest

from stripe_link.domain.documents import DocumentValidationError, validate_product_document
from stripe_link.domain.shipping import packable_items
from stripe_link.domain.shipping_packing import pack

ROOT = pathlib.Path(__file__).resolve().parents[1]
DASH = ROOT / "dashboard" / "src"
BOXES = [{"name": "medium", "length": 12, "width": 10, "height": 6, "empty_weight": 0.3}]


def _product(**fulfillment):
    base = {"requires_shipping": True, "ship_from": None, "weight_lb": 1,
            "dimensions": {"length_in": 10, "width_in": 8, "height_in": 4}}
    return {"fulfillment": {**base, **fulfillment}}


class ValidationTests(unittest.TestCase):
    """Through the real entry point with a real fixture, so a failure is THIS rule failing rather than an
    unrelated required field missing from a hand-built product."""

    FIXTURE = json.loads((ROOT / "schemas/examples/product-simple-coffee.json").read_text(encoding="utf-8"))

    def _product_with(self, item_dimensions):
        product = json.loads(json.dumps(self.FIXTURE))
        product["fulfillment"]["item_dimensions"] = item_dimensions
        return product

    def test_the_fixture_is_valid_to_begin_with(self):
        # Guards the guard: if the fixture stopped validating, every refusal below would pass for the
        # wrong reason.
        validate_product_document(json.loads(json.dumps(self.FIXTURE)))

    def test_item_dimensions_are_optional(self):
        # A tenant who only ever ships one thing at a time never needs them.
        self.assertNotIn("item_dimensions", self.FIXTURE["fulfillment"])

    def test_a_complete_item_size_is_accepted(self):
        validate_product_document(self._product_with({"length_in": 4, "width_in": 4, "height_in": 5}))

    def test_absent_sides_mean_unmeasured_and_are_allowed(self):
        validate_product_document(self._product_with({"length_in": None, "width_in": None, "height_in": None}))

    def test_zero_is_refused_rather_than_treated_as_unknown(self):
        """A zero-sized item fits anything and would quietly choose a box far too small for what is
        actually in it. The message names the field, or a tenant cannot tell which number is wrong."""
        with self.assertRaises(DocumentValidationError) as caught:
            validate_product_document(self._product_with({"length_in": 0, "width_in": 4, "height_in": 5}))
        self.assertIn("item_dimensions.length_in", str(caught.exception))

    def test_junk_is_refused_by_name_too(self):
        with self.assertRaises(DocumentValidationError) as caught:
            validate_product_document(self._product_with({"length_in": "big", "width_in": 4, "height_in": 5}))
        self.assertIn("item_dimensions.length_in", str(caught.exception))

    def test_a_non_object_is_refused(self):
        with self.assertRaises(DocumentValidationError):
            validate_product_document(self._product_with("4x4x5"))


class PackablesTests(unittest.TestCase):
    PRODUCTS = {
        "jar": _product(item_dimensions={"length_in": 4, "width_in": 4, "height_in": 5}),
        "ebook": {"fulfillment": {"requires_shipping": False, "weight_lb": None,
                                  "dimensions": {"length_in": None, "width_in": None, "height_in": None}}},
        "unmeasured": _product(),
    }

    def test_a_download_is_not_a_parcel(self):
        items = packable_items([{"product_id": "ebook", "quantity": 1}], self.PRODUCTS)
        self.assertEqual(items, [])

    def test_one_item_with_a_known_size_is_now_PACKED_not_boxed_as_declared(self):
        """CHANGED 2026-09-24 by the item/box inversion.

        This used to assert that a declared box is never second-guessed for a lone item. That made the
        BOX the primary fact and left the catalog unreachable for most orders. A tenant who genuinely
        knows their operation now says so with `ships_alone` rather than having it inferred from the
        presence of a box — see the test below.
        """
        parcels = pack(packable_items([{"product_id": "jar", "quantity": 1}], self.PRODUCTS), BOXES)

        self.assertEqual(parcels[0]["strategy"], "packed")

    def test_a_ships_alone_product_still_uses_its_declared_box(self):
        products = {**self.PRODUCTS}
        products["jar"] = {**products["jar"],
                           "fulfillment": {**products["jar"]["fulfillment"], "ships_alone": True}}
        parcels = pack(packable_items([{"product_id": "jar", "quantity": 1}], products), BOXES)

        self.assertEqual(parcels[0]["strategy"], "declared")
        self.assertEqual((parcels[0]["length"], parcels[0]["width"], parcels[0]["height"]), (10.0, 8.0, 4.0))

    def test_an_UNMEASURED_product_now_yields_NO_parcel(self):
        """**The migration promise was withdrawn on 2026-10-01, deliberately.**

        It used to read: *a product stored before item dimensions existed falls back to its declared box
        and nothing about its parcel changes.* That quietness was the bug. The declared box was a leftover
        default -- dev data carried the identical 10x8x4 @ 1 lb on a paint set, a shaker bottle and whey
        protein -- and it was being rated and charged: a real buyer paid $6.57 for a parcel nobody had
        measured.

        No measurements now means no parcel, which callers turn into free shipping rather than a price
        nobody can stand behind (plans/SHIPPING_BEYOND_THE_FIRST_SALE.md P0a).
        """
        parcels = pack(packable_items([{"product_id": "unmeasured", "quantity": 1}], self.PRODUCTS), BOXES)

        self.assertEqual(parcels, [])

    def test_several_items_pack_into_one_box_now_that_sizes_exist(self):
        parcels = pack(packable_items([{"product_id": "jar", "quantity": 3}], self.PRODUCTS), BOXES)
        self.assertEqual(len(parcels), 1)
        self.assertEqual(parcels[0]["strategy"], "packed")

    def test_an_unmeasured_product_falls_back_rather_than_guessing(self):
        # No item size, so the order ships as separate parcels — over-estimating, which is the safe way.
        parcels = pack(packable_items([{"product_id": "jar", "quantity": 1},
                                       {"product_id": "unmeasured", "quantity": 1}], self.PRODUCTS), BOXES)
        self.assertEqual({p["strategy"] for p in parcels}, {"per_item"})

    def test_quantity_reaches_the_packer(self):
        items = packable_items([{"product_id": "jar", "quantity": 4}], self.PRODUCTS)
        self.assertEqual(items[0]["quantity"], 4)


class FormTests(unittest.TestCase):
    FIELD = (DASH / "components/products/ProductVariantsField.vue").read_text(encoding="utf-8")
    STORE = (DASH / "stores/products.js").read_text(encoding="utf-8")
    PAGE = (DASH / "components/products/ProductWizard.vue").read_text(encoding="utf-8")
    # What a new form starts as, and how a stored product is read back into one.
    SHAPE = (DASH / "composables/productForm.js").read_text(encoding="utf-8")

    def test_the_two_sections_are_distinguishable(self):
        """Both are numbers in inches. Unlabelled, a tenant cannot tell which is which — and the wrong one
        silently oversizes every parcel.

        RELABELLED 2026-09-24. "Package Dimensions" led, which is what made the box look like the primary
        fact; it is now "Shipping Box" and sits behind the item's own size.
        """
        self.assertIn("Product measurements", self.FIELD)   # was "Size & Weight" until Stage 5
        self.assertIn("Shipping Box", self.FIELD)
        self.assertIn("The product itself, out of any packaging", self.FIELD)

    def test_the_wizard_asks_for_the_item_and_NOT_the_box(self):
        """Split by WHEN the knowledge exists. The item is measurable with the product in front of you;
        which box an order needs is learned from real orders, and asking at creation invites a guess that
        then hardens into the number the packer trusts."""
        self.assertIn("""surface === 'edit'""", self.FIELD)
        self.assertIn('surface="wizard"', self.PAGE)
        self.assertIn('surface="edit"', self.PAGE)

    def test_the_item_block_asks_for_a_weight_of_its_own(self):
        """Without it the packer sums the PACKED weight per item and then adds the shared box, billing the
        cardboard once per item — about 15% over on three."""
        self.assertIn("form.item_weight_lb", self.FIELD)
        self.assertIn("item_weight_lb", self.STORE)

    def test_compressible_and_ships_alone_default_OFF(self):
        """Rigid is the safe assumption — a jar mis-flagged as soft is refused at the counter after the
        label is paid for — and a declared box that is not opted into must not swallow the order."""
        self.assertIn("compressible: false", self.SHAPE)
        self.assertIn("ships_alone: false", self.SHAPE)

    def test_item_size_is_marked_optional(self):
        self.assertIn("field-optional", self.FIELD)

    def test_the_item_size_has_no_default(self):
        """10x8x4 is a reasonable guess at a BOX and a meaningless guess at a product. A guessed item size
        would pick a box for contents nobody measured."""
        self.assertIn("item_length_in: null", self.SHAPE)
        self.assertNotIn("item_length_in: 10", self.SHAPE)
        self.assertNotIn("item_length_in: 10", self.PAGE)

    def test_a_partial_item_size_is_not_saved(self):
        # Half a measurement packs against a box chosen from an incomplete shape.
        block = self.STORE.split("function itemDimensions(", 1)[1][:400]
        self.assertIn("every((value) => Number.isFinite(value) && value > 0)", block)
        self.assertIn("return null", block)

    def test_editing_a_product_without_one_leaves_the_field_blank(self):
        self.assertIn("itemDimensions.length_in ?? null", self.SHAPE)


if __name__ == "__main__":
    unittest.main()
