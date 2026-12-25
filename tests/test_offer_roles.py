"""What each selected product DOES in an offer, and the editor's warning for one that does nothing.

The Offers editor warns "<name> will not appear anywhere in this offer" under the selected items. It asked
a list of price contexts of its own (landing, bump, upsell) that was written before After registering
existed, so a product whose only price was After registering was warned about on the registration offer
that placed it (found in the author's signed-in acceptance, 2026-12-25; plans/WEBINAR_SALES.md §26.133).

The rule is now dashboard/src/composables/offerRoles.js, run here in node, and held against the server's
own definitions so the two cannot drift. The screens themselves are walked in
tests/test_offer_rules_on_the_screens.py (`roles-*`).
"""

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from stripe_link.domain import pricing
from stripe_link.domain.funnels import POST_REGISTRATION_CONTEXT, funnel_context_items, post_registration_offer
from stripe_link.domain.offer_compatibility import is_after_registering_product

ROOT = Path(__file__).resolve().parents[1]
COMPOSABLES = ROOT / "dashboard" / "src" / "composables"
JS_MODULE = COMPOSABLES / "offerRoles.js"
OFFERS_VUE = (ROOT / "dashboard" / "src" / "components" / "Offers.vue").read_text(encoding="utf-8")


def price(context, number=1):
    return {"price_id": f"price_{context}_{number}", "unit_amount": 1000, "currency": "usd", "active": True, "context": context}


def product(name, *contexts, intent="transaction"):
    return {"product_id": f"prod_{name}", "name": name, "product_intent": intent, "prices": [price(c, i) for i, c in enumerate(contexts)]}


PRODUCTS = {
    "standard": product("standard", "standard"),
    "sale": product("sale", "sale"),
    "flash": product("flash", "flash_sale"),
    "registration": product("registration", "standard", intent="lead_gen"),
    "after_only": product("after_only", "post_registration"),
    "standard_and_after": product("standard_and_after", "standard", "post_registration"),
    "bump_only": product("bump_only", "order_bump"),
    "upsell_only": product("upsell_only", "upsell"),
    "upsell_and_downsell": product("upsell_and_downsell", "upsell", "downsell"),
    "downsell_only": product("downsell_only", "downsell"),
    "standard_and_bump": product("standard_and_bump", "standard", "order_bump"),
    "no_prices": product("no_prices"),
}
REGISTRATION = {"registration": True, "sells": False}      # a registration and (perhaps) its one paid product
PAID = {"registration": False, "sells": True}              # an ordinary transaction offer
LEADS = {"registration": True, "sells": False}

NO_LANDING = "has no landing, bump or upsell price"
NO_REGISTRATION = "is priced only for after registering, and this offer has no free registration for it to follow"
DOWNSELL_ALONE = "is priced only as a downsell, which is offered only when the same product's own upsell is declined"
NOT_SELLING = "is priced only as a bump or upsell, and this offer captures leads rather than selling"
NO_PRICES = "has no prices yet"

# (product, the offer it is in, its roles there, the warning: "" when it has a role)
CASES = [
    # --- a valid registration combination
    ("registration", REGISTRATION, ["landing"], ""),
    ("after_only", REGISTRATION, ["after_registering"], ""),                 # the product the warning got wrong
    ("standard_and_after", REGISTRATION, ["after_registering"], ""),         # not a landing card there, even with a standard price
    # --- an ordinary transaction offer
    ("standard", PAID, ["landing"], ""),
    ("sale", PAID, ["landing"], ""),
    ("flash", PAID, ["landing"], ""),
    ("bump_only", PAID, ["order_bump"], ""),
    ("upsell_only", PAID, ["upsell"], ""),
    ("upsell_and_downsell", PAID, ["upsell", "downsell"], ""),
    ("standard_and_bump", PAID, ["landing", "order_bump"], ""),
    ("standard_and_after", PAID, ["landing"], ""),                           # its standard price is what a paid offer uses
    # --- genuinely unused
    ("after_only", PAID, [], NO_REGISTRATION),                               # no registration for it to follow
    ("downsell_only", PAID, [], DOWNSELL_ALONE),
    ("no_prices", PAID, [], NO_PRICES),
    ("no_prices", REGISTRATION, [], NO_PRICES),
    # --- incompatible with the offer it is in (the picker refuses these; a stored offer can still hold one)
    ("bump_only", LEADS, [], NOT_SELLING),
    ("upsell_only", LEADS, [], NOT_SELLING),
    ("upsell_and_downsell", LEADS, [], NOT_SELLING),
    ("downsell_only", LEADS, [], DOWNSELL_ALONE),
]


def node(script):
    binary = shutil.which("node")
    if not binary:
        return None
    done = subprocess.run([binary, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60, cwd=ROOT)
    if done.returncode:
        raise AssertionError(done.stderr[-2000:])
    return json.loads(done.stdout)


class TheRuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.answers = node(f"""
        import {{ rolesInOffer, unplacedReason, FUNNEL_CONTEXTS, SELECT_ITEMS_HELP, landingPrices }} from {json.dumps(str(JS_MODULE))};
        const products = {json.dumps(PRODUCTS)};
        const cases = {json.dumps([[name, offer] for name, offer, _, _ in CASES])};
        console.log(JSON.stringify({{
          cases: cases.map(([name, offer]) => [rolesInOffer(products[name], offer), unplacedReason(products[name], offer)]),
          contexts: FUNNEL_CONTEXTS, help: SELECT_ITEMS_HELP,
          landing: Object.fromEntries(Object.entries(products).map(([name, p]) => [name, landingPrices(p).map((x) => x.context)])),
          defaults: [rolesInOffer(products.standard), unplacedReason(products.after_only), unplacedReason(null), unplacedReason({{}})],
        }}));
        """)

    def setUp(self):
        if self.answers is None:
            self.skipTest("node not available")

    def test_every_case_has_the_roles_and_the_warning_it_should(self):
        for (name, offer, roles, reason), answer in zip(CASES, self.answers["cases"], strict=True):
            with self.subTest(product=name, offer=offer):
                self.assertEqual(answer, [roles, reason])

    def test_a_product_is_warned_about_exactly_when_it_has_no_role(self):
        for (name, offer, _, _), (roles, reason) in zip(CASES, self.answers["cases"], strict=True):
            with self.subTest(product=name, offer=offer):
                self.assertEqual(reason == "", bool(roles))

    def test_the_after_registering_product_of_a_registration_offer_is_not_warned_about(self):
        """The defect. The same product is warned about, rightly, on an offer with no registration."""
        by = {(name, json.dumps(offer, sort_keys=True)): answer for (name, offer, _, _), answer in zip(CASES, self.answers["cases"])}
        self.assertEqual(by[("after_only", json.dumps(REGISTRATION, sort_keys=True))], [["after_registering"], ""])
        self.assertEqual(by[("after_only", json.dumps(PAID, sort_keys=True))], [[], NO_REGISTRATION])

    def test_every_kind_of_case_the_author_asked_for_is_here(self):
        reasons = {reason for _, _, _, reason in CASES}
        self.assertEqual(reasons, {"", NO_REGISTRATION, DOWNSELL_ALONE, NO_PRICES, NOT_SELLING})
        roles = {role for _, _, found, _ in CASES for role in found}
        self.assertEqual(roles, {"landing", "order_bump", "upsell", "downsell", "after_registering"})

    def test_an_offer_with_nothing_said_about_it_is_a_paid_offer(self):
        landing, after_alone, nothing, empty = self.answers["defaults"]
        self.assertEqual(landing, ["landing"])
        self.assertEqual(after_alone, NO_REGISTRATION)
        self.assertEqual(nothing, NO_PRICES)
        self.assertEqual(empty, NO_PRICES)

    def test_the_words_above_the_items_say_a_registration_may_hold_an_after_registering_product(self):
        text = self.answers["help"]
        for phrase in ("order-bump, upsell or downsell", "free registration", "one paid product", "After registering"):
            self.assertIn(phrase, text)


class TheServersDefinitionsTests(unittest.TestCase):
    """The dashboard's rule against the server's own, on the same products."""

    @classmethod
    def setUpClass(cls):
        cls.js = TheRuleTests.answers if hasattr(TheRuleTests, "answers") else None
        if cls.js is None:
            TheRuleTests.setUpClass()
            cls.js = TheRuleTests.answers

    def setUp(self):
        if self.js is None:
            self.skipTest("node not available")

    def offer(self, *names, intent="transaction"):
        return {"product_intent": intent, "items": [], "purchase_opportunities": [
            {"stage": "landing", "product_id": PRODUCTS[name]["product_id"], "price_id": "", "quantity": 1} for name in names]}

    def test_the_contexts_that_are_not_landing_prices_are_the_servers(self):
        """pricing._LISTICLE_EXCLUDED_CONTEXTS also leaves out flash_sale, for the listicle's own reason."""
        self.assertEqual(set(self.js["contexts"]), pricing._LISTICLE_EXCLUDED_CONTEXTS - {"flash_sale"})
        self.assertIn(POST_REGISTRATION_CONTEXT, self.js["contexts"])

    def test_an_after_registering_price_is_never_a_landing_price(self):
        self.assertEqual(self.js["landing"]["after_only"], [])
        self.assertEqual(self.js["landing"]["standard_and_after"], ["standard"])

    def test_the_after_registering_role_is_the_servers_after_registering_product(self):
        for (name, offer, roles, _), _answer in zip(CASES, self.js["cases"], strict=True):
            if offer["registration"]:
                with self.subTest(product=name):
                    self.assertEqual("after_registering" in roles, is_after_registering_product(PRODUCTS[name]))

    def test_what_the_runtime_offers_after_registering_is_the_product_with_that_role(self):
        by_id = {p["product_id"]: p for p in PRODUCTS.values()}
        found = post_registration_offer(self.offer("registration", "after_only", intent="lead_gen"), by_id)
        self.assertEqual(found["product_id"], "prod_after_only")

    def test_the_funnel_roles_are_the_products_the_runtime_finds_in_each_context(self):
        by_id = {p["product_id"]: p for p in PRODUCTS.values()}
        names = [name for name in PRODUCTS if name != "registration"]
        offer = self.offer(*names)
        answered = {name: roles for (name, where, roles, _), _ in zip(CASES, self.js["cases"]) if where == PAID}
        for context in ("order_bump", "upsell"):
            runtime = {item["product_id"] for item in funnel_context_items(offer, by_id, context)}
            for name, roles in answered.items():
                with self.subTest(context=context, product=name):
                    self.assertEqual(context in roles, PRODUCTS[name]["product_id"] in runtime)


class OneDefinitionTests(unittest.TestCase):
    """The editor and the flow diagram read the composable. Neither keeps a list of its own again."""

    def test_the_editor_asks_the_composable_for_the_warning(self):
        self.assertIn("unplacedReason(product, offer)", OFFERS_VUE)
        self.assertIn("registration: isRegistrationOffer.value", OFFERS_VUE)
        self.assertIn('sells: effectiveProductIntent.value === "transaction"', OFFERS_VUE)

    def test_the_editor_keeps_no_context_list_or_price_helper_of_its_own(self):
        for own in ("const FUNNEL_CONTEXTS", "function contextPrice(", "function landingPrices(", "function productPrices("):
            self.assertNotIn(own, OFFERS_VUE)
        self.assertNotIn("has no landing, bump or upsell price", OFFERS_VUE)

    def test_the_words_above_the_items_are_the_composables(self):
        self.assertIn("{{ SELECT_ITEMS_HELP }}", OFFERS_VUE)
        self.assertNotIn("landing items plus any order-bump / upsell / downsell products", OFFERS_VUE)

    def test_no_other_dashboard_file_lists_the_funnel_contexts_for_itself(self):
        lists = []
        for path in (ROOT / "dashboard" / "src").rglob("*"):
            if path.suffix in (".js", ".vue") and path != JS_MODULE:
                if re.search(r"(const|let|var)\s+FUNNEL_CONTEXTS\b", path.read_text(encoding="utf-8")):
                    lists.append(path.name)
        self.assertEqual(lists, [])

    def test_the_flow_diagram_does_not_read_an_after_registering_price_as_a_landing_price(self):
        chips = node(f"""
        import {{ landingChips }} from {json.dumps(str(COMPOSABLES / "purchaseFlow.js"))};
        const product = {{ prices: [{json.dumps(price("post_registration"))}, {json.dumps({**price("standard"), "unit_amount": 4900})}] }};
        console.log(JSON.stringify(landingChips({{ product, formatAmount: (amount) => "$" + (amount / 100).toFixed(2) }})));
        """)
        if chips is None:
            self.skipTest("node not available")
        self.assertEqual(chips, ["$49.00"])


if __name__ == "__main__":
    unittest.main()
