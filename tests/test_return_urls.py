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


class TheHosts(unittest.TestCase):
    def hosts(self, *sites, ev=None):
        return return_url_policy.allowed_hosts(ev or event(), "tenant_demo", sites_repos=[FakeSites(*sites)], environ=ENV)

    def test_the_api_host_the_request_arrived_on_for_funnel_navigation(self):
        self.assertIn(API_HOST, self.hosts())

    def test_the_platform_serving_hosts(self):
        self.assertTrue({"d123.cloudfront.net", "d456.cloudfront.net", "test.jbay.page", "dev-test.juniorbay.com"}
                        <= self.hosts())

    def test_the_tenants_own_sites_only(self):
        mine = site(platform="mine.jbay.be", custom="acme.com", verified=True)
        theirs = dict(site(platform="theirs.jbay.be"), tenant_id="tenant_other")
        hosts = self.hosts(mine, theirs)
        self.assertTrue({"mine.jbay.be", "acme.com", "www.acme.com"} <= hosts)
        self.assertNotIn("theirs.jbay.be", hosts)

    def test_the_request_host_comes_from_api_gateway_not_a_header(self):
        ev = {"requestContext": {"domainName": API_HOST}, "headers": {"Host": "evil.example"}}
        self.assertNotIn("evil.example", self.hosts(ev=ev))

    def test_an_unreadable_site_list_narrows_never_widens(self):
        hosts = return_url_policy.allowed_hosts(event(), "tenant_demo", sites_repos=[BrokenSites()], environ=ENV)
        self.assertNotIn("shop-test.jbay.be", hosts)
        self.assertIn(API_HOST, hosts)

    def test_a_refusal_is_logged_with_host_and_reason_not_the_url(self):
        with mock.patch("builtins.print") as printed:
            reason = return_url_policy.refuse_return_urls(
                event(), "tenant_demo", success_url=f"https://{API_HOST}/pages/p/post-checkout/next?x=1",
                cancel_url="https://evil.example/steal?token=secret", endpoint="checkout",
                sites_repos=[FakeSites(site())], environ=ENV)
        self.assertEqual(reason, "cancel_url:host_not_allowed")
        logged = printed.call_args[0][0]
        self.assertEqual(json.loads(logged)["return_url_refused"]["host"], "evil.example")
        self.assertNotIn("secret", logged)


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
