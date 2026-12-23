"""One outbound-link policy, asked by every element that writes a tenant-typed link.

plans/CREATOR_LINK_POLICY.md §4c, plans/WEBINAR_SALES.md §26.122. Link Cards, the Page Ribbon, Social links
and the Tip jar's link form each used to decide for themselves; three refused anything off a hand-kept list
and drew it as a tile that looked like a link, the fourth linked anything with a safe scheme. Now:

  - `domain/outbound_links.py` reads the address (strictly, before anything is looked up) and says whose it is;
  - the renderer draws what it says, through one function;
  - `dashboard/src/composables/outboundLinks.js` is the same rule for the builder, which says beside the
    address what the page will do.

The cases in tests/fixtures/outbound_link_cases.json are written by hand and run against BOTH.
"""
import inspect
import json
import os
import pathlib
import re
import shutil
import subprocess
import unittest
from unittest import mock

from stripe_link.domain import outbound_links, social_links
from stripe_link.domain.outbound_links import (
    BLOCKED, CONFIRM, DIRECT, INVALID, OWN, PROHIBITED, SAME_SITE, TRUSTED, UNLISTED,
    classify, decide, opens_directly_on_platform_host, parse_destination,
)
from stripe_link.runtime import html as html_module

ROOT = pathlib.Path(__file__).resolve().parents[1]
DOC = json.loads((ROOT / "tests/fixtures/outbound_link_cases.json").read_text(encoding="utf-8"))
CASES = DOC["cases"]
HOSTING = DOC["hosting_domain"]
COMPOSABLE = ROOT / "dashboard/src/composables/outboundLinks.js"
BUILDER = (ROOT / "dashboard/src/components/LandingPages.vue").read_text(encoding="utf-8")
RENDERER = (ROOT / "src/stripe_link/runtime/html.py").read_text(encoding="utf-8")


def hosted(test):
    """The cases are written for a deployment whose free address is the fixture's hosting domain."""
    patcher = mock.patch.dict(os.environ, {"PLATFORM_HOSTING_DOMAIN": HOSTING})
    patcher.start()
    test.addCleanup(patcher.stop)


class TheCasesThemselvesTests(unittest.TestCase):
    """A list that does not cover a category proves nothing about it."""

    def test_every_kind_and_every_outcome_is_covered(self):
        self.assertEqual({case["kind"] for case in CASES}, set(outbound_links.KINDS))
        self.assertEqual({case["platform"] for case in CASES}, set(outbound_links.ACTIONS))
        self.assertEqual({case["own_domain"] for case in CASES}, {DIRECT, BLOCKED})

    def test_there_are_many_more_refusals_than_acceptances_of_odd_addresses(self):
        self.assertGreater(sum(1 for case in CASES if case["kind"] == INVALID), 60)

    def test_no_address_is_listed_twice(self):
        urls = [case["url"] for case in CASES]
        self.assertEqual(len(urls), len(set(urls)))


class TheServerRuleTests(unittest.TestCase):
    def setUp(self):
        hosted(self)

    def test_every_case(self):
        for case in CASES:
            with self.subTest(url=ascii(case["url"][:80])):
                found = classify(case["url"])
                self.assertEqual((found.kind, found.host, found.href), (case["kind"], case["host"], case["href"]))
                self.assertEqual(decide(case["url"], own_domain=False).action, case["platform"])
                self.assertEqual(decide(case["url"], own_domain=True).action, case["own_domain"])

    def test_a_blocked_decision_never_carries_an_address(self):
        for case in CASES:
            for own in (False, True):
                decision = decide(case["url"], own_domain=own)
                with self.subTest(url=ascii(case["url"][:80]), own=own):
                    self.assertEqual(decision.href == "", decision.action == BLOCKED)
                    self.assertEqual(decision.linked, decision.action != BLOCKED)

    def test_what_is_not_an_address_is_blocked_on_the_tenants_own_domain_too(self):
        """The reported defect: on a custom domain whatever was typed went into the href."""
        for case in CASES:
            if case["kind"] == INVALID:
                with self.subTest(url=ascii(case["url"][:80])):
                    self.assertEqual(decide(case["url"], own_domain=True), outbound_links.Decision(BLOCKED, INVALID))

    def test_the_address_is_read_before_any_host_is_looked_up(self):
        """Validation first: an address that is not one is never compared with a list."""
        with mock.patch.object(outbound_links, "host_matches", side_effect=AssertionError("looked up")):
            for case in CASES:
                if case["kind"] == INVALID:
                    self.assertEqual(classify(case["url"]).kind, INVALID)
        order = inspect.getsource(classify)
        self.assertLess(order.index("parse_destination("), order.index("host_matches("))

    def test_the_href_is_what_was_read_not_what_was_typed(self):
        self.assertEqual(decide("HTTPS://GitHub.COM:443/Acme", own_domain=False).href, "https://github.com/Acme")

    def test_what_is_written_is_always_a_plain_host_after_a_plain_scheme(self):
        for case in CASES:
            href = classify(case["url"]).href
            if href and not href.startswith("/"):
                with self.subTest(url=ascii(case["url"][:80])):
                    self.assertRegex(href, r"^https?://[a-z0-9.-]+(:[0-9]+)?([/?#]|$)")
                    self.assertNotIn("\\", href)
                    self.assertNotIn("@", re.split(r"[/?#]", href.split("://", 1)[1], maxsplit=1)[0])

    def test_reading_twice_changes_nothing(self):
        for case in CASES:
            first = classify(case["url"])
            if first.href:
                with self.subTest(url=ascii(case["url"][:80])):
                    again = classify(first.href)
                    self.assertEqual((again.kind, again.host, again.href), (first.kind, first.host, first.href))

    def test_our_hosts_cannot_be_impersonated(self):
        """OWN is our name, or a name under it, and nothing that merely contains it."""
        for case in CASES:
            found = classify(case["url"])
            if found.kind == OWN:
                with self.subTest(url=case["url"]):
                    self.assertTrue(any(found.host == ours or found.host.endswith("." + ours)
                                        for ours in ("juniorbay.com", HOSTING)))
        for lookalike in ("https://juniorbay.com.evil.example/", "https://evil-juniorbay.com/",
                          "https://juniorbay.com@evil.example/", "https://evil.example\\.juniorbay.com/",
                          "https://evil.example/juniorbay.com", "https://jbay.uk.evil.example/",
                          "https://juniorbay.com\\@evil.example/", "https://evil.example#.juniorbay.com"):
            with self.subTest(url=lookalike):
                self.assertNotEqual(classify(lookalike).kind, OWN)
                self.assertFalse(opens_directly_on_platform_host(lookalike))

    def test_without_a_hosting_domain_only_our_own_name_is_ours(self):
        with mock.patch.dict(os.environ, {"PLATFORM_HOSTING_DOMAIN": ""}):
            self.assertEqual(classify("https://nora.jbay.uk/x").kind, UNLISTED)
            self.assertEqual(classify("https://juniorbay.com/x").kind, OWN)

    def test_the_payment_handles_are_the_three_the_policy_named(self):
        """Written down from plans/CREATOR_LINK_POLICY.md §4. Not a list to grow by association."""
        self.assertEqual(outbound_links.PROHIBITED_ON_PLATFORM_HOSTS, frozenset({"paypal.me", "venmo.com", "cash.app"}))
        self.assertEqual(outbound_links.PROHIBITED_ON_PLATFORM_PATHS, (("paypal.com", "/paypalme"),))
        self.assertRegex(outbound_links.PROHIBITED_REVIEWED, r"^\d{4}-\d{2}-\d{2}$")

    def test_no_payment_handle_is_also_trusted(self):
        for host in outbound_links.PROHIBITED_ON_PLATFORM_HOSTS:
            self.assertFalse(social_links.host_matches(host, social_links.PLATFORM_LINKABLE_HOSTS), host)

    def test_a_payment_handle_is_refused_on_a_shared_address_and_linked_on_the_tenants_own(self):
        """As it always was: the restriction is the shared address's, and is not widened here."""
        for url in ("https://paypal.me/a", "https://venmo.com/u/a", "https://cash.app/$a", "https://paypal.com/paypalme/a"):
            with self.subTest(url=url):
                self.assertEqual(decide(url, own_domain=False).action, BLOCKED)
                self.assertEqual(decide(url, own_domain=True).action, DIRECT)

    def test_every_trusted_host_opens_directly_and_no_other_valid_host_does(self):
        for host in social_links.PLATFORM_LINKABLE_HOSTS:
            self.assertTrue(opens_directly_on_platform_host(f"https://{host}/acme"), host)
        self.assertFalse(opens_directly_on_platform_host("https://shop.example.org/acme"))
        self.assertEqual(decide("https://shop.example.org/acme", own_domain=False).action, CONFIRM)

    REASONS = {"": "empty", "https://github.com@evil.example/": "userinfo", "https://user:pass@github.com/": "userinfo",
               "https://evil.example\\.github.com/": "forbidden_character", "//github.com/x": "protocol_relative",
               "javascript:alert(1)": "not_a_web_address", "https://127.0.0.1/": "host", "https://github.com:0/": "port",
               "https://" + "a" * 2050 + ".com/": "too_long"}

    def test_each_refusal_is_for_its_own_reason(self):
        """Several checks would each refuse the same address. Each is kept, and says why, so that removing
        one is noticed here and not when the one behind it is changed."""
        for url, reason in self.REASONS.items():
            with self.subTest(url=url[:60]):
                self.assertEqual(parse_destination(url).reason, reason)

    def test_the_parser_alone_decides_nothing_about_trust(self):
        self.assertEqual({parse_destination(case["url"]).kind for case in CASES}, {INVALID, SAME_SITE, UNLISTED})

    def test_the_policy_reaches_no_service(self):
        """Domain code: no SDK, no network, no table."""
        source = (ROOT / "src/stripe_link/domain/outbound_links.py").read_text(encoding="utf-8")
        for name in ("boto3", "stripe", "requests", "urllib.request", "socket"):
            self.assertNotRegex(source, rf"^\s*(import|from)\s+{re.escape(name)}\b", name)


class TheOlderHostReaderTests(unittest.TestCase):
    """`same_as_host` is the floor under the identity list and the adult list. It must name a host only when
    there is exactly one host the address can be."""

    def test_an_ambiguous_address_names_no_host(self):
        for url in ("https://evil.example\\.facebook.com/x", "https://facebook.com@evil.example/",
                    "https://evil.example\\@facebook.com", "https://face book.com/", "https://evil.example%5c.facebook.com/"):
            with self.subTest(url=url):
                host = social_links.same_as_host(url)
                self.assertFalse(social_links.is_allowed_host(host), host)
                self.assertFalse(social_links.is_adult_host(url.replace("facebook.com", "onlyfans.com")))

    def test_an_ordinary_address_is_read_as_before(self):
        self.assertEqual(social_links.same_as_host("https://www.Instagram.com/acme?x=1"), "instagram.com")
        self.assertEqual(social_links.same_as_host("instagram.com/acme"), "instagram.com")
        self.assertEqual(social_links.same_as_host("http://m.facebook.com:443/a#b"), "m.facebook.com")


def _node(expr):
    node = shutil.which("node")
    proc = subprocess.run([node, "--input-type=module", "-e", expr], capture_output=True, text=True,
                          timeout=120, cwd=str(ROOT / "dashboard"))
    if proc.returncode != 0:
        raise AssertionError(proc.stderr[-2000:])
    return json.loads(proc.stdout)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class TheBuildersCopyTests(unittest.TestCase):
    """The real module, run in node: the builder must say what the page will do."""

    @classmethod
    def setUpClass(cls):
        cls.out = _node("""
            import fs from "fs";
            import * as m from "./src/composables/outboundLinks.js";
            const doc = JSON.parse(fs.readFileSync("../tests/fixtures/outbound_link_cases.json", "utf8"));
            const opt = { hostingDomain: doc.hosting_domain };
            const rows = doc.cases.map((c) => {
              const found = m.classifyDestination(c.url, opt);
              return { kind: found.kind, host: found.host, href: found.href,
                       platform: m.decideOutboundLink(c.url, { ...opt, ownDomain: false }).action,
                       own_domain: m.decideOutboundLink(c.url, { ...opt, ownDomain: true }).action,
                       said_platform: m.outboundLinkFeedback(c.url, { ...opt, ownDomain: false }),
                       said_own: m.outboundLinkFeedback(c.url, { ...opt, ownDomain: true }) };
            });
            console.log(JSON.stringify({
              rows, trusted: [...m.TRUSTED_HOSTS], own: [...m.OWN_DOMAINS], max: m.MAX_LENGTH,
              prohibitedHosts: [...m.PROHIBITED_ON_PLATFORM_HOSTS], prohibitedPaths: m.PROHIBITED_ON_PLATFORM_PATHS,
              words: m.LINK_FEEDBACK, hints: [m.PROHIBITED_HINT, m.INVALID_HINT],
              sites: [null, {}, { hosting: { custom_domain: "shop.example", verification: { verified: true } } },
                      { hosting: { custom_domain: "shop.example", verification: { verified: false } } },
                      { hosting: { custom_domain: "  ", verification: { verified: true } } },
                      { hosting: { type: "custom", verification: { verified: true } } }].map(m.siteHasOwnDomain),
              ribbon: [["redirect", "https://google.com"], ["promote_page", "https://x.jbay.uk/a"], ["redirect", "mailto:a@b.co"],
                       ["redirect", "TEL:+1555"], ["call_phone", "+1555"], ["email", "a@b.co"], ["cta", ""], ["none", ""],
                       ["redirect", ""], ["redirect", "javascript:alert(1)"], ["redirect", "/another-page"]]
                .map(([action, target]) => m.ribbonTargetFeedback(action, target, { ...opt, ownDomain: false })),
              noHosting: m.decideOutboundLink("https://x.jbay.uk/a", {}).action,
              reasons: Object.fromEntries(%s.map((url) => [url, m.parseDestination(url).reason])),
            }));
        """ % json.dumps(list(TheServerRuleTests.REASONS)))

    def test_every_case_is_decided_as_the_server_decides_it(self):
        for case, row in zip(CASES, self.out["rows"]):
            with self.subTest(url=ascii(case["url"][:80])):
                self.assertEqual({key: row[key] for key in ("kind", "host", "href", "platform", "own_domain")},
                                 {key: case[key] for key in ("kind", "host", "href", "platform", "own_domain")})

    def test_the_lists_are_the_servers_lists(self):
        self.assertEqual(sorted(self.out["trusted"]), sorted(social_links.PLATFORM_LINKABLE_HOSTS))
        self.assertEqual(len(self.out["trusted"]), len(set(self.out["trusted"])))
        self.assertEqual(tuple(self.out["own"]), social_links._OWN_DOMAINS)
        self.assertEqual(sorted(self.out["prohibitedHosts"]), sorted(outbound_links.PROHIBITED_ON_PLATFORM_HOSTS))
        self.assertEqual([tuple(pair) for pair in self.out["prohibitedPaths"]], list(outbound_links.PROHIBITED_ON_PLATFORM_PATHS))
        self.assertEqual(self.out["max"], outbound_links.MAX_LENGTH)

    def test_the_four_things_it_says(self):
        self.assertEqual(self.out["words"], {
            "direct": "Opens directly.",
            "confirm": "Visitors will see an external-site confirmation.",
            "prohibited": "Destination is not permitted.",
            "invalid": "Invalid URL.",
        })

    def test_what_it_says_follows_from_what_the_page_will_do(self):
        expected = {(DIRECT, None): "Opens directly.", (CONFIRM, None): "Visitors will see an external-site confirmation.",
                    (BLOCKED, PROHIBITED): "Destination is not permitted.", (BLOCKED, INVALID): "Invalid URL."}
        for case, row in zip(CASES, self.out["rows"]):
            for where, said in (("platform", row["said_platform"]), ("own_domain", row["said_own"])):
                with self.subTest(url=ascii(case["url"][:80]), where=where):
                    if not case["url"].strip():
                        self.assertIsNone(said)      # an empty box says nothing
                        continue
                    action = case[where]
                    kind = case["kind"] if action == BLOCKED else None
                    self.assertEqual(said["text"], expected[(action, kind)])
                    self.assertEqual(said["blocked"], action == BLOCKED)

    def test_a_refusal_says_what_to_do(self):
        """A notice needs an action the tenant can take."""
        blocked = [row["said_platform"] for row in self.out["rows"] if row["said_platform"] and row["said_platform"]["blocked"]]
        self.assertTrue(blocked)
        for said in blocked:
            self.assertIn(said["hint"], self.out["hints"])
        self.assertIn("Connect your own domain", self.out["hints"][0])
        for row in self.out["rows"]:
            if row["said_platform"] and not row["said_platform"]["blocked"]:
                self.assertNotIn("hint", row["said_platform"])

    def test_nothing_it_says_calls_an_unlisted_destination_dangerous(self):
        for words in [*self.out["words"].values(), *self.out["hints"]]:
            self.assertNotRegex(words.lower(), r"malicious|unsafe|dangerous|suspicious|scam|phish|untrusted|risky")

    def test_own_domain_is_read_as_the_renderer_reads_it(self):
        """A custom domain AND verified. Not `hosting.type`, which an older note here read instead."""
        self.assertEqual(self.out["sites"], [False, False, True, False, False, False])

    def test_the_ribbons_link_box(self):
        states = [said and said["state"] for said in self.out["ribbon"]]
        self.assertEqual(states, [CONFIRM, DIRECT, None, None, None, None, None, None, None, INVALID, DIRECT])

    def test_without_a_hosting_domain_a_free_address_is_not_assumed_to_be_ours(self):
        self.assertEqual(self.out["noHosting"], CONFIRM)

    def test_each_refusal_is_for_the_servers_reason(self):
        self.assertEqual(self.out["reasons"], TheServerRuleTests.REASONS)


class TheBuilderUsesItTests(unittest.TestCase):
    def test_each_address_field_says_what_will_happen(self):
        """Link cards, page-local social links, the tip jar's link and the ribbon's Link box."""
        self.assertEqual(BUILDER.count('data-link-feedback :data-link-state="linkFeedback(item.url).state"'), 2)
        self.assertEqual(BUILDER.count('data-link-feedback :data-link-state="linkFeedback(element.url).state"'), 1)
        self.assertEqual(BUILDER.count('data-link-feedback :data-link-state="ribbonFeedback(element).state"'), 1)
        cards = BUILDER.split("element.type === 'link_cards'", 1)[1].split("<template v-else-if", 1)[0]
        self.assertIn("linkFeedback(item.url)", cards)

    def test_a_refusal_is_an_error_beside_the_field_and_the_rest_a_note(self):
        self.assertEqual(BUILDER.count(".blocked ? 'field-error' : 'field-note'"), 4)

    def test_the_rule_is_the_composables_and_the_screen_holds_none(self):
        self.assertIn('from "../composables/outboundLinks"', BUILDER)
        for gone in ("onCustomDomainForLinks", "builderSiteHasCustomDomain", "hostingSuffixHint",
                     "only well-known", "just not clickable", "not clickable until"):
            self.assertNotIn(gone, BUILDER)
        script = BUILDER.split("<script setup>", 1)[1]
        for name in ("paypal", "substack.com", "TRUSTED_HOSTS"):
            self.assertNotIn(name, script)

    def test_no_native_dialog_was_added(self):
        source = COMPOSABLE.read_text(encoding="utf-8")
        self.assertNotRegex(source, r"\b(alert|confirm|prompt)\(")


SECTIONS = {
    "link_cards": lambda url: html_module.render_link_cards({"id": "s", "items": [{"url": url, "label": "Card"}]}),
    "page_ribbon": lambda url: html_module.render_page_ribbon(
        {"id": "s", "headline": "Head", "cta": {"action": "redirect", "target": url, "label": "Go"}}),
    "social_links": lambda url: html_module.render_social_links({"id": "s", "items": [{"url": url}]}),
    "tip_jar": lambda url: html_module.render_tip_jar({"id": "s", "url": url}),
}
ANCHOR = re.compile(r"<a ([^>]*)>")
HREF = re.compile(r"(?<![\w-])href=")


class EveryElementAsksTheSamePolicyTests(unittest.TestCase):
    """The four consumers, on a shared address and on the tenant's own domain."""

    def setUp(self):
        hosted(self)
        html_module._RENDER_ORG.clear()
        self.addCleanup(lambda: html_module._RENDER_STATE.pop("own_domain", None))

    def drawn(self, element, url, own):
        html_module._RENDER_STATE["own_domain"] = own
        markup = SECTIONS[element](url)
        anchors = ANCHOR.findall(markup)
        self.assertLessEqual(len(anchors), 1)
        return markup, (anchors[0] if anchors else None)

    def test_every_case_in_every_element(self):
        for element in SECTIONS:
            for case in CASES:
                if not case["url"].strip():
                    continue
                for own, where in ((False, "platform"), (True, "own_domain")):
                    with self.subTest(element=element, url=ascii(case["url"][:60]), own=own):
                        markup, anchor = self.drawn(element, case["url"], own)
                        if element == "page_ribbon" and case["url"].lower().startswith(("mailto:", "tel:")):
                            continue     # the ribbon's own, older allowance; tested below
                        if case[where] == BLOCKED:
                            self.assertIsNone(anchor)
                            self.assertNotIn("href=", markup)
                            continue
                        address = html_module.escape(case["href"])
                        self.assertEqual("data-sl-leave=" in anchor, case[where] == CONFIRM)
                        if case[where] == CONFIRM:
                            # A link that must ask has NO href: only the page's script can open it.
                            self.assertIn(f'data-sl-href="{address}"', anchor)
                            self.assertIsNone(HREF.search(anchor))
                            self.assertIn(f'data-sl-leave="{case["host"]}"', anchor)
                            self.assertIn('role="link" tabindex="0"', anchor)
                            self.assertEqual(markup.count("<noscript>"), 1)
                        else:
                            self.assertIn(f' href="{address}"', " " + anchor)
                            self.assertNotIn("data-sl-href", anchor)
                            self.assertNotIn("<noscript>", markup)

    def test_nothing_that_is_not_an_address_reaches_the_page_at_all(self):
        """Not as a link, and not as text a later change could turn into one. A social glyph and a tip jar
        name nothing; a card and a ribbon show only their own words."""
        for element in ("link_cards", "page_ribbon", "tip_jar"):
            for url in ("javascript:alert(1)", "https://evil.example\\.github.com/x", "//evil.example/x",
                        "https://github.com@evil.example/", "data:text/html,x"):
                for own in (False, True):
                    with self.subTest(element=element, url=url, own=own):
                        markup, anchor = self.drawn(element, url, own)
                        self.assertIsNone(anchor)
                        self.assertNotIn("evil.example", markup)
                        self.assertNotIn("javascript", markup)

    def test_a_blocked_element_is_still_shown_unlinked(self):
        self.assertIn('<div class="sl-catalog-card sl-link-card">', self.drawn("link_cards", "https://paypal.me/a", False)[0])
        self.assertIn("is-unlinked", self.drawn("social_links", "https://paypal.me/a", False)[0])
        self.assertIn('<span class="sl-tip-jar-btn is-unlinked">', self.drawn("tip_jar", "https://paypal.me/a", False)[0])
        ribbon = self.drawn("page_ribbon", "https://paypal.me/a", False)[0]
        self.assertIn("Head", ribbon)
        self.assertNotIn("sl-ribbon-cta", ribbon)      # as a ribbon with no usable link always was

    def test_how_a_link_opens(self):
        """Every external link a tenant typed is nofollow ugc noopener, in all four elements. One that opens
        directly opens in a new tab; one that asks is opened by the script, in a new tab, on Continue."""
        for element in SECTIONS:
            for own in (False, True):
                with self.subTest(element=element, own=own):
                    direct = self.drawn(element, "https://github.com/acme", own)[1]
                    self.assertIn('rel="nofollow ugc noopener" target="_blank"', direct)
                    unlisted = self.drawn(element, "https://shop.example.org/acme", own)[1]
                    self.assertIn('rel="nofollow ugc noopener"', unlisted)
                    self.assertEqual('target="_blank"' in unlisted, own)

    def test_a_ribbon_to_one_of_our_own_pages_stays_followable(self):
        """The site's own navigation, not a tenant's outbound link. The other three elements mark our own
        hosts nofollow as they always did; that is not changed here."""
        self.assertEqual(self.drawn("page_ribbon", f"https://nora.{HOSTING}/a", False)[1],
                         f'class="sl-ribbon-cta" href="https://nora.{HOSTING}/a" rel="noopener" target="_blank"')
        for element in ("link_cards", "social_links", "tip_jar"):
            self.assertIn('rel="nofollow ugc noopener"', self.drawn(element, f"https://nora.{HOSTING}/a", False)[1])

    def test_a_section_says_why_a_link_does_nothing_without_the_script(self):
        for element in SECTIONS:
            with self.subTest(element=element):
                markup = self.drawn(element, "https://shop.example.org/acme", False)[0]
                self.assertEqual(markup.count('<noscript><p class="sl-leave-noscript">'), 1)
                self.assertIn("need JavaScript to open", markup)
                self.assertNotIn("<noscript>", self.drawn(element, "https://shop.example.org/acme", True)[0])
                self.assertNotIn("<noscript>", self.drawn(element, "https://paypal.me/acme", False)[0])

    def test_one_explanation_for_a_section_of_many(self):
        html_module._RENDER_STATE["own_domain"] = False
        markup = html_module.render_link_cards({"id": "s", "items": [
            {"url": f"https://shop{i}.example.org/a", "label": f"Card {i}"} for i in range(4)]})
        self.assertEqual(markup.count("<noscript>"), 1)
        self.assertLess(markup.rindex("</a>"), markup.index("<noscript>"))      # after the cards, not inside one

    def test_what_is_counted_is_what_was_counted(self):
        """The click id is taken from the address as typed, so existing counts stay with their link; the
        ribbon was never counted and still is not."""
        typed = "HTTPS://GitHub.com/Acme"
        for element in SECTIONS:
            with self.subTest(element=element):
                anchor = self.drawn(element, typed, False)[1]
                self.assertIn('href="https://github.com/Acme"', anchor)
                if element == "page_ribbon":
                    self.assertNotIn("data-sl-link", anchor)
                else:
                    self.assertIn(f'data-sl-link="{html_module.link_click_id(typed)}"', anchor)

    def test_the_adult_warning_is_its_own_question(self):
        for element in ("link_cards", "social_links", "tip_jar"):
            with self.subTest(element=element):
                adult = self.drawn(element, "https://onlyfans.com/acme", False)[1]
                self.assertIn('data-sl-adult="1"', adult)
                self.assertNotIn("data-sl-leave", adult)
                unlisted = self.drawn(element, "https://shop.example.org/acme", False)[1]
                self.assertNotIn("data-sl-adult", unlisted)
                self.assertIn("data-sl-leave", unlisted)
                self.assertIn('data-sl-adult="1"', self.drawn(element, "https://onlyfans.com/acme", True)[1])

    def test_a_page_on_the_same_site(self):
        for element in SECTIONS:
            with self.subTest(element=element):
                anchor = self.drawn(element, "/another-page", False)[1]
                self.assertIn('href="/another-page"', anchor)
                self.assertNotIn("target=", anchor)
                self.assertNotIn("data-sl-leave", anchor)

    def test_the_ribbon_written_exactly_as_before_where_nothing_changed(self):
        for url, attrs in ((f"https://nora.{HOSTING}/a", f'href="https://nora.{HOSTING}/a" rel="noopener" target="_blank"'),
                           ("/another-page", 'href="/another-page" rel="noopener"'),
                           ("mailto:hello@example.org", 'href="mailto:hello@example.org" rel="noopener"'),
                           ("tel:+15550101234", 'href="tel:+15550101234" rel="noopener"')):
            with self.subTest(url=url):
                self.assertEqual(self.drawn("page_ribbon", url, False)[1], f'class="sl-ribbon-cta" {attrs}')

    def test_the_ribbons_other_actions_are_untouched(self):
        html_module._RENDER_STATE["own_domain"] = False
        phone = html_module.render_page_ribbon({"headline": "H", "cta": {"action": "call_phone", "target": "+15550101234", "label": "Call"}})
        self.assertIn('href="tel:+15550101234"', phone)
        email = html_module.render_page_ribbon({"headline": "H", "cta": {"action": "email", "target": "a@example.org", "label": "Mail"}})
        self.assertIn('href="mailto:a@example.org"', email)
        none = html_module.render_page_ribbon({"headline": "H", "cta": {"action": "none", "target": "https://x.example", "label": "No"}})
        self.assertNotIn("<a ", none)

    def test_a_promoted_page_goes_through_the_same_policy(self):
        html_module._RENDER_STATE["own_domain"] = False
        ours = html_module.render_page_ribbon({"headline": "H", "cta": {"action": "promote_page", "target": f"https://nora.{HOSTING}/a", "label": "Go"}})
        self.assertNotIn("data-sl-leave", ours)
        elsewhere = html_module.render_page_ribbon({"headline": "H", "cta": {"action": "promote_page", "target": "https://shop.example.org/a", "label": "Go"}})
        self.assertIn('data-sl-leave="shop.example.org"', elsewhere)
        self.assertIsNone(HREF.search(elsewhere))

    def test_the_whole_card_is_the_link_with_or_without_a_picture(self):
        html_module._RENDER_STATE["own_domain"] = False
        for image in ("https://cdn.example.com/a.jpg", ""):
            for url in ("https://github.com/a", "https://shop.example.org/a"):
                with self.subTest(image=bool(image), url=url):
                    item = {"url": url, "label": "Card", "description": "A line"}
                    if image:
                        item["image"] = image
                    markup = html_module.render_link_cards({"id": "s", "items": [item]})
                    inside = markup.split("<a ", 1)[1].split("</a>", 1)[0]
                    self.assertIn("sl-catalog-title", inside)
                    self.assertIn("sl-link-card-note", inside)
                    self.assertEqual("<img" in inside, bool(image))
                    self.assertEqual(markup.count("<a "), 1)


class OneRuleInTheRendererTests(unittest.TestCase):
    def test_no_element_decides_for_itself(self):
        self.assertEqual(RENDERER.count("decide_outbound_link("), 1)
        self.assertNotIn("linkable_on_platform_host", RENDERER)
        self.assertNotIn("PLATFORM_LINKABLE_HOSTS", RENDERER)
        for function in (html_module.render_link_cards, html_module.render_tip_jar,
                         html_module.render_social_links, html_module.render_page_ribbon):
            source = inspect.getsource(function)
            self.assertIn("outbound_link(", source, function.__name__)
            self.assertNotIn("own_domain", source, function.__name__)
        for function in (html_module.render_link_cards, html_module.render_tip_jar, html_module._social_link_item):
            self.assertNotIn("href=", inspect.getsource(function), function.__name__)

    def test_the_old_rule_is_gone_from_the_module_that_held_it(self):
        self.assertFalse(hasattr(social_links, "linkable_on_platform_host"))


class TheConfirmationTests(unittest.TestCase):
    """What the page's script holds. What it DOES is tests/test_outbound_links_in_a_browser.py."""

    def script(self, kind="published"):
        return html_module.render_outbound_link_script({"page_id": "page_1"}, kind, "https://api.example")

    def test_what_it_says(self):
        script = self.script()
        for words in ("You&#39;re leaving this site.", "This website is not operated or endorsed by Junior Bay.",
                      ">Go back</button>", ">Continue to website</button>"):
            self.assertIn(words, script)

    def test_it_says_nothing_about_what_is_there(self):
        leave = self.script().split("leave: {", 1)[1].split("adult: {", 1)[0].lower()
        self.assertNotRegex(leave, r"malicious|unsafe|dangerous|suspicious|scam|phish|untrusted|risk|adult|18")

    def test_the_host_is_written_as_text(self):
        script = self.script()
        self.assertIn("textContent = a.getAttribute('data-sl-leave')", script)
        self.assertEqual(script.count("innerHTML"), 1)       # the dialog's own fixed markup, once

    def test_it_is_a_dialog_with_a_name_and_a_description(self):
        leave = self.script().split("leave: {", 1)[1].split("adult: {", 1)[0]
        for part in ('role="dialog"', 'aria-modal="true"', 'aria-labelledby="sl-leave-title"',
                     'aria-describedby="sl-leave-note"'):
            self.assertIn(part, leave)

    def test_it_is_on_a_preview_as_well_as_a_published_page(self):
        """A safety control, not analytics, exactly as the adult warning is."""
        for kind in ("published", "preview"):
            self.assertIn("sl-leave-gate", self.script(kind))
        self.assertIn("sl-leave-gate", html_module.render_outbound_link_script({}, "preview", None))

    def test_a_link_that_asks_is_not_counted_when_it_is_pressed(self):
        pointer = self.script().split("'pointerdown'", 1)[1].split("}, true);", 1)[0]
        self.assertIn("!a.hasAttribute('data-sl-leave')", pointer)
        self.assertIn("!a.hasAttribute('data-sl-adult')", pointer)

    def test_focus_starts_on_go_back_and_the_adult_warning_starts_where_it_did(self):
        script = self.script()
        leave = script.split("leave: {", 1)[1].split("adult: {", 1)[0]
        adult = script.split("adult: {", 1)[1].split("};", 1)[0]
        self.assertIn("start: '.sl-notice-cancel'", leave)
        self.assertNotIn("start:", adult)
        self.assertIn("o.querySelector(g.start || '.sl-notice-ok')", script)

    def test_only_the_script_holds_the_way_to_a_link_that_asks(self):
        script = self.script()
        self.assertIn("a.getAttribute('data-sl-href') || a.getAttribute('href')", script)
        self.assertEqual(script.count("getAttribute('data-sl-href')"), 1)       # read in one place: where it opens

    def test_enter_works_on_a_link_with_no_href(self):
        script = self.script()
        keys = script.split("e.key !== 'Enter'", 1)[1].split("});", 1)[0]
        self.assertIn("hasAttribute('data-sl-leave')", keys)
        self.assertIn("e.target.click()", keys)

    def test_the_adult_warning_reads_as_it_did(self):
        script = self.script()
        for words in ("This link may contain adult content. You must be 18 or older to continue.",
                      ">Cancel</button>", ">Continue (18+)</button>", ">18+</div>", 'role="alertdialog"'):
            self.assertIn(words, script)

    def test_nothing_is_remembered(self):
        script = self.script()
        self.assertNotIn("sessionStorage", script)
        self.assertNotIn("cookie", script)
        self.assertEqual(script.count("localStorage"), 1)    # the visitor id the counter already read

    def test_no_browser_dialog(self):
        self.assertNotRegex(self.script(), r"\b(confirm|alert|prompt)\(")

    def test_the_styles_it_needs_are_in_the_page(self):
        self.assertIn(".sl-leave-host{", RENDERER)
        self.assertIn("overflow-wrap:anywhere", RENDERER.split(".sl-leave-host{", 1)[1].split("}", 1)[0])
        self.assertIn(".sl-leave-note{", RENDERER)
        self.assertIn("[data-sl-leave]{cursor:pointer}", RENDERER)
        self.assertIn(".sl-leave-noscript{", RENDERER)


if __name__ == "__main__":
    unittest.main()
