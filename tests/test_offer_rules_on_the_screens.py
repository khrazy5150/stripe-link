"""Three rules, walked on the REAL screens in a browser (tests/picker_harness.py).

- A service with no price cannot be put on an offer, and one that somehow is on it is never left out in
  silence. A free service (a price of zero) is an ordinary service.
- A registration offer has ONE After registering product. A second cannot be chosen, applied or saved.
- An offer with services is not copied to the other mode, and neither is anything that came with it:
  not from the Landing Pages screen (one page) and not from the Sites screen (a whole Site).

The rules themselves are tested without a browser (tests/test_offer_compatibility.py,
tests/test_environment_copy_js.py). These are the screens: what a tenant can click, what they are told,
and what reaches the API. plans/WEBINAR_SALES.md §26.119.
"""

import unittest

from tests import picker_harness as harness

SIZES = {"desktop": (1440, 900), "phone": (390, 844)}
NO_PRICE = ("This service has no price, so it cannot be sold. Add a price to it in Services first. "
            "A free service needs a price of zero.")
NO_PRICE_CARD = "No price set. Add a price to this service in Services first"
NO_PRICE_ON_SAVE = ("An Unpriced Service has no price, so it cannot be sold. Add a price to it in Services, or remove it "
                    "from the offer. A free service needs a price of zero.")
ONE_ONLY = "A registration offer can have only one After registering product. Take one out before adding another."
ONE_ONLY_CARD = "A registration offer can have only one After registering product"


def tearDownModule():
    harness.close()


class Walked(unittest.TestCase):
    WALKS = ()

    @classmethod
    def setUpClass(cls):
        harness.prewarm([("offers", walk, "rules", size) for walk in cls.WALKS for size in SIZES.values()])
        cls.walks = {walk: {name: harness.run("offers", walk, "rules", size) for name, size in SIZES.items()} for walk in cls.WALKS}

    def each(self, walk):
        for name, seen in self.walks[walk].items():
            with self.subTest(window=name):
                self.assertEqual(seen["errors"], [])
                yield seen


@unittest.skipUnless(harness.READY, harness.WHY_NOT)
class AServiceNeedsAPriceInThePickerTests(Walked):
    WALKS = ("rules-services",)

    def test_a_service_with_no_price_cannot_be_chosen_and_says_why_on_the_card(self):
        for seen in self.each("rules-services"):
            self.assertEqual(seen["unpriced"], {"can": False, "reason": NO_PRICE_CARD, "line": "No price set", "tooltip": NO_PRICE_CARD})

    def test_a_free_service_is_an_ordinary_service_with_a_price_of_zero(self):
        for seen in self.each("rules-services"):
            self.assertEqual(seen["free"], {"can": True, "reason": "", "line": "$0.00", "tooltip": "A Free Service"})
            self.assertEqual(seen["priced"], {"can": True, "reason": "", "line": "$50.00", "tooltip": "A Service"})

    def test_clicking_it_chooses_nothing_and_says_why_in_the_dialog(self):
        for seen in self.each("rules-services"):
            self.assertEqual(seen["clicked"], {"pressed": [], "unavailable": 1, "button": "Apply Selection",
                                               "status": "An Unpriced Service: " + NO_PRICE})

    def test_a_search_changes_nothing_about_it(self):
        for seen in self.each("rules-services"):
            self.assertEqual(seen["searched"], {"shown": ["An Unpriced Service"], "can": False})
            self.assertEqual(seen["clickedWhileSearching"]["pressed"], [])
            self.assertEqual(seen["clickedWhileSearching"]["status"], "An Unpriced Service: " + NO_PRICE)

    def test_the_free_and_the_priced_service_join_a_paid_item_and_reach_the_offer(self):
        for seen in self.each("rules-services"):
            # 8 unavailable: the seven registrations, and the service with no price.
            self.assertEqual(seen["chosen"], {"pressed": ["Item 1", "A Service", "A Free Service"], "unavailable": 8,
                                              "button": "3 selected", "status": "", "unpricedStill": False})
            self.assertEqual(seen["applied"]["chips"], ["Item 1", "A Free Service", "A Service"])
            self.assertEqual(seen["applied"]["form"], ["A Service", "A Free Service"])


@unittest.skipUnless(harness.READY, harness.WHY_NOT)
class OneAfterRegisteringProductInThePickerTests(Walked):
    """Item 3 is a registration; Item 4 and Item 8 are paid products with an After registering price."""

    WALKS = ("rules-after",)

    def test_with_a_registration_either_may_be_chosen(self):
        for seen in self.each("rules-after"):
            self.assertEqual(seen["registration"], {"first": True, "second": True})

    def test_with_one_chosen_the_other_is_unavailable_and_its_card_says_why(self):
        for seen in self.each("rules-after"):
            one = seen["one"]
            self.assertEqual((one["pressed"], one["button"], one["status"]), (["Item 3", "Item 4"], "2 selected", ""))
            self.assertEqual((one["second"], one["reason"], one["tooltip"]), (False, ONE_ONLY_CARD, ONE_ONLY_CARD))
            # 41: the 38 ordinary paid items, the three services, and Item 8. Not the six other registrations.
            self.assertEqual(one["unavailable"], 41)

    def test_clicking_the_second_chooses_nothing_and_says_why(self):
        for seen in self.each("rules-after"):
            self.assertEqual(seen["refused"], {"pressed": ["Item 3", "Item 4"], "unavailable": 41, "button": "2 selected", "status": ONE_ONLY})

    def test_a_search_that_hides_what_is_chosen_does_not_hide_the_rule(self):
        for seen in self.each("rules-after"):
            self.assertEqual(seen["hidden"], {"shown": ["Item 8"], "second": False})
            self.assertEqual(seen["refusedWhileHidden"], {"pressed": [], "unavailable": 1, "button": "2 selected", "status": ONE_ONLY})

    def test_taking_the_first_out_lets_the_other_in_and_then_the_first_is_the_second(self):
        for seen in self.each("rules-after"):
            self.assertEqual(seen["released"], {"pressed": ["Item 3"], "unavailable": 40, "button": "1 selected", "status": "", "second": True})
            self.assertEqual(seen["swapped"], {"pressed": ["Item 3", "Item 8"], "unavailable": 41, "button": "2 selected", "status": "",
                                               "first": False, "reason": ONE_ONLY_CARD})
            self.assertEqual(seen["applied"], ["Item 3", "Item 8"])

    def test_two_such_products_with_no_registration_are_two_paid_products_and_the_registration_cannot_join(self):
        for seen in self.each("rules-after"):
            two = seen["twoPaid"]
            self.assertEqual((two["pressed"], two["button"], two["status"]), (["Item 4", "Item 8"], "2 selected", ""))
            self.assertEqual((two["registration"], two["reason"]), (False, ONE_ONLY_CARD))
            self.assertEqual(two["unavailable"], 8)              # the seven registrations and the unpriced service
            self.assertEqual(seen["registrationRefused"]["pressed"], ["Item 4", "Item 8"])
            self.assertEqual(seen["registrationRefused"]["status"], ONE_ONLY)
            self.assertEqual(seen["afterCancel"], ["Item 3", "Item 8"])


@unittest.skipUnless(harness.READY, harness.WHY_NOT)
class SavingAStoredOfferTests(unittest.TestCase):
    """Stored offers opened and saved. Each walk has its own API address, so what it wrote can be counted."""

    WALKS = {"rules-stored-one": "rules-one", "rules-stored-two": "rules-two", "rules-stored-unpriced": "rules-unpriced"}

    @classmethod
    def setUpClass(cls):
        harness.prewarm([("offers", walk, fixture, SIZES["desktop"]) for walk, fixture in cls.WALKS.items()])
        cls.seen = {walk: harness.run("offers", walk, fixture, SIZES["desktop"]) for walk, fixture in cls.WALKS.items()}
        cls.wrote = {walk: harness.writes(fixture) for walk, fixture in cls.WALKS.items()}

    def offers_written(self, walk):
        return [what for resource, what in self.wrote[walk] if resource == "offers"]

    def test_a_registration_with_its_one_after_registering_product_saves_as_it_always_did(self):
        seen = self.seen["rules-stored-one"]
        self.assertEqual((seen["errors"], seen.get("save")), ([], None))
        written = self.offers_written("rules-stored-one")
        self.assertEqual(len(written), 1)
        self.assertEqual((written[0]["id"], written[0]["after_registering"]), ("offer_one_after", ["prod_4"]))

    def test_an_offer_stored_with_two_is_not_saved_and_not_cut_down_to_one(self):
        seen = self.seen["rules-stored-two"]
        self.assertEqual(seen["errors"], [])
        self.assertEqual(seen["save"], {"errors": [ONE_ONLY], "formOpen": True})
        self.assertEqual(seen["opened"]["pressed"], ["Item 3", "Item 4", "Item 8"])
        self.assertEqual((seen["apply"]["open"], seen["apply"]["status"]), (True, ONE_ONLY))
        self.assertEqual((seen["applyWhileHidden"]["open"], seen["applyWhileHidden"]["pressed"], seen["applyWhileHidden"]["status"]),
                         (True, [], ONE_ONLY))

    def test_once_the_tenant_takes_one_out_it_saves_with_the_one_they_kept(self):
        seen = self.seen["rules-stored-two"]
        self.assertEqual(seen["repaired"], {"pressed": ["Item 3", "Item 4"], "unavailable": 41, "button": "2 selected", "status": ""})
        self.assertEqual((seen["applied"], seen["saved"]), (["Item 3", "Item 4"], {"errors": []}))
        # ONE write in the whole walk: the refused Save wrote nothing.
        written = self.offers_written("rules-stored-two")
        self.assertEqual(len(written), 1)
        self.assertEqual(written[0]["after_registering"], ["prod_4"])

    def test_a_service_with_no_price_is_shown_on_the_form_with_what_is_wrong(self):
        seen = self.seen["rules-stored-unpriced"]
        self.assertEqual(seen["errors"], [])
        self.assertEqual(seen["form"]["services"], ["An Unpriced Service"])
        self.assertEqual(seen["form"]["chips"], ["Item 1", "An Unpriced Service"])
        self.assertEqual(seen["form"]["note"], ["This service has no price, so it cannot be sold. Add a price to it in Services, "
                                                "or remove it from the offer. A free service needs a price of zero."])

    def test_it_is_not_saved_without_it_and_not_saved_with_it(self):
        seen = self.seen["rules-stored-unpriced"]
        self.assertEqual(seen["save"], {"errors": [NO_PRICE_ON_SAVE], "formOpen": True})
        # In the picker it is still chosen (so it can be taken out), and Apply refuses while it is.
        self.assertEqual(seen["opened"]["pressed"], ["Item 1", "An Unpriced Service"])
        self.assertTrue(seen["opened"]["chosenCanBeTakenOut"])
        self.assertEqual((seen["apply"]["open"], seen["apply"]["status"]), (True, "An Unpriced Service: " + NO_PRICE))

    def test_taken_off_by_the_tenant_the_offer_saves_without_it(self):
        seen = self.seen["rules-stored-unpriced"]
        self.assertEqual(seen["removed"], {"pressed": ["Item 1"], "unavailable": 8, "button": "1 selected", "status": "", "unpriced": False})
        self.assertEqual((seen["applied"], seen["saved"]), (["Item 1"], {"errors": []}))
        written = self.offers_written("rules-stored-unpriced")
        self.assertEqual(len(written), 1)
        self.assertEqual(written[0]["services"], [])


@unittest.skipUnless(harness.READY, harness.WHY_NOT)
class CopyToTheOtherModeTests(unittest.TestCase):
    """The Landing Pages screen's "Copy to Live" / "Copy to Test", from each mode."""

    REFUSED = {"test": "copy-refused", "live": "copy-refused-live"}
    COPIED = {"test": "copy-ok", "live": "copy-ok-live"}

    @classmethod
    def setUpClass(cls):
        size = SIZES["desktop"]
        harness.prewarm([("pages", "copy-refused", fixture, size) for fixture in cls.REFUSED.values()]
                        + [("pages", "copy-products", fixture, size) for fixture in cls.COPIED.values()])
        cls.refused = {mode: harness.run("pages", "copy-refused", fixture, size) for mode, fixture in cls.REFUSED.items()}
        cls.copied = {mode: harness.run("pages", "copy-products", fixture, size) for mode, fixture in cls.COPIED.items()}

    def test_an_offer_with_a_service_is_refused_in_the_existing_dialog_with_one_button(self):
        told = {"title": "Unable to copy this offer",
                "text": ["This offer contains services that cannot currently be copied between Test and Live modes.",
                         "No products, services or offers have been copied."],
                "list": [], "buttons": ["Close"], "modal": "dialog/true"}
        for mode, seen in self.refused.items():
            with self.subTest(start=mode):
                self.assertEqual(seen["errors"], [])
                self.assertEqual(seen["both"], told)          # a product and a service
                self.assertEqual(seen["service"], told)       # a service alone
                self.assertTrue(seen["closed"])

    def test_a_refused_copy_writes_nothing_at_all(self):
        for mode, fixture in self.REFUSED.items():
            with self.subTest(start=mode):
                self.assertEqual(harness.writes(fixture), [])

    def test_a_refused_copy_does_not_even_look_at_the_target_mode(self):
        # The check comes before the pre-flight read of the target page.
        for mode, fixture in self.REFUSED.items():
            with self.subTest(start=mode):
                reads = [path for method, address, path, _ in harness.calls() if method == "GET" and address == fixture]
                self.assertEqual([path for path in reads if path.startswith("pages/")], [])

    def test_a_product_only_offer_is_copied_whole_to_the_other_mode_from_each_mode(self):
        for mode, fixture in self.COPIED.items():
            target = "live" if mode == "test" else "test"
            with self.subTest(start=mode):
                seen = self.copied[mode]
                self.assertEqual(seen["errors"], [])
                self.assertEqual(seen["asked"]["title"], f"Copy to {target.capitalize()}?")
                self.assertEqual(seen["asked"]["buttons"], ["Cancel", f"Copy to {target.capitalize()}"])
                self.assertIn("plus its offer and 2 products", seen["asked"]["text"][0])
                self.assertNotIn("services", " ".join(seen["asked"]["text"]))
                # The landing product AND the order bump, then the offer, then the page; all for the target.
                wrote = harness.writes(fixture)
                self.assertEqual([resource for resource, _ in wrote], ["products", "products", "offers", "pages"])
                self.assertEqual(sorted(what["id"] for resource, what in wrote if resource == "products"), ["prod_1", "prod_2"])
                self.assertEqual([what["id"] for resource, what in wrote if resource != "products"], ["offer_plain", "page_plain"])
                # Every request addressed to the target mode, and every catalogue document rewritten for it.
                self.assertEqual({what["mode"] for _, what in wrote}, {target})
                self.assertEqual({what["document_mode"] for resource, what in wrote if resource != "pages"}, {target})


@unittest.skipUnless(harness.READY, harness.WHY_NOT)
class CopyAWholeSiteToTheOtherModeTests(unittest.TestCase):
    """The Sites screen's "Copy to Live" / "Copy to Test": every page a Site serves, with its catalogue."""

    REFUSED = {"test": "siteblocked", "live": "siteblocked-live"}
    COPIED = {"test": "siteplain", "live": "siteplain-live"}
    # The Sites screen reports these two when it starts, with or without this change: a watcher that runs
    # at once and a loader both use a variable declared further down the file. Recorded in
    # plans/WEBINAR_SALES.md §26.119 and not corrected here. Anything ELSE it reports fails these tests.
    KNOWN_AT_START = ("Cannot access 'providerDetected' before initialization",
                      "Cannot access 'managedRestoreTo' before initialization")

    @classmethod
    def setUpClass(cls):
        size = SIZES["desktop"]
        harness.prewarm([("sites", "site-copy-refused", fixture, size) for fixture in cls.REFUSED.values()]
                        + [("sites", "site-copy-products", fixture, size) for fixture in cls.COPIED.values()])
        cls.refused = {mode: harness.run("sites", "site-copy-refused", fixture, size) for mode, fixture in cls.REFUSED.items()}
        cls.copied = {mode: harness.run("sites", "site-copy-products", fixture, size) for mode, fixture in cls.COPIED.items()}

    def assert_nothing_new_went_wrong(self, seen):
        for error in seen["errors"]:
            self.assertTrue(any(known in error for known in self.KNOWN_AT_START), error)

    def test_a_site_with_one_such_offer_is_not_copied_and_the_offers_are_named(self):
        for mode, seen in self.refused.items():
            with self.subTest(start=mode):
                self.assert_nothing_new_went_wrong(seen)
                self.assertEqual(seen["told"], {
                    "title": "Unable to copy this Site",
                    "text": ["2 of its offers contain services that cannot currently be copied between Test and Live modes.",
                             "No products, services, offers, pages or Sites have been copied."],
                    "list": ["A product and a service", "A service alone"], "buttons": ["Close"], "modal": "dialog/true"})
                self.assertTrue(seen["closed"])

    def test_nothing_is_written_not_even_the_page_that_could_have_been_copied(self):
        # The Site also serves a product-only page. It is not copied either: half a Site is not a copy.
        for mode, fixture in self.REFUSED.items():
            with self.subTest(start=mode):
                self.assertEqual(harness.writes(fixture), [])

    def test_a_site_of_product_only_pages_is_copied_whole_from_each_mode(self):
        for mode, fixture in self.COPIED.items():
            target = "live" if mode == "test" else "test"
            with self.subTest(start=mode):
                seen = self.copied[mode]
                self.assert_nothing_new_went_wrong(seen)
                self.assertEqual(seen["asked"]["buttons"], ["Cancel", f"Copy to {target.capitalize()}"])
                self.assertIn("1 page, 1 offer, 2 products", seen["asked"]["text"][0])
                wrote = harness.writes(fixture)
                self.assertEqual([resource for resource, _ in wrote], ["products", "products", "offers", "pages", "sites"])
                self.assertEqual([what["id"] for resource, what in wrote if resource != "products"],
                                 ["offer_plain", "page_plain", "site_plain"])
                self.assertEqual({what["mode"] for _, what in wrote}, {target})


AFTER_ALONE = ("After Only will not appear anywhere in this offer — it is priced only for after registering, "
               "and this offer has no free registration for it to follow")
DOWNSELL_ALONE = ("Downsell Only will not appear anywhere in this offer — it is priced only as a downsell, "
                  "which is offered only when the same product's own upsell is declined")
NO_PRICES = "No Prices will not appear anywhere in this offer — it has no prices yet"


@unittest.skipUnless(harness.READY, harness.WHY_NOT)
class TheUnusedProductWarningTests(unittest.TestCase):
    """The warning under the selected items, on the real Offers screen, creating an offer and editing one.

    It follows what the product DOES in this offer. The author's acceptance found it shown for the After
    registering product of a registration offer, whose only price was After registering
    (plans/WEBINAR_SALES.md §26.133). The rule itself is tests/test_offer_roles.py.
    """

    EDITS = ("roles-edit-registration", "roles-edit-bump", "roles-edit-unused")

    @classmethod
    def setUpClass(cls):
        harness.prewarm([("offers", walk, "roles", SIZES["desktop"]) for walk in ("roles-create",) + cls.EDITS])
        cls.create = harness.run("offers", "roles-create", "roles", SIZES["desktop"])
        walked = {walk: harness.run("offers", walk, "roles", SIZES["desktop"]) for walk in cls.EDITS}
        cls.page_errors = {walk: seen["errors"] for walk, seen in {"roles-create": cls.create, **walked}.items()}
        cls.edit = {walk: {key: seen[key] for key in ("chips", "warnings", "afterSection")} for walk, seen in walked.items()}

    # ---- Create Offer

    def test_a_registration_with_its_after_registering_product_is_not_warned_about(self):
        seen = self.create["registration"]
        self.assertEqual(seen["chips"], ["Item 3", "After Only"])
        self.assertEqual(seen["warnings"], [])
        self.assertTrue(seen["afterSection"])

    def test_the_registration_alone_is_not_warned_about(self):
        self.assertEqual(self.create["registrationAlone"], {"chips": ["Item 3"], "warnings": [], "afterSection": False})

    def test_an_ordinary_paid_offer_with_an_order_bump_is_not_warned_about(self):
        self.assertEqual(self.create["paid"], {"chips": ["Item 1", "Bump Only"], "warnings": [], "afterSection": False})

    def test_products_a_paid_offer_cannot_use_are_each_named_with_the_reason(self):
        seen = self.create["paidWithUnused"]
        self.assertEqual(sorted(seen["chips"]), sorted(["Item 1", "Bump Only", "After Only", "Downsell Only", "No Prices"]))
        self.assertEqual(seen["warnings"], [AFTER_ALONE, DOWNSELL_ALONE, NO_PRICES])
        self.assertFalse(seen["afterSection"])

    def test_the_warning_goes_when_they_are_taken_out(self):
        self.assertEqual(self.create["unusedTakenOut"], {"chips": ["Item 1", "Bump Only"], "warnings": [], "afterSection": False})

    def test_beside_a_registration_only_the_after_registering_product_can_be_chosen(self):
        """The incompatible combinations are refused by the picker, as before; nothing here changed that."""
        self.assertEqual(self.create["besideARegistration"], {"afterOnly": True, "downsellOnly": False, "bumpOnly": False, "noPrices": False})

    def test_the_words_above_the_items_mention_the_after_registering_product(self):
        self.assertIn("A free registration can also include one paid product with an After registering price", self.create["help"])
        self.assertIn("order-bump, upsell or downsell", self.create["help"])

    # ---- Edit Offer

    def test_editing_a_stored_registration_with_an_after_only_product_shows_no_warning(self):
        self.assertEqual(self.edit["roles-edit-registration"], {"chips": ["Item 3", "After Only"], "warnings": [], "afterSection": True})

    def test_editing_a_stored_paid_offer_with_an_order_bump_shows_no_warning(self):
        self.assertEqual(self.edit["roles-edit-bump"], {"chips": ["Item 1", "Bump Only"], "warnings": [], "afterSection": False})

    def test_editing_a_stored_offer_holding_a_product_it_cannot_use_still_warns(self):
        self.assertEqual(self.edit["roles-edit-unused"], {"chips": ["Item 1", "Downsell Only"], "warnings": [DOWNSELL_ALONE], "afterSection": False})

    def test_nothing_was_written_by_looking(self):
        self.assertEqual([what for resource, what in harness.writes("roles")], [])

    def test_no_screen_raised_an_error(self):
        self.assertEqual(self.page_errors, {walk: [] for walk in ("roles-create",) + self.EDITS})


if __name__ == "__main__":
    unittest.main()
