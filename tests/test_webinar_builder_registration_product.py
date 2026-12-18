"""The registration product is made with no visit to the product wizard (plans/WEBINAR_SALES.md §8.3):
the builder hands the products store a form and the store builds the document, as it does for every
product. Here the store that SHIPS is bundled and run, and what it builds from the builder's form is
given to the server's validator -- so this is the real document, not a stand-in for it.
"""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

from stripe_link.domain.documents import validate_product_document

ROOT = pathlib.Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
ROLLDOWN = ROOT / "dashboard/node_modules/.bin/rolldown"


@unittest.skipUnless(NODE and ROLLDOWN.exists(), "node and the dashboard's bundler are needed")
class RegistrationProductTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as folder:
            bundle = pathlib.Path(folder) / "bundle.mjs"
            built = subprocess.run([str(ROLLDOWN), str(ROOT / "tests/webinar_builder_product_entry.mjs"), "--file", str(bundle),
                                    "--format", "esm", "--platform", "node"], capture_output=True, text=True,
                                   cwd=ROOT / "dashboard", check=False)
            assert built.returncode == 0, built.stderr[-2000:]
            ran = subprocess.run([NODE, str(ROOT / "tests/webinar_builder_product_run.mjs"), str(bundle)],
                                 capture_output=True, text=True, check=False)
            assert ran.returncode == 0, ran.stderr[-2000:]
        cls.out = json.loads(ran.stdout)

    def test_the_store_builds_a_valid_free_registration_product(self):
        product = self.out["first"]
        validate_product_document(product)
        self.assertEqual((product["product_intent"], product["product_type"]), ("lead_gen", "digital"))
        self.assertEqual(product["name"], "Build a newsletter")
        self.assertEqual(product["images"], ["https://cdn.example.com/a/cover/medium.webp"])
        self.assertEqual([price["unit_amount"] for price in product["prices"]], [0])

    def test_it_registers_people_for_this_webinar_with_name_and_email(self):
        capture = self.out["first"]["lead_capture"]
        self.assertEqual((capture["action"], capture["event_id"]), ("register_event", self.out["event_id"]))
        self.assertEqual([field["name"] for field in capture["fields"]], ["name", "email"])

    def test_it_takes_no_payment_so_the_dashboard_asks_for_no_stripe_sync(self):
        # products.js syncs only a `canonical` product after saving it.
        self.assertIs(self.out["first"]["canonical"], False)

    def test_repeating_the_step_rewrites_the_same_product_and_price(self):
        first, again = self.out["first"], self.out["again"]
        validate_product_document(again)
        self.assertEqual(again["product_id"], first["product_id"])
        self.assertEqual(again["prices"][0]["price_id"], first["prices"][0]["price_id"])
        self.assertEqual(again["default_price_id"], first["default_price_id"])
        self.assertEqual(again["name"], "Build a newsletter, renamed")

    def test_what_the_products_own_editor_added_is_kept(self):
        again = self.out["again"]
        self.assertIn("kept", again["tags"])
        # The cover was removed in the builder; the image added in the product's editor stays.
        self.assertEqual(again["images"], ["https://cdn.example.com/a/second/medium.webp"])
        self.assertEqual(again["lead_capture"]["event_id"], self.out["event_id"])


if __name__ == "__main__":
    unittest.main()
