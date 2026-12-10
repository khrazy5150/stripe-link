"""Checkout returns the buyer only to where the tenant's pages are served (plans/TODO.md, HIGH, 2026-12-10).

Before this, `/checkout`, `/cart/checkout`, booking checkout and the post-purchase Checkout fallback handed any
request-supplied `success_url`/`cancel_url` to Stripe, so a crafted link could send a buyer through a real
merchant's checkout and on to a site of the link-maker's choosing.
"""
import json
import unittest
from unittest import mock

from stripe_link import return_url_policy
from stripe_link.domain import return_urls

API_HOST = "dev.juniorbay.com"
ENV = {"PAGES_DISTRIBUTION_DOMAIN": "d123.cloudfront.net", "PREVIEW_DISTRIBUTION_DOMAIN": "d456.cloudfront.net",
       "CREATOR_HOSTING_DOMAIN": "test.jbay.page", "TEST_SERVE_DOMAIN": "dev-test.juniorbay.com"}


def site(platform="shop-test.jbay.be", custom="", verified=False):
    hosting = {"platform_hostname": platform}
    if custom:
        hosting.update({"custom_domain": custom, "verification": {"verified": verified}})
    return {"tenant_id": "tenant_demo", "site_id": "site_1", "hosting": hosting}


class FakeSites:
    def __init__(self, *sites):
        self.sites = list(sites)

    def list_for_tenant(self, tenant_id):
        return [s for s in self.sites if s["tenant_id"] == tenant_id]


class BrokenSites:
    def list_for_tenant(self, tenant_id):
        raise RuntimeError("dynamo down")


def event(host=API_HOST):
    return {"requestContext": {"domainName": host}}


class TheRule(unittest.TestCase):
    hosts = {"shop.example.com", API_HOST}

    def test_an_allowed_https_host_passes(self):
        self.assertEqual(return_urls.refusal("https://shop.example.com/p?checkout=success", self.hosts), "")

    def test_refusals_are_named(self):
        cases = {
            "": "missing",
            "http://shop.example.com/p": "not_https",
            "javascript:alert(1)": "not_https",
            "https://evil.example/p": "host_not_allowed",
            "https://shop.example.com.evil.example/p": "host_not_allowed",
            "https://shop.example.com@evil.example/p": "no_host",
            "https://shop.example.com:8443/p": "no_host",
            "https://" + "a" * 2001: "too_long",
            "//evil.example/p": "not_https",
        }
        for url, reason in cases.items():
            with self.subTest(url=url[:40]):
                self.assertEqual(return_urls.refusal(url, self.hosts), reason)

    def test_host_matching_ignores_case_and_a_trailing_dot(self):
        self.assertEqual(return_urls.refusal("https://SHOP.Example.com./p", self.hosts), "")

    def test_a_custom_domain_counts_only_once_verified_and_with_or_without_www(self):
        self.assertEqual(return_urls.site_hosts(site(custom="www.acme.com", verified=False), domain_verified=False),
                         {"shop-test.jbay.be"})
        self.assertEqual(return_urls.site_hosts(site(custom="www.acme.com", verified=True), domain_verified=True),
                         {"shop-test.jbay.be", "acme.com", "www.acme.com"})


class FakeDocs:
    """A tenant-keyed repository: `get(tenant_id, id)` finds only that tenant's documents."""

    def __init__(self, **owned):
        self.owned = owned

    def get(self, tenant_id, document_id):
        return {"id": document_id} if document_id in self.owned.get(tenant_id, ()) else None


class BrokenDocs:
    def get(self, tenant_id, document_id):
        raise RuntimeError("dynamo down")


PAGES = FakeDocs(tenant_demo={"page_mine"}, tenant_other={"page_theirs"})
ROUTES = FakeDocs(tenant_demo={"codemine"}, tenant_other={"codetheirs"})
MINE = site(platform="mine.jbay.be", custom="acme.com", verified=True)
THEIRS = dict(site(platform="theirs.jbay.be"), tenant_id="tenant_other")


def refuse(url, *, ev=None, sites=(MINE, THEIRS), pages=PAGES, routes=ROUTES, tenant="tenant_demo"):
    with mock.patch("builtins.print"):
        reason = return_url_policy.refuse_return_urls(
            ev or event(), tenant, success_url=url, cancel_url=url, endpoint="checkout",
            sites_repos=[FakeSites(*sites)], environ=ENV, pages_repos=[pages], routes_repo=routes)
    return reason.partition(":")[2]


class TheHosts(unittest.TestCase):
    def hosts(self, *sites, ev=None):
        return return_url_policy.allowed_hosts(ev or event(), "tenant_demo", sites_repos=[FakeSites(*sites)], environ=ENV)

    def test_the_tenants_own_sites_only(self):
        hosts = self.hosts(MINE, THEIRS)
        self.assertEqual(hosts, {"mine.jbay.be", "acme.com", "www.acme.com"})

    def test_a_shared_host_is_never_a_tenants_own(self):
        """Even if a Site document named one: the host would then admit every path on it."""
        for shared in ("d123.cloudfront.net", API_HOST, "test.jbay.page", "dev-test.juniorbay.com"):
            with self.subTest(host=shared):
                self.assertNotIn(shared, self.hosts(site(platform=shared)))
                self.assertNotIn(shared, self.hosts(site(custom=shared, verified=True)))

    def test_the_shared_hosts_are_known_by_kind(self):
        self.assertEqual(return_url_policy.shared_hosts(event(), environ=ENV), {
            API_HOST: {"api"}, "dev-test.juniorbay.com": {"api"}, "d123.cloudfront.net": {"pages_cdn"},
            "d456.cloudfront.net": {"preview_cdn"}, "test.jbay.page": {"creator"}})

    def test_an_unreadable_site_list_narrows_never_widens(self):
        hosts = return_url_policy.allowed_hosts(event(), "tenant_demo", sites_repos=[BrokenSites()], environ=ENV)
        self.assertEqual(hosts, set())

    def test_a_refusal_is_logged_with_host_and_reason_not_the_url(self):
        with mock.patch("builtins.print") as printed:
            reason = return_url_policy.refuse_return_urls(
                event(), "tenant_demo", success_url=f"https://{API_HOST}/pages/page_mine/post-checkout/next?x=1",
                cancel_url="https://evil.example/steal?token=secret", endpoint="checkout",
                sites_repos=[FakeSites(site())], environ=ENV, pages_repos=[PAGES], routes_repo=ROUTES)
        self.assertEqual(reason, "cancel_url:host_not_allowed")
        logged = printed.call_args[0][0]
        self.assertEqual(json.loads(logged)["return_url_refused"]["host"], "evil.example")
        self.assertNotIn("secret", logged)


class SharedHostsDoNotCrossTenants(unittest.TestCase):
    """The pages CDN, preview CDN, creator apex, API and test viewer serve every tenant. On them the host proves
    nothing, so the path must name something THIS tenant owns (2026-12-10)."""

    def test_the_tenants_own_paths_pass(self):
        for url in (
            "https://d123.cloudfront.net/page_mine/index.html?checkout=success",
            "https://d123.cloudfront.net/test/page_mine/index.html",
            "https://d123.cloudfront.net/test/page_mine__extras/index.html",
            "https://d123.cloudfront.net/page_mine/sale/index.html",
            "https://d456.cloudfront.net/preview/tenant_demo/page_mine/index.html",
            "https://d456.cloudfront.net/preview/test/tenant_demo/page_mine/index.html",
            f"https://{API_HOST}/pages/page_mine/post-checkout/next?outcome=accept&session_id={{CHECKOUT_SESSION_ID}}",
            "https://dev-test.juniorbay.com/published/codemine",
            "https://dev-test.juniorbay.com/preview/codemine/sale",
            "https://test.jbay.page/mine",
            "https://test.jbay.page/mine/links",
            "https://mine.jbay.be/anything/at/all",
            "https://www.acme.com/sale",
        ):
            with self.subTest(url=url[:60]):
                self.assertEqual(refuse(url), "")

    def test_another_tenants_path_on_the_same_host_is_refused(self):
        for url in (
            "https://d123.cloudfront.net/page_theirs/index.html",
            "https://d123.cloudfront.net/test/page_theirs/index.html",
            "https://d123.cloudfront.net/test/page_theirs__upsell_1/index.html",
            "https://d456.cloudfront.net/preview/tenant_other/page_theirs/index.html",
            "https://d456.cloudfront.net/preview/test/tenant_other/page_mine/index.html",
            f"https://{API_HOST}/pages/page_theirs/post-checkout/next?outcome=accept",
            "https://dev-test.juniorbay.com/published/codetheirs",
            "https://dev-test.juniorbay.com/preview/codetheirs",
            "https://test.jbay.page/theirs",
        ):
            with self.subTest(url=url[:60]):
                self.assertEqual(refuse(url), "path_not_owned")

    def test_a_hostname_or_username_the_site_was_renamed_from_is_still_the_tenants(self):
        renamed = {"tenant_id": "tenant_demo", "site_id": "s", "hosting": {
            "platform_hostname": "new.jbay.be", "retired_hostnames": ["old.jbay.be"],
            "creator_username": "newname", "retired_usernames": ["oldname"]}}
        self.assertEqual(refuse("https://old.jbay.be/p", sites=(renamed,)), "")
        self.assertEqual(refuse("https://test.jbay.page/oldname", sites=(renamed,)), "")
        self.assertEqual(refuse("https://old.jbay.be/p", sites=(renamed,), tenant="tenant_other"), "host_not_allowed")
        self.assertEqual(refuse("https://test.jbay.page/oldname", sites=(renamed,), tenant="tenant_other"),
                         "path_not_owned")

    def test_another_tenants_own_host_is_refused(self):
        self.assertEqual(refuse("https://theirs.jbay.be/"), "host_not_allowed")

    def test_a_path_that_names_nothing_is_refused(self):
        for url in (
            "https://d123.cloudfront.net/",
            "https://d123.cloudfront.net/test/",
            "https://d456.cloudfront.net/tenant_demo/page_mine/index.html",   # not under /preview
            f"https://{API_HOST}/",
            f"https://{API_HOST}/checkout?success_url=https://evil.example",
            f"https://{API_HOST}/pages/page_mine",                            # no route below the page
            "https://test.jbay.page/",
        ):
            with self.subTest(url=url[:60]):
                self.assertEqual(refuse(url), "path_not_owned")

    def test_a_path_the_browser_would_rewrite_is_no_claim(self):
        """`/page_mine/../page_theirs/` loads THEIR page. Dot segments, empty segments, backslashes and any
        percent-encoding are refused outright; every legitimate path on a shared host is plain ids."""
        for url in (
            "https://d123.cloudfront.net/page_mine/../page_theirs/index.html",
            "https://d123.cloudfront.net/page_mine/%2e%2e/page_theirs/index.html",
            "https://d123.cloudfront.net/page_mine%2f..%2fpage_theirs/index.html",
            "https://d123.cloudfront.net//page_theirs/index.html",
            "https://d123.cloudfront.net/page_mine\\..\\page_theirs/index.html",
            "https://d123.cloudfront.net/./page_mine/index.html",
            f"https://{API_HOST}/pages/page_mine/../page_theirs/post-checkout/next",
            "https://d456.cloudfront.net/preview/tenant_demo/../tenant_other/page_theirs/index.html",
        ):
            with self.subTest(url=url[:70]):
                self.assertEqual(refuse(url), "path_not_owned")

    def test_a_claim_is_read_as_the_host_kind_reads_it_not_as_the_attacker_names_it(self):
        # A page id of mine in a position the CDN does not read as the page:
        self.assertEqual(refuse("https://d123.cloudfront.net/page_theirs/page_mine/index.html"), "path_not_owned")
        # My tenant id on the PAGES cdn is not a claim there (that layout is the preview CDN's):
        self.assertEqual(refuse("https://d123.cloudfront.net/preview/tenant_demo/page_theirs/index.html"),
                         "path_not_owned")
        # A route code is not a page id, and the reverse:
        self.assertEqual(refuse(f"https://{API_HOST}/pages/codemine/post-checkout/next"), "path_not_owned")
        self.assertEqual(refuse("https://dev-test.juniorbay.com/published/page_mine"), "path_not_owned")

    def test_unreadable_records_refuse_never_admit(self):
        self.assertEqual(refuse("https://d123.cloudfront.net/page_mine/index.html", pages=BrokenDocs()),
                         "path_not_owned")
        self.assertEqual(refuse("https://dev-test.juniorbay.com/published/codemine", routes=BrokenDocs()),
                         "path_not_owned")

    def test_the_other_tenant_gets_the_mirror_image(self):
        self.assertEqual(refuse("https://d123.cloudfront.net/page_theirs/index.html", tenant="tenant_other"), "")
        self.assertEqual(refuse("https://d123.cloudfront.net/page_mine/index.html", tenant="tenant_other"),
                         "path_not_owned")


class TheApiHostIsNotTheClients(unittest.TestCase):
    """The API host comes from `requestContext.domainName`, which API Gateway sets from the domain it routed
    by. No header a client can send is read."""

    FORGED = {"Host": "evil.example", "host": "evil.example", "X-Forwarded-Host": "evil.example",
              "x-forwarded-host": "evil.example", "Forwarded": "host=evil.example", "X-Original-Host": "evil.example",
              "X-Host": "evil.example", "Origin": "https://evil.example", "Referer": "https://evil.example/x"}

    def forged_event(self, domain=API_HOST):
        return {"requestContext": {"domainName": domain}, "headers": dict(self.FORGED),
                "multiValueHeaders": {k: [v] for k, v in self.FORGED.items()}}

    def test_forged_headers_add_no_host(self):
        ev = self.forged_event()
        self.assertNotIn("evil.example", return_url_policy.shared_hosts(ev, environ=ENV))
        self.assertNotIn("evil.example", return_url_policy.allowed_hosts(ev, "tenant_demo",
                                                                           sites_repos=[FakeSites(MINE)], environ=ENV))

    def test_a_return_to_the_forged_host_is_refused(self):
        self.assertEqual(refuse("https://evil.example/pages/page_mine/post-checkout/next", ev=self.forged_event()),
                         "host_not_allowed")

    def test_the_real_api_host_still_needs_the_tenants_own_page(self):
        ev = self.forged_event()
        self.assertEqual(refuse(f"https://{API_HOST}/pages/page_mine/post-checkout/next", ev=ev), "")
        self.assertEqual(refuse(f"https://{API_HOST}/pages/page_theirs/post-checkout/next", ev=ev), "path_not_owned")

    def test_no_api_gateway_context_means_no_api_host(self):
        ev = {"headers": dict(self.FORGED)}
        self.assertNotIn("evil.example", return_url_policy.shared_hosts(ev, environ=ENV))
        self.assertEqual(refuse("https://evil.example/pages/page_mine/post-checkout/next", ev=ev), "host_not_allowed")

    def test_the_module_reads_no_request_header(self):
        source = open(return_url_policy.__file__).read()
        code = source.split('"""', 2)[2]   # past the module docstring, which names the headers it ignores
        for needle in ("headers", "Host", "Forwarded", "Origin", "Referer"):
            self.assertNotIn(needle, code, f"the policy must not read {needle!r} from the request")


class EveryEndpointRefuses(unittest.TestCase):
    """The four public entry points that hand return URLs to Stripe."""

    def setUp(self):
        patcher = mock.patch.object(return_url_policy, "allowed_hosts", return_value={"shop-test.jbay.be", API_HOST})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_checkout(self):
        from handlers.checkout import handler
        response = handler({"httpMethod": "GET", "queryStringParameters": {
            "clientID": "tenant_demo", "offer": "offer_x", "mode": "test",
            "success_url": "https://shop-test.jbay.be/p?checkout=success", "cancel_url": "https://evil.example/"}},
            None, offers_repo=mock.Mock(), products_repo=mock.Mock())
        self.assertEqual(response["statusCode"], 400)
        self.assertEqual(json.loads(response["body"])["error"], "invalid_redirect_url")

    def test_cart_checkout(self):
        from handlers.cart_checkout import handler
        response = handler({"httpMethod": "POST", "body": json.dumps({
            "tenant_id": "tenant_demo", "cart_id": "cart_1", "mode": "test",
            "success_url": "https://evil.example/", "cancel_url": "https://shop-test.jbay.be/p"})}, None)
        self.assertEqual(json.loads(response["body"])["error"], "invalid_redirect_url")

    def test_booking_checkout(self):
        from handlers import booking
        source = open(booking.__file__).read()
        # The check sits directly after the presence check, before any Stripe work.
        presence = source.index('code="missing_redirect_url")', source.index("def checkout_route"))
        guard = source.index('endpoint="booking_checkout"')
        stripe = source.index("stripe_repo = stripe_repo or stripe_keys_repository()", source.index("def checkout_route"))
        self.assertLess(presence, guard)
        self.assertLess(guard, stripe)

    def test_the_post_purchase_fallback_drops_a_foreign_pair(self):
        from handlers import upsell
        source = open(upsell.__file__).read()
        self.assertIn('endpoint="upsell_fallback"', source)
        self.assertIn('success_url = cancel_url = ""', source)


if __name__ == "__main__":
    unittest.main()
