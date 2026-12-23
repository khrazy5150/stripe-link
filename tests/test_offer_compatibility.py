"""What may share an offer: the server's rule, and that the dashboard's is the same rule.

Three layers, each answering a different question:

- `OneListOfCases...`: tests/fixtures/offer_compatibility_cases.json is run against the Python rule, against
  the dashboard's composable (in node) and, stored the way the Offers screen stores a selection, against the
  full validator. A case added there is asked of all three.
- `TheValidator...`: what only the server can know. Which STAGE a thing is at, whether it exists, whose it
  is, which mode it is in, and whether an offer's two shapes agree.
- `EveryWriter...`: each path that stores an offer refuses BEFORE it writes anything
  (POST /offers, AI generation, tip jar provisioning).

plans/WEBINAR_SALES.md §26.117 (the gap) and §26.118 (this).
"""

import copy
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from handlers.offers import handler as offers_handler
from stripe_link.domain.documents import DocumentValidationError
from stripe_link.domain.offer_compatibility import (
    OfferCompatibilityError, catalog_lookups, has_after_registering_price, offer_compatibility_problems,
    product_intent, selection_is_compatible, validate_offer_compatibility,
)
from tests.fakes import FakeDocumentRepository

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "tests" / "fixtures" / "offer_compatibility_cases.json").read_text(encoding="utf-8"))
JS_MODULE = ROOT / "dashboard" / "src" / "composables" / "offerCompatibility.js"
TENANT = "tenant_demo"


def example(name):
    return json.loads((ROOT / "schemas" / "examples" / name).read_text(encoding="utf-8"))


def selection(case):
    """The case's items as catalogue rows, each with its own id."""
    rows = []
    for index, kind in enumerate(case["items"]):
        row = copy.deepcopy(CASES["kinds"][kind])
        is_service = bool(row.pop("service", False))
        row["tenant_id"] = TENANT
        row["service_id" if is_service else "product_id"] = f"{'svc' if is_service else 'prod'}_{index}"
        rows.append(row)
    return rows


def offer_as_the_screen_stores_it(rows):
    """A selection as an offer document, the way Offers.vue lays one out: a registration if anything chosen
    is one; After registering products at `post_registration` on a registration; everything else landing.
    The screen refuses a mixture before it gets this far. This is what it WOULD send if it did not."""
    registration = any(row.get("product_intent") == "lead_gen" for row in rows)
    opportunities = []
    for row in rows:
        ref = {"service_id": row["service_id"]} if "service_id" in row else {"product_id": row["product_id"]}
        after = (registration and "product_id" in row and row.get("product_intent", "transaction") == "transaction"
                 and any(p.get("context") == "post_registration" for p in row["prices"]))
        opportunities.append({**ref, "stage": "post_registration" if after else "landing"})
    return {"tenant_id": TENANT, "offer_id": "offer_case",
            "product_intent": "lead_gen" if registration else "transaction",
            "purchase_opportunities": opportunities}


def lookups(rows):
    products = {row["product_id"]: row for row in rows if "product_id" in row}
    services = {row["service_id"]: row for row in rows if "service_id" in row}
    return {"product_for": products.get, "service_for": services.get}


class OneListOfCasesTests(unittest.TestCase):
    def test_the_list_has_both_answers_and_the_exception(self):
        answers = [case["allowed"] for case in CASES["selections"]]
        self.assertGreaterEqual(answers.count(True), 10)
        self.assertGreaterEqual(answers.count(False), 6)
        self.assertTrue(any(case["allowed"] and set(case["items"]) == {"registration", "paid_with_after_registering_price"}
                            for case in CASES["selections"]))

    def test_the_python_rule_gives_each_case_its_answer(self):
        for case in CASES["selections"]:
            with self.subTest(case["name"]):
                self.assertEqual(selection_is_compatible(selection(case)), case["allowed"])

    def test_the_validator_gives_the_same_answer_once_the_selection_is_stored(self):
        for case in CASES["selections"]:
            with self.subTest(case["name"]):
                rows = selection(case)
                problems = offer_compatibility_problems(offer_as_the_screen_stores_it(rows), **lookups(rows))
                self.assertEqual(problems == [], case["allowed"], problems)

    def test_the_dashboards_rule_gives_each_case_the_same_answer(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        script = f"""
        import {{ selectionIsCompatible }} from {json.dumps(str(JS_MODULE))};
        const selections = {json.dumps([selection(case) for case in CASES["selections"]])};
        console.log(JSON.stringify(selections.map((items) => selectionIsCompatible(items))));
        """
        proc = subprocess.run([node, "--input-type=module", "-e", script],
                              capture_output=True, text=True, cwd=str(ROOT), timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        answers = json.loads(proc.stdout)
        for case, answer in zip(CASES["selections"], answers, strict=True):
            with self.subTest(case["name"]):
                self.assertIs(answer, case["allowed"])

    def test_only_a_PAID_product_with_the_price_is_an_after_registering_product(self):
        """`isRegistrationAddOn` also decides what the Offers screen writes at `post_registration`, so it is
        asked of every kind on its own, on both sides."""
        expected = {kind: kind in CASES["after_registering_products"] for kind in CASES["kinds"]}
        self.assertEqual(sum(expected.values()), 1)
        python = {kind: product_intent(row) == "transaction" and not row.get("service") and has_after_registering_price(row)
                  for kind, row in CASES["kinds"].items()}
        self.assertEqual(python, expected)
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        script = f"""
        import {{ isRegistrationAddOn }} from {json.dumps(str(JS_MODULE))};
        const kinds = {json.dumps(CASES["kinds"])};
        console.log(JSON.stringify(Object.fromEntries(Object.entries(kinds).map(([k, v]) => [k, isRegistrationAddOn(v)]))));
        """
        proc = subprocess.run([node, "--input-type=module", "-e", script],
                              capture_output=True, text=True, cwd=str(ROOT), timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout), expected)

    def test_the_offers_screen_asks_the_composable_and_keeps_no_rule_of_its_own(self):
        screen = (ROOT / "dashboard" / "src" / "components" / "Offers.vue").read_text(encoding="utf-8")
        self.assertIn('from "../composables/offerCompatibility"', screen)
        self.assertNotIn("function selectionIsCompatible(", screen)
        dialog = (ROOT / "dashboard" / "src" / "components" / "shared" / "PickerDialog.vue").read_text(encoding="utf-8")
        self.assertNotIn("offerCompatibility", dialog)


PAID = {"tenant_id": TENANT, "product_id": "prod_paid", "product_intent": "transaction", "stripe_mode": "test",
        "prices": [{"price_id": "p1", "context": "standard"}, {"price_id": "p_bump", "context": "order_bump"}]}
PAID_2 = {**PAID, "product_id": "prod_paid_2"}
ADD_ON = {"tenant_id": TENANT, "product_id": "prod_addon", "product_intent": "transaction", "stripe_mode": "test",
          "prices": [{"price_id": "p1", "context": "standard"}, {"price_id": "p2", "context": "post_registration"}]}
REGISTRATION = {"tenant_id": TENANT, "product_id": "prod_reg", "product_intent": "lead_gen", "stripe_mode": "test",
                "prices": []}
SERVICE = {"tenant_id": TENANT, "service_id": "svc_1", "stripe_mode": "test"}
CATALOGUE = (PAID, PAID_2, ADD_ON, REGISTRATION)


def problems(offer, *, products=CATALOGUE, services=(SERVICE,), mode="test"):
    product_rows = {row["product_id"]: row for row in products}
    service_rows = {row["service_id"]: row for row in services}
    return offer_compatibility_problems({"tenant_id": TENANT, "offer_id": "offer_1", **offer},
                                        product_for=product_rows.get, service_for=service_rows.get, mode=mode)


def at(stage, product_id=None, **extra):
    return {"stage": stage, **({"product_id": product_id} if product_id else {}), **extra}


class TheValidatorTests(unittest.TestCase):
    def refused(self, offer, *words, **catalogue):
        found = problems(offer, **catalogue)
        self.assertEqual(len(found), 1, found)
        for word in words:
            self.assertIn(word, found[0])

    def allowed(self, offer, **catalogue):
        self.assertEqual(problems(offer, **catalogue), [])

    # ---- a paid offer ----------------------------------------------------------------------------
    def test_a_paid_offer_holds_paid_products_at_every_paid_stage(self):
        self.allowed({"product_intent": "transaction", "purchase_opportunities": [
            at("landing", "prod_paid"), at("checkout", "prod_paid_2"), at("post_purchase", "prod_addon")]})

    def test_a_paid_offer_holds_a_service_at_landing(self):
        self.allowed({"product_intent": "transaction", "purchase_opportunities": [
            at("landing", "prod_paid"), at("landing", service_id="svc_1")]})

    def test_a_paid_offer_refuses_a_registration_product_at_every_stage(self):
        for stage in ("landing", "checkout", "post_purchase", "post_registration"):
            with self.subTest(stage):
                self.refused({"product_intent": "transaction", "purchase_opportunities": [
                    at("landing", "prod_paid"), at(stage, "prod_reg")]}, "product_intent", "prod_reg", "lead_gen")

    def test_a_paid_offer_has_no_after_registering_stage(self):
        self.refused({"product_intent": "transaction", "purchase_opportunities": [
            at("landing", "prod_paid"), at("post_registration", "prod_addon")]}, "prod_addon", "after registering")

    def test_a_service_is_a_landing_item(self):
        for stage in ("checkout", "post_purchase"):
            with self.subTest(stage):
                self.refused({"product_intent": "transaction", "purchase_opportunities": [
                    at("landing", "prod_paid"), at(stage, service_id="svc_1")]}, "svc_1", stage)

    # ---- a registration --------------------------------------------------------------------------
    def test_a_registration_holds_registration_products_at_landing(self):
        self.allowed({"product_intent": "lead_gen", "purchase_opportunities": [at("landing", "prod_reg")]})

    def test_THE_EXCEPTION_a_registration_holds_its_after_registering_product(self):
        self.allowed({"product_intent": "lead_gen", "purchase_opportunities": [
            at("landing", "prod_reg"), at("post_registration", "prod_addon")]})

    def test_the_exception_is_only_that_stage(self):
        for stage in ("landing", "checkout", "post_purchase"):
            with self.subTest(stage):
                self.refused({"product_intent": "lead_gen", "purchase_opportunities": [
                    at("landing", "prod_reg"), at(stage, "prod_addon")]}, "prod_addon", stage, "After registering")

    def test_the_exception_is_only_a_product_with_that_price(self):
        self.refused({"product_intent": "lead_gen", "purchase_opportunities": [
            at("landing", "prod_reg"), at("post_registration", "prod_paid")]}, "prod_paid", "no After registering price")

    def test_a_registration_product_is_a_landing_item(self):
        for stage in ("checkout", "post_purchase", "post_registration"):
            with self.subTest(stage):
                self.refused({"product_intent": "lead_gen", "purchase_opportunities": [
                    at("landing", "prod_reg"), at(stage, "prod_reg")]}, "prod_reg", stage)

    def test_a_registration_holds_no_service(self):
        self.refused({"product_intent": "lead_gen", "purchase_opportunities": [
            at("landing", "prod_reg"), at("landing", service_id="svc_1")]}, "svc_1", "lead_gen")

    def test_more_than_one_after_registering_product_is_not_refused_yet(self):
        """Only the first is ever shown (`funnels.post_registration_offer`), which is a defect of its own,
        investigated in §26.118 and deliberately not corrected here. Pinned so that the day it IS refused,
        that is a decision and not an accident."""
        second = {**ADD_ON, "product_id": "prod_addon_2"}
        self.allowed({"product_intent": "lead_gen", "purchase_opportunities": [
            at("landing", "prod_reg"), at("post_registration", "prod_addon"), at("post_registration", "prod_addon_2")]},
            products=CATALOGUE + (second,))

    # ---- the legacy shape is read through the same list ------------------------------------------
    def test_items_and_funnel_alone_are_judged_as_the_stages_they_mean(self):
        self.allowed({"product_intent": "transaction", "items": [{"product_id": "prod_paid"}],
                      "funnel": {"order_bumps": [{"product_id": "prod_paid_2"}]}})
        self.refused({"product_intent": "transaction", "items": [{"product_id": "prod_paid"}],
                      "funnel": {"order_bumps": [{"product_id": "prod_reg"}]}}, "prod_reg")
        self.refused({"product_intent": "transaction", "items": [{"product_id": "prod_paid"}],
                      "funnel": {"upsells": [{"product_id": "prod_reg"}]}}, "prod_reg")
        self.refused({"product_intent": "lead_gen", "items": [{"product_id": "prod_paid"}]}, "prod_paid")
        self.refused({"product_intent": "transaction", "items": [{"product_id": "prod_paid"}, {"product_id": "prod_reg"}]},
                     "product_intent", "prod_reg")

    # ---- two shapes that disagree ----------------------------------------------------------------
    def test_both_shapes_naming_the_same_things_is_fine(self):
        self.allowed({"product_intent": "transaction",
                      "items": [{"product_id": "prod_paid"}, {"service_id": "svc_1"}],
                      "funnel": {"order_bumps": [{"product_id": "prod_paid_2"}], "upsells": [], "downsells": []},
                      "purchase_opportunities": [at("landing", service_id="svc_1"), at("landing", "prod_paid"),
                                                 at("checkout", "prod_paid_2")]})

    def test_the_exception_does_not_appear_in_items_and_that_is_agreement(self):
        self.allowed({"product_intent": "lead_gen", "items": [{"product_id": "prod_reg"}],
                      "purchase_opportunities": [at("landing", "prod_reg"), at("post_registration", "prod_addon")]})

    def test_items_showing_one_thing_while_opportunities_sell_another_is_refused(self):
        # Each half is fine on its own. Together, a reader of items[] sees a paid offer for one product and
        # every renderer sells a different one.
        self.refused({"product_intent": "transaction", "items": [{"product_id": "prod_paid"}],
                      "purchase_opportunities": [at("landing", "prod_paid_2")]}, "items", "purchase_opportunities")

    def test_an_item_missing_from_opportunities_or_extra_in_them_is_refused(self):
        self.refused({"product_intent": "transaction", "items": [{"product_id": "prod_paid"}, {"product_id": "prod_paid_2"}],
                      "purchase_opportunities": [at("landing", "prod_paid")]}, "landing items")
        self.refused({"product_intent": "transaction", "items": [{"product_id": "prod_paid"}],
                      "purchase_opportunities": [at("landing", "prod_paid"), at("landing", "prod_paid_2")]}, "landing items")

    def test_a_funnel_that_disagrees_with_the_opportunities_is_refused(self):
        self.refused({"product_intent": "transaction", "items": [{"product_id": "prod_paid"}],
                      "funnel": {"order_bumps": [{"product_id": "prod_paid_2"}]},
                      "purchase_opportunities": [at("landing", "prod_paid")]}, "funnel")
        self.refused({"product_intent": "transaction", "items": [{"product_id": "prod_paid"}],
                      "funnel": {"order_bumps": [], "upsells": [], "downsells": []},
                      "purchase_opportunities": [at("landing", "prod_paid"), at("post_purchase", "prod_paid_2")]}, "funnel")

    def test_a_disagreement_and_a_bad_reference_are_both_reported(self):
        found = problems({"product_intent": "transaction", "items": [{"product_id": "prod_paid"}],
                          "purchase_opportunities": [at("landing", "prod_reg")]})
        self.assertEqual(len(found), 2, found)

    # ---- existence, ownership, mode --------------------------------------------------------------
    def test_a_product_that_does_not_exist_is_refused_at_every_stage(self):
        for stage in ("landing", "checkout", "post_purchase"):
            with self.subTest(stage):
                self.refused({"product_intent": "transaction", "purchase_opportunities": [
                    at("landing", "prod_paid"), at(stage, "prod_ghost")]}, "prod_ghost", "existing product")
        self.refused({"product_intent": "lead_gen", "purchase_opportunities": [
            at("landing", "prod_reg"), at("post_registration", "prod_ghost")]}, "prod_ghost", "existing product")

    def test_a_service_that_does_not_exist_is_refused(self):
        self.refused({"product_intent": "transaction", "purchase_opportunities": [
            at("landing", service_id="svc_ghost")]}, "svc_ghost", "existing service")

    def test_another_tenants_product_or_service_is_not_this_offers(self):
        theirs = {**PAID, "tenant_id": "tenant_other"}
        self.refused({"product_intent": "transaction", "purchase_opportunities": [at("landing", "prod_paid")]},
                     "prod_paid", "of this tenant", products=(theirs,))
        self.refused({"product_intent": "transaction", "purchase_opportunities": [at("landing", service_id="svc_1")]},
                     "svc_1", "of this tenant", services=({**SERVICE, "tenant_id": "tenant_other"},))

    def test_the_other_modes_product_or_service_is_not_this_offers(self):
        offer = {"product_intent": "transaction", "purchase_opportunities": [at("landing", "prod_paid")]}
        self.refused(offer, "prod_paid", "in this mode", mode="live")
        self.allowed(offer, mode="test")
        self.refused({"product_intent": "transaction", "purchase_opportunities": [at("landing", service_id="svc_1")]},
                     "svc_1", "in this mode", mode="live")

    def test_a_row_written_before_rows_carried_a_mode_is_read_as_the_mode_it_was_found_in(self):
        old = {key: value for key, value in PAID.items() if key != "stripe_mode"}
        self.allowed({"product_intent": "transaction", "purchase_opportunities": [at("landing", "prod_paid")]},
                     products=(old,), mode="live")

    # ---- the shape of the answer -----------------------------------------------------------------
    def test_the_same_thing_named_twice_at_a_stage_is_reported_once(self):
        self.refused({"product_intent": "transaction", "purchase_opportunities": [
            at("landing", "prod_ghost"), at("landing", "prod_ghost")]}, "prod_ghost")

    def test_refusing_raises_the_first_problem_as_an_invalid_document(self):
        with self.assertRaises(OfferCompatibilityError) as raised:
            validate_offer_compatibility(
                {"tenant_id": TENANT, "product_intent": "transaction", "items": [{"product_id": "prod_ghost"}]},
                product_for=lambda _id: None, service_for=lambda _id: None)
        self.assertIsInstance(raised.exception, DocumentValidationError)
        self.assertIn("prod_ghost", str(raised.exception))

    def test_nothing_is_raised_for_an_offer_that_may_be_stored(self):
        validate_offer_compatibility(
            {"tenant_id": TENANT, "product_intent": "transaction", "items": [{"product_id": "prod_paid"}]},
            product_for={"prod_paid": PAID}.get, service_for=lambda _id: None, mode="test")


class TheLookupsTests(unittest.TestCase):
    def test_a_product_the_same_operation_is_about_to_write_counts_as_existing(self):
        product_for, _ = catalog_lookups(TENANT, products_repo=FakeDocumentRepository("product_id"),
                                         pending_products=[PAID])
        self.assertEqual(product_for("prod_paid")["product_id"], "prod_paid")
        self.assertIsNone(product_for("prod_other"))

    def test_the_services_repository_is_only_built_when_a_service_is_asked_for(self):
        built = []

        def build():
            built.append(1)
            repo = FakeDocumentRepository("service_id")
            repo.put(SERVICE)
            return repo

        product_for, service_for = catalog_lookups(TENANT, products_repo=FakeDocumentRepository("product_id"),
                                                   services_repo=build)
        product_for("prod_paid")
        self.assertEqual(built, [])
        self.assertEqual(service_for("svc_1")["service_id"], "svc_1")
        self.assertEqual(built, [1])

    def test_lookups_ask_for_the_offers_own_tenant(self):
        products = FakeDocumentRepository("product_id")
        products.put({**PAID, "tenant_id": "tenant_other"})
        product_for, service_for = catalog_lookups(TENANT, products_repo=products)
        self.assertIsNone(product_for("prod_paid"))
        self.assertIsNone(service_for("svc_1"))


class Watching(FakeDocumentRepository):
    """A repository that remembers every write, so "nothing was written" can be asserted."""

    def __init__(self, id_field):
        super().__init__(id_field)
        self.writes = []

    def put(self, document):
        self.writes.append(document)
        return super().put(document)


class EveryWriterRefusesBeforeItWritesTests(unittest.TestCase):
    """POST /offers is the dashboard's Offers form, the Webinar Builder and copy-to-mode."""

    def setUp(self):
        self.offers = Watching("offer_id")
        self.products = Watching("product_id")
        self.services = Watching("service_id")
        self.paid = example("product-creatine-gummies.json")
        self.registration = example("product-lead-capture-email.json")
        self.add_on = copy.deepcopy(self.paid)
        self.add_on["product_id"] = "prod_after_registering"
        self.add_on["prices"] = [{**self.add_on["prices"][0], "price_id": "price_after", "context": "post_registration"}]
        self.add_on["default_price_id"] = "price_after"
        for product in (self.paid, self.registration, self.add_on):
            self.products.put(product)
        self.products.writes.clear()
        self.offer = example("offer-creatine-standard.json")

    def post(self, offer, mode="test"):
        from handlers.offers import create_offer
        return create_offer({"httpMethod": "POST", "body": json.dumps(offer)}, self.offers,
                            products_repo=self.products, mode=mode, services_repo=self.services)

    def assert_refused(self, response, *words):
        body = json.loads(response["body"])
        self.assertEqual(response["statusCode"], 400, body)
        self.assertEqual(body["error"], "invalid_offer")
        for word in words:
            self.assertIn(word, body["message"])
        self.assertEqual(self.offers.writes, [])
        self.assertEqual(self.products.writes, [])
        self.assertEqual(self.services.writes, [])
        self.assertEqual(self.offers.documents, {})

    def registration_offer(self, opportunities):
        offer = {key: value for key, value in self.offer.items() if key != "checkout"}
        offer.update({"discount": {"mode": "none"},
                      "offer_id": "offer_registration", "slug": "registration", "product_intent": "lead_gen",
                      "items": [{"product_id": self.registration["product_id"],
                                 "price_id": self.registration["default_price_id"], "quantity": 1,
                                 "presentation_context": "primary"}],
                      "purchase_opportunities": opportunities})
        return offer

    def landing(self, product):
        return {"stage": "landing", "placement": {"surface": "primary"}, "product_id": product["product_id"],
                "price_id": product["default_price_id"], "quantity": 1}

    def test_the_example_offer_is_still_stored(self):
        response = self.post(self.offer)
        self.assertEqual(response["statusCode"], 201, response["body"])
        self.assertEqual(len(self.offers.writes), 1)

    def test_a_registration_product_named_only_in_opportunities_is_refused(self):
        self.offer["purchase_opportunities"] = [self.landing(self.paid), self.landing(self.registration)]
        self.offer["items"].append({"product_id": self.registration["product_id"],
                                    "price_id": self.registration["default_price_id"], "quantity": 1,
                                    "presentation_context": "primary"})
        self.assert_refused(self.post(self.offer), "product_intent")

    def test_opportunities_that_disagree_with_items_are_refused(self):
        self.offer["purchase_opportunities"] = [self.landing(self.add_on)]
        self.assert_refused(self.post(self.offer), "items", "purchase_opportunities")

    def test_a_registration_product_as_an_order_bump_is_refused(self):
        self.offer["funnel"] = {"order_bumps": [{"product_id": self.registration["product_id"], "price_id": self.registration["default_price_id"]}],
                                "upsells": [], "downsells": []}
        self.assert_refused(self.post(self.offer), self.registration["product_id"])

    def test_a_product_that_does_not_exist_is_refused_wherever_it_is_named(self):
        self.offer["funnel"] = {"order_bumps": [], "upsells": [{"product_id": "prod_ghost", "price_id": "price_ghost"}], "downsells": []}
        self.assert_refused(self.post(self.offer), "prod_ghost")

    def test_a_product_of_the_other_mode_is_refused(self):
        # The catalogue row says test; the request is writing live. A mode-scoped repository would not have
        # returned it at all, and this is what notices if one ever does.
        self.assert_refused(self.post(self.offer, mode="live"), "in this mode")

    def test_a_service_that_does_not_exist_is_refused(self):
        self.offer["items"].append({"service_id": "svc_ghost", "price_id": "svcprice_x", "quantity": 1})
        self.assert_refused(self.post(self.offer), "svc_ghost")

    def test_a_service_that_exists_is_stored(self):
        self.services.put({"tenant_id": self.offer["tenant_id"], "service_id": "svc_real", "stripe_mode": "test",
                           "name": "A Service", "prices": [{"price_id": "svcprice_x"}]})
        self.services.writes.clear()
        self.offer["items"].append({"service_id": "svc_real", "price_id": "svcprice_x", "quantity": 1})
        response = self.post(self.offer)
        self.assertEqual(response["statusCode"], 201, response["body"])

    def test_THE_EXCEPTION_a_registration_with_its_after_registering_product_is_stored(self):
        offer = self.registration_offer([
            self.landing(self.registration),
            {"stage": "post_registration", "placement": {"surface": "primary"}, "product_id": self.add_on["product_id"],
             "price_id": "price_after", "quantity": 1}])
        response = self.post(offer)
        self.assertEqual(response["statusCode"], 201, response["body"])
        stored = self.offers.documents[(offer["tenant_id"], "offer_registration")]
        self.assertEqual([o["stage"] for o in stored["purchase_opportunities"]], ["landing", "post_registration"])

    def test_a_paid_product_without_that_price_after_registering_is_refused(self):
        offer = self.registration_offer([
            self.landing(self.registration),
            {"stage": "post_registration", "placement": {"surface": "primary"}, "product_id": self.paid["product_id"],
             "price_id": self.paid["default_price_id"], "quantity": 1}])
        self.assert_refused(self.post(offer), "After registering")

    def test_a_paid_landing_product_on_a_registration_is_refused(self):
        offer = self.registration_offer([self.landing(self.registration), self.landing(self.add_on)])
        offer["items"].append({"product_id": self.add_on["product_id"], "price_id": "price_after", "quantity": 1,
                               "presentation_context": "primary"})
        self.assert_refused(self.post(offer), self.add_on["product_id"])

    def test_the_handler_route_refuses_the_same_way(self):
        self.offer["funnel"] = {"order_bumps": [{"product_id": "prod_ghost", "price_id": "price_ghost"}], "upsells": [], "downsells": []}
        response = offers_handler({"httpMethod": "POST", "body": json.dumps(self.offer)}, None,
                                  repository=self.offers, products_repo=self.products)
        self.assert_refused(response, "prod_ghost")


class AiGenerationRefusesBeforeItWritesTests(unittest.TestCase):
    def test_a_generation_started_from_a_registration_product_stores_nothing(self):
        # The fork: Build with AI from a product the tenant already made. The offer it writes is a paid one,
        # so a registration product cannot be what it is built around.
        from tests import test_ai_generate as ai

        case = ai.ForkFromProductTests("test_the_fork_generates_without_re_asking_what_the_product_knows")
        case.setUp()
        self.assertEqual(case.fork()["statusCode"], 201)          # the same call, with a paid product
        self.assertEqual(len(case.offers.saved), 1)

        case.setUp()
        response = case.fork(product={**ai.PRODUCT, "product_intent": "lead_gen"})
        self.assertEqual(response["statusCode"], 400, response["body"])
        self.assertEqual(json.loads(response["body"])["error"], "invalid_offer")
        # Refused at the door: nothing stored (not even the tenant's answers onto the product), no
        # generation spent, no job queued, the model never called.
        self.assertEqual((case.offers.saved, case.pages.saved, case.products.saved), ([], [], []))
        self.assertEqual((case.usage.consumed, case.jobs.rows), (0, {}))

    def test_the_worker_refuses_too_if_the_product_changed_while_the_job_waited(self):
        from handlers.ai_generate import _persist
        from tests import test_ai_generate as ai

        products, offers, pages = ai.FakeDocs(), ai.FakeDocs(), ai.FakeDocs()
        products.rows[("t1", "local_existing")] = {**ai.PRODUCT, "product_intent": "lead_gen"}
        result = {"sections": ai.SECTIONS, "preset": "clean-slate", "classification": [], "repairs": 0,
                  "usage": {}, "decisions": [], "residual_violations": []}
        with self.assertRaises(DocumentValidationError) as raised:
            _persist(ai.BRIEF, result, tenant_id="t1", mode="test", now=1790500000,
                     pick=lambda alphabet: alphabet[0], products_repo=products, offers_repo=offers,
                     pages_repo=pages, existing_product_id="local_existing")
        self.assertIn("product_intent", str(raised.exception))
        self.assertEqual((products.saved, offers.saved, pages.saved), ([], [], []))

    def test_the_validator_is_called_before_the_first_write(self):
        source = (ROOT / "src" / "handlers" / "ai_generate.py").read_text(encoding="utf-8")
        body = source.split("def _persist(", 1)[1].split("\ndef ", 1)[0]
        self.assertIn("pending_products=[] if existing_product_id else [product]", body)
        self.assertLess(body.index("validate_offer_compatibility("), body.index("products_repo.put("))
        self.assertLess(body.index("validate_offer_compatibility("), body.index("offers_repo.put("))


class TipJarRefusesBeforeItWritesTests(unittest.TestCase):
    def test_the_validator_is_called_before_the_offer_is_written(self):
        source = (ROOT / "src" / "handlers" / "tip_jar_provision.py").read_text(encoding="utf-8")
        self.assertLess(source.index("validate_offer_compatibility(offer,"), source.index("offer = offers.put(offer)"))

    def test_a_jar_whose_product_is_gone_stores_no_offer(self):
        from tests import test_tip_jar_provision as jar

        case = jar.TipJarProvisionTests("test_only_post_provisions")
        case.setUp()

        class Forgetful(FakeDocumentRepository):
            """Stores, and cannot find what it stored: the product step 'succeeded' and the row is not there."""
            def get(self, tenant_id, document_id):
                return None

        case.products = Forgetful("product_id")
        response = case._call()
        self.assertNotEqual(response["statusCode"], 201, response["body"])
        self.assertEqual(case.offers.documents, {})
        self.assertEqual(case.pages.documents, {})


if __name__ == "__main__":
    unittest.main()
