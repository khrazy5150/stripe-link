"""The page's JavaScript is built as a list of Python strings. Nothing checks that it parses.

Every element script in `runtime/html.py` is assembled line by line in Python and inlined into a published
artifact. A stray bracket there is not a test failure or a deploy failure -- it is a silent one: the page
renders, the script throws on load, and the element simply never appears. This file has already been
burned twice by the gap between the source and the published page (the cart selector that matched nothing,
the CTA href built once at load), both found by reading the artifact rather than the code.

So: render it and hand it to a parser. `node --check` if node is here, and `esprima`-free otherwise --
skipped rather than faked, because a check that cannot run must say so.
"""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import stripe_link.runtime.html as html_module

NODE = shutil.which("node")


def _script_body(rendered):
    body = re.sub(r"^.*?<script[^>]*>", "", rendered, count=1, flags=re.S)
    return re.sub(r"</script>\s*$", "", body, flags=re.S)


@unittest.skipIf(NODE is None, "node is not installed; cannot parse the emitted JavaScript")
class TheEmittedJavaScriptParsesTests(unittest.TestCase):
    def _check(self, source, label):
        self.assertTrue(source.strip(), f"{label} rendered nothing to check")
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as handle:
            handle.write(source)
            path = handle.name
        try:
            result = subprocess.run([NODE, "--check", path], capture_output=True, text=True)
        finally:
            Path(path).unlink(missing_ok=True)
        self.assertEqual(result.returncode, 0, f"{label} is not valid JavaScript:\n{result.stderr}")

    def test_the_shipping_selector_parses(self):
        html_module._RENDER_SHIPPING["_active"] = True
        try:
            self._check(_script_body(html_module.render_shipping_selector_script()),
                        "render_shipping_selector_script")
        finally:
            html_module._RENDER_SHIPPING.pop("_active", None)


    def test_the_whole_page_script_parses(self):
        # The lead form, the event island, the webinar room and the confirmation after paying are one
        # script. An apostrophe escaped once instead of twice in the "check your inbox" sentence shipped
        # to DEV as a page whose every button was dead (2026-12-17, plans/WEBINAR_SALES.md §24.8): each
        # line was asserted as TEXT, and nothing ever parsed it.
        page = {"page_id": "p", "tenant_id": "t", "sections": [
            {"type": "checkout_cta"}, {"type": "countdown_timer"}, {"type": "offer_price_selector"},
            {"type": "post_purchase_carousel"}, {"type": "hero_media", "images": ["a", "b"]},
            {"type": "before_after", "before_url": "a", "after_url": "b"},
            {"type": "video", "hide_controls": True},
            {"type": "page_ribbon", "cta": {"action": "download"}}]}
        rendered = html_module.render_page_interactions_script(page)
        for part in ("check_inbox", "slPickSession", "roomOfferShown", "data-pr-claim"):
            self.assertIn(part, rendered, f"the script under test no longer contains {part}")
        self._check(_script_body(rendered), "render_page_interactions_script")
        self._check(_script_body(html_module.WATCH_GATE_SCRIPT), "WATCH_GATE_SCRIPT")


    # EVERY SCRIPT THE SHARED RENDERER EMITS, not only the one that broke. Each is built the same way --
    # Python strings joined into a <script> -- so each can ship the same silent failure.
    def _all_scripts(self, rendered):
        return [body for body in re.findall(r"<script(?![^>]*(?:\bsrc=|application/(?:ld\+)?json))[^>]*>(.*?)</script>",
                                            rendered, flags=re.S) if body.strip()]

    def test_every_generated_page_script_parses(self):
        page = {"page_id": "p", "tenant_id": "t", "stripe_mode": "test", "sections": [
            {"type": "checkout_cta"}, {"type": "offer_price_selector"}]}
        api = "https://api.example"
        # Each of these is emitted only on a page that needs it, said through a render-scoped flag.
        for flags, values in ((html_module._RENDER_SHIPPING, {"_active": True}), (html_module._RENDER_ADDONS, {"_active": True}),
                              (html_module._RENDER_BNPL, {"_active": True, "publishable_key": "pk_test_x", "amount": 500,
                                                          "currency": "usd", "payment_method_types": ["klarna"]}),
                              (html_module._RENDER_STATE, {"active_price_context": "flash_sale"})):
            before = dict(flags)
            flags.update(values)
            self.addCleanup(lambda f=flags, b=before: (f.clear(), f.update(b)))
        emitted = {
            "render_price_context_script": html_module.render_price_context_script(),
            "render_order_addons_script": html_module.render_order_addons_script(),
            "render_shipping_selector_script": html_module.render_shipping_selector_script(),
            "render_bnpl_messaging_scripts": "\n".join(html_module.render_bnpl_messaging_scripts()),
            "_shipping_eta_island": html_module._shipping_eta_island(),
            "_digital_download_island": html_module._digital_download_island(),
            "render_order_extras_script": html_module.render_order_extras_script(),
            "render_price_description_toggle_script": html_module.render_price_description_toggle_script(page),
            "render_view_beacon": html_module.render_view_beacon(page, "published", api),
            "render_outbound_link_script": html_module.render_outbound_link_script(page, "published", api),
            "render_analytics_adapters": html_module.render_analytics_adapters(
                {"google_tag_id": "G-TEST123", "pixel_id": "1234567890"}),
            "render_page_interactions_script": html_module.render_page_interactions_script(page),
            "WATCH_GATE_SCRIPT": html_module.WATCH_GATE_SCRIPT,
        }
        for name, rendered in emitted.items():
            bodies = self._all_scripts(rendered or "")
            # A renderer that returned nothing was not checked; say so rather than pass on silence.
            self.assertTrue(bodies, f"{name} rendered no script, so nothing was checked")
            for index, body in enumerate(bodies):
                with self.subTest(script=name, block=index):
                    self._check(body, name)

    def test_the_standalone_pages_scripts_parse(self):
        # The order page and the booking page are whole documents of their own with a script each.
        from stripe_link.runtime import booking_page, manage_page
        for module in (booking_page, manage_page):
            bodies = self._all_scripts(module._TEMPLATE)
            self.assertTrue(bodies, f"{module.__name__} has no script to check")
            for index, body in enumerate(bodies):
                with self.subTest(module=module.__name__, block=index):
                    # Placeholders the template fills in are not JavaScript until they are filled.
                    self._check(re.sub(r"\{\{?\s*[A-Za-z_][A-Za-z_0-9]*\s*\}?\}|__[A-Z_]+__|\$[A-Z_]+", "0", body), module.__name__)

class TheCountryDropdownIsReadableTests(unittest.TestCase):
    """A catch-all zone expands to 233 entries. Two countries could wear their ISO codes; 233 cannot --
    "AD / AE / AF" is not a list anyone can shop from."""

    def setUp(self):
        html_module._RENDER_SHIPPING["_active"] = True
        self.addCleanup(html_module._RENDER_SHIPPING.pop, "_active", None)
        self.js = _script_body(html_module.render_shipping_selector_script())

    def test_options_are_labelled_with_country_names(self):
        self.assertIn("Intl.DisplayNames", self.js)
        self.assertIn("nameOf(code)", self.js)

    def test_a_name_lookup_that_throws_falls_back_to_the_code(self):
        # `Intl.DisplayNames` is absent on older browsers and throws on a bad tag. A dropdown of blanks
        # would be worse than a dropdown of codes.
        self.assertIn("catch (e) { return code; }", self.js)

    def test_the_tenants_own_destinations_come_first(self):
        # Their order is a statement about where they mainly sell; burying the United States between
        # Ukraine and Uruguay throws it away.
        self.assertIn("data.primary_countries", self.js)
        self.assertLess(self.js.index("primary.forEach(add)"), self.js.index("rest.forEach(add)"))

    def test_the_rest_are_sorted_by_the_name_actually_shown(self):
        # Sorted client-side because the server has codes and no locale.
        self.assertIn("nameOf(a).localeCompare(nameOf(b))", self.js)

    def test_the_two_groups_are_separated(self):
        self.assertIn("sep.disabled = true", self.js)
