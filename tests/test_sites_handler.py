import json
import unittest

from handlers.sites import handler
from tests.fakes import FakeDocumentRepository, FakeSubdomainRegistry


def base_site(**overrides):
    site = {
        "schema_version": "2026-07-20",
        "document_type": "site",
        "tenant_id": "tenant_demo",
        "stripe_mode": "live",
        "name": "Axel Mart",
        "status": "active",
        "hosting": {"type": "platform", "platform_hostname": "axel-mart.jbay.uk", "custom_domain": None},
        "organization": {"name": "Axel Mart", "entity_type": "OnlineStore"},
        "indexing": {"eligibility": "blocked"},
        "pages": {"/": {"page_id": "page_home01", "page_type": "landing", "enabled": True}},
    }
    site.update(overrides)
    return site


class SitesHandlerTests(unittest.TestCase):
    def setUp(self):
        self.repo = FakeDocumentRepository("site_id")
        self.registry = FakeSubdomainRegistry()

    def _post(self, site, mode=None):
        # No mode = whatever resolve_stripe_mode defaults to (test, fail-safe), which is what the old tests
        # were implicitly exercising.
        body = {**site, **({"mode": mode} if mode else {})}
        return handler({"httpMethod": "POST", "body": json.dumps(body)}, None,
                       repository=self.repo, registry=self.registry)

    def _check(self, name, site_id=None, tenant_id=None):
        params = {"name": name}
        if site_id:
            params["site_id"] = site_id
        if tenant_id:
            params["tenant_id"] = tenant_id
        resp = handler({"httpMethod": "GET", "resource": "/sites/subdomain",
                        "queryStringParameters": params}, None, repository=self.repo, registry=self.registry)
        return json.loads(resp["body"])

    def _site(self, label):
        """A Site with its OWN platform hostname: `base_site()` hardcodes one, and the subdomain registry
        is first-claim-wins, so two of them collide at the reservation long before any cap is consulted."""
        return base_site(name=label.title(),
                         hosting={"type": "platform", "platform_hostname": f"{label}.jbay.uk",
                                  "custom_domain": None},
                         # Its own route map too: `base_site()` ships a fixed page_id, and a page belongs
                         # to at most one Site, so two of them collide at `_assert_pages_unassigned`.
                         pages={"/": {"page_id": f"page_{label}", "page_type": "landing", "enabled": True}})

    def _with_cap(self, allowance):
        """Patch the tenant's allowance where the handler reads it. The resolver is pure and tested in
        test_site_cap.py; this is about the HANDLER's behaviour around it."""
        from unittest.mock import patch
        from handlers import sites as sites_handler
        return patch.object(sites_handler, "_site_allowance",
                            return_value={"allowance": allowance, "source": "plan"})

    def test_a_new_site_over_the_cap_is_refused(self):
        with self._with_cap(1):
            first = self._post(self._site("one"))
            self.assertEqual(first["statusCode"], 201)
            second = self._post(self._site("two"))
        self.assertEqual(second["statusCode"], 403)
        self.assertEqual(json.loads(second["body"])["error"], "site_cap_reached")

    def test_an_EXISTING_site_can_still_be_edited_at_the_cap(self):
        """The gate is on CREATE, never on the upsert as a whole. Gating both would lock a tenant who is
        at their limit out of editing the Sites they already have -- and out of archiving their way back
        under it, which is the only route they have."""
        with self._with_cap(1):
            created = json.loads(self._post(self._site("one"))["body"])["site"]
            again = self._post({**self._site("one"), "name": "Renamed", "site_id": created["site_id"]})
        self.assertEqual(again["statusCode"], 201)
        self.assertEqual(json.loads(again["body"])["site"]["name"], "Renamed")

    def test_an_archived_site_frees_a_slot(self):
        """Archiving is how the tenant picks which Sites stay active, so it has to free one."""
        with self._with_cap(1):
            created = json.loads(self._post(self._site("one"))["body"])["site"]
            self.repo.put({**created, "status": "archived"})
            second = self._post(self._site("two"))
        self.assertEqual(second["statusCode"], 201)

    def test_a_site_over_the_cap_is_soft_locked_for_edits(self):
        """Published pages keep serving (nothing here deletes or unpublishes); the EDITING stops."""
        with self._with_cap(2):
            one = json.loads(self._post(self._site("one"))["body"])["site"]
            two = json.loads(self._post(self._site("two"))["body"])["site"]
        self.repo.put({**one, "created_at": 100})
        self.repo.put({**two, "created_at": 200})
        with self._with_cap(1):   # a downgrade: the NEWER Site is the one that locks
            blocked = self._post({**self._site("two"), "name": "Two edited", "site_id": two["site_id"]})
            allowed = self._post({**self._site("one"), "name": "One edited", "site_id": one["site_id"]})
        self.assertEqual(blocked["statusCode"], 403)
        self.assertEqual(json.loads(blocked["body"])["error"], "site_over_cap")
        self.assertEqual(allowed["statusCode"], 201, "the Site inside the cap must still be editable")

    def test_an_unreadable_profile_fails_OPEN(self):
        """A quota that cannot resolve itself must not 500 a tenant action or stop a paying customer
        working. Enforcement degrades to ALLOWED, never to broken.

        Patched at the repository, not at `_site_allowance`: the whole point is that the function reached
        for the profile and could not have it, so stubbing the resolver would skip the code under test.
        """
        from unittest.mock import patch
        from handlers import sites as sites_handler
        broken = type("Broken", (), {"get": lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no table"))})()
        with patch("stripe_link.repositories.documents.tenant_profiles_repository", return_value=broken):
            self.assertIsNone(sites_handler._site_cap_error("tenant_demo", self.repo, "live"),
                              "an unreadable profile must not block the create")

    def _list(self):
        return json.loads(handler({"httpMethod": "GET", "queryStringParameters": {"tenant_id": "tenant_demo"}},
                                  None, repository=self.repo, registry=self.registry)["body"])

    def test_the_list_says_the_cap_before_it_bites(self):
        """The whole point of this slice: a cap a tenant only meets as a 403 reads as a bug."""
        with self._with_cap(3):
            self._post(self._site("one"))
            body = self._list()
        self.assertEqual(body["site_cap"]["allowance"], 3)
        self.assertEqual(body["site_cap"]["used"], 1)
        self.assertEqual(body["site_cap"]["remaining"], 2)
        self.assertFalse(body["site_cap"]["unlimited"])

    def test_the_list_marks_which_site_is_over_the_cap(self):
        """Carried per Site and resolved by the SERVER, so the badge and the refusal cannot disagree."""
        with self._with_cap(2):
            one = json.loads(self._post(self._site("one"))["body"])["site"]
            two = json.loads(self._post(self._site("two"))["body"])["site"]
        self.repo.put({**one, "created_at": 100})
        self.repo.put({**two, "created_at": 200})
        with self._with_cap(1):
            by_id = {s["site_id"]: s for s in self._list()["sites"]}
        self.assertFalse(by_id[one["site_id"]]["over_cap"])
        self.assertTrue(by_id[two["site_id"]]["over_cap"], "the newer Site is the one that locks")

    def test_remaining_never_goes_negative(self):
        """"-1 left" is not a sentence any screen should have to print."""
        with self._with_cap(2):
            self._post(self._site("one"))
            self._post(self._site("two"))
        with self._with_cap(1):
            body = self._list()
        self.assertEqual(body["site_cap"]["remaining"], 0)

    def test_attach_refuses_to_move_the_homepage_off_the_root(self):
        """A Site must not lose its front door to a slug tidy-up.

        Attach already refuses to place a page AT "/" and points at the homepage action; it did not stop
        the mirror image. `_attach_page_to_site` pops a page from its old slug, so attaching the homepage
        at a tidier address left the Site with NO root -- a verified custom domain answering 404 at its
        own front door, with nothing on screen to say why (2026-11-05).
        """
        site_id = json.loads(self._post(base_site())["body"])["site"]["site_id"]
        resp = self._attach(site_id, "page_home01", "/gift-ideas")
        self.assertEqual(resp["statusCode"], 400)
        self.assertEqual(json.loads(resp["body"])["error"], "homepage_move_refused")
        still = self.repo.get("tenant_demo", site_id)["pages"]
        self.assertEqual(still["/"]["page_id"], "page_home01", "the root must be untouched by a refusal")

    def test_a_NON_homepage_page_still_moves_freely(self):
        """The guard is about the ROOT, not about moving pages."""
        from unittest.mock import patch
        from handlers import sites as sites_handler
        site_id = json.loads(self._post(base_site())["body"])["site"]["site_id"]
        pages = FakeDocumentRepository("page_id")
        pages.put({"tenant_id": "tenant_demo", "page_id": "page_other", "status": "published"})
        with patch.object(sites_handler, "pages_repository", return_value=pages):
            self._attach(site_id, "page_other", "/first")
            moved = self._attach(site_id, "page_other", "/second")
        entries = json.loads(moved["body"])["site"]["pages"]
        self.assertIn("/second", entries)
        self.assertNotIn("/first", entries)

    def test_recomputing_eligibility_drops_a_stale_reason(self):
        """Every emitter wrote and none withdrew: a Site on a live custom domain stored
        `eligibility: "eligible"` beside `reasons: ["no_custom_domain"]` -- the verdict and its stated
        cause contradicting each other in one record."""
        from handlers import sites as sites_handler
        site = {**base_site(), "site_id": "site_x", "tenant_id": "tenant_demo",
                "indexing": {"eligibility": "blocked", "reasons": ["no_custom_domain"], "seo_enabled": True}}
        sites_handler._recompute_eligibility(site, "tenant_demo", 123)
        self.assertNotIn("reasons", site["indexing"])
        self.assertEqual(site["indexing"]["eligibility_updated_at"], 123)
        self.assertTrue(site["indexing"]["seo_enabled"], "unrelated keys must survive")

    def test_attach_page_rejects_reserved_funnel_slug(self):
        site_id = json.loads(self._post(base_site())["body"])["site"]["site_id"]
        resp = handler({
            "httpMethod": "POST",
            "resource": "/sites/{site_id}/pages",
            "pathParameters": {"site_id": site_id},
            "body": json.dumps({"tenant_id": "tenant_demo", "page_id": "page_up01", "slug": "/upsell"}),
        }, None, repository=self.repo, registry=self.registry)
        self.assertEqual(resp["statusCode"], 400)
        self.assertEqual(json.loads(resp["body"])["error"], "reserved_slug")

    def _attach(self, site_id, page_id, slug):
        return handler({
            "httpMethod": "POST", "resource": "/sites/{site_id}/pages",
            "pathParameters": {"site_id": site_id},
            "body": json.dumps({"tenant_id": "tenant_demo", "page_id": page_id, "slug": slug}),
        }, None, repository=self.repo, registry=self.registry)

    def test_attach_published_offer_page_records_offer_link(self):
        # Attaching a PUBLISHED offer page records its offer_id on the entry right away, so it's storefront-grid
        # eligible without a re-publish (attach-a-product-then-see-it-in-the-store works in one step).
        from unittest.mock import patch
        from handlers import sites as sites_handler
        site_id = json.loads(self._post(base_site())["body"])["site"]["site_id"]
        pages = FakeDocumentRepository("page_id")
        pages.put({"tenant_id": "tenant_demo", "page_id": "page_prod", "status": "published", "offer_id": "offer_1"})
        with patch.object(sites_handler, "pages_repository", return_value=pages):
            resp = self._attach(site_id, "page_prod", "/prod")
        self.assertEqual(json.loads(resp["body"])["site"]["pages"]["/prod"]["offer_id"], "offer_1")

    def _set_homepage(self, site_id, page_id):
        return handler({
            "httpMethod": "POST", "resource": "/sites/{site_id}/homepage",
            "pathParameters": {"site_id": site_id},
            "body": json.dumps({"tenant_id": "tenant_demo", "page_id": page_id}),
        }, None, repository=self.repo, registry=self.registry)

    def test_set_homepage_records_the_offer_link_too(self):
        """Setting the homepage places a page on the Site exactly as attaching does, so it must record the
        same link. It did not, and the gap was invisible until the homepage was itself a catalog grid: the
        listicle listed its own siblings, every one resolved through `offer_id`, and the entry the homepage
        action wrote had none -- so the page rendered with an empty grid and nothing explained why."""
        from unittest.mock import patch
        from handlers import sites as sites_handler
        site_id = json.loads(self._post(base_site())["body"])["site"]["site_id"]
        pages = FakeDocumentRepository("page_id")
        pages.put({"tenant_id": "tenant_demo", "page_id": "page_list", "status": "published", "offer_id": "offer_9"})
        with patch.object(sites_handler, "pages_repository", return_value=pages):
            resp = self._set_homepage(site_id, "page_list")
        self.assertEqual(json.loads(resp["body"])["site"]["pages"]["/"]["offer_id"], "offer_9")

    def test_set_homepage_still_refuses_to_link_a_draft(self):
        """The homepage path inherits the draft rule, not just the happy path: a draft has no live artifact."""
        from unittest.mock import patch
        from handlers import sites as sites_handler
        site_id = json.loads(self._post(base_site())["body"])["site"]["site_id"]
        pages = FakeDocumentRepository("page_id")
        pages.put({"tenant_id": "tenant_demo", "page_id": "page_wip", "status": "draft", "offer_id": "offer_8"})
        with patch.object(sites_handler, "pages_repository", return_value=pages):
            resp = self._set_homepage(site_id, "page_wip")
        self.assertNotIn("offer_id", json.loads(resp["body"])["site"]["pages"]["/"])

    def test_moving_a_page_to_a_new_slug_keeps_its_offer_link(self):
        """A MOVE must not drop what the entry already knew.

        `_attach_page_to_site` rebuilds the entry from scratch and carried only the label, so re-attaching a
        page at a different slug silently cleared `offer_id` -- dropping it from every catalog grid until it
        was published again. The fields describe the PAGE, not the slug it sits at.
        """
        from unittest.mock import patch
        from handlers import sites as sites_handler
        site_id = json.loads(self._post(base_site())["body"])["site"]["site_id"]
        pages = FakeDocumentRepository("page_id")
        pages.put({"tenant_id": "tenant_demo", "page_id": "page_prod", "status": "published", "offer_id": "offer_1"})
        with patch.object(sites_handler, "pages_repository", return_value=pages):
            self._attach(site_id, "page_prod", "/prod")
            # The move is the part under test, so the page document is unavailable for a re-read: only the
            # carry-over can supply the link here.
            with patch.object(sites_handler, "pages_repository", return_value=FakeDocumentRepository("page_id")):
                resp = self._attach(site_id, "page_prod", "/gear")
        entries = json.loads(resp["body"])["site"]["pages"]
        self.assertNotIn("/prod", entries, "the page should have moved, not been duplicated")
        self.assertEqual(entries["/gear"]["offer_id"], "offer_1")

    def test_attach_draft_page_does_not_record_offer_link(self):
        # A draft has no live artifact, so it must NOT become grid-eligible on attach (would dead-link).
        from unittest.mock import patch
        from handlers import sites as sites_handler
        site_id = json.loads(self._post(base_site())["body"])["site"]["site_id"]
        pages = FakeDocumentRepository("page_id")
        pages.put({"tenant_id": "tenant_demo", "page_id": "page_draft", "status": "draft", "offer_id": "offer_2"})
        with patch.object(sites_handler, "pages_repository", return_value=pages):
            resp = self._attach(site_id, "page_draft", "/draft")
        self.assertNotIn("offer_id", json.loads(resp["body"])["site"]["pages"]["/draft"])

    def test_create_generates_site_id_and_persists(self):
        resp = self._post(base_site())
        self.assertEqual(resp["statusCode"], 201)
        site = json.loads(resp["body"])["site"]
        self.assertRegex(site["site_id"], r"^site_[A-Za-z0-9]+$")
        self.assertTrue(site["created_at"] and site["updated_at"])
        self.assertEqual(site["hosting"]["type"], "platform")

    def test_platform_hostname_built_from_subdomain_and_config_domain(self):
        """Mode-aware since 2026-09-20: a test Site serves on `{label}-test`, not on its live twin's host.

        This test always ran in TEST mode -- `resolve_stripe_mode` defaults to test, fail-safe -- and asserted
        the live shape, which is what let the two modes share one hostname unnoticed.
        """
        import os
        from unittest.mock import patch
        site = base_site(hosting={"type": "platform", "platform_subdomain": "Axel Mart!"})
        with patch.dict(os.environ, {"PLATFORM_HOSTING_DOMAIN": "jbay.uk"}):
            resp = self._post(site)
        self.assertEqual(resp["statusCode"], 201)
        self.assertEqual(json.loads(resp["body"])["site"]["hosting"]["platform_hostname"],
                         "axel-mart-test.jbay.uk")

    def test_the_live_mode_site_keeps_the_bare_hostname(self):
        import os
        from unittest.mock import patch
        site = base_site(hosting={"type": "platform", "platform_subdomain": "Axel Mart!"})
        with patch.dict(os.environ, {"PLATFORM_HOSTING_DOMAIN": "jbay.uk"}):
            resp = self._post(site, mode="live")
        self.assertEqual(resp["statusCode"], 201)
        self.assertEqual(json.loads(resp["body"])["site"]["hosting"]["platform_hostname"],
                         "axel-mart.jbay.uk")

    def test_a_long_generated_page_name_does_not_refuse_the_site(self):
        """Prod, 2026-12-06: "Site page '/' label must be at most 80 characters" -- for a label the tenant never
        typed. The dashboard derives it from the page name, and a bundle's generated name is 97 characters."""
        name = ('Freeze-Dried Beef Liver Dog Treats + 100 Count - Dog Pee Pads - 28"x34" '
                'Absorbent Potty Training Pads Bundle Landing Page')
        resp = self._post(base_site(pages={"/": {"page_id": "page_home01", "page_type": "landing",
                                                 "label": name, "enabled": True}}))
        self.assertEqual(resp["statusCode"], 201, resp["body"])
        label = json.loads(resp["body"])["site"]["pages"]["/"]["label"]
        self.assertLessEqual(len(label), 80)
        self.assertTrue(label.endswith("\u2026"), label)
        self.assertTrue(name.startswith(label[:-1]), label)   # cut at a word, nothing invented

    def test_a_short_label_is_kept_exactly(self):
        from stripe_link.domain.sites import page_label
        self.assertEqual(page_label("  Winter   Gift Guide "), "Winter Gift Guide")
        self.assertEqual(page_label("x" * 80), "x" * 80)
        self.assertLessEqual(len(page_label("x" * 200)), 80)

    def test_create_rejects_invalid_site(self):
        resp = self._post(base_site(status="live"))       # bad status
        self.assertEqual(resp["statusCode"], 400)

    def test_one_page_belongs_to_one_site(self):
        first = json.loads(self._post(base_site(site_id="site_AAAA1"))["body"])["site"]
        # a second Site claiming the same page_id must be rejected
        resp = self._post(base_site(site_id="site_BBBB2", name="Other",
                                    pages={"/": {"page_id": "page_home01", "enabled": True}}))
        self.assertEqual(resp["statusCode"], 400)
        self.assertIn("only one Site", json.loads(resp["body"])["message"])

    def test_create_site_with_no_pages(self):
        # A brand-new tenant with no landing pages can still create their Site first.
        resp = self._post(base_site(pages={}))
        self.assertEqual(resp["statusCode"], 201)
        self.assertEqual(json.loads(resp["body"])["site"]["pages"], {})

    def test_subdomain_is_globally_unique(self):
        first = self._post(base_site(site_id="site_AAAA1", tenant_id="tenant_a"))
        self.assertEqual(first["statusCode"], 201)
        # a DIFFERENT tenant asking for the same subdomain is rejected with suggestions
        clash = self._post(base_site(site_id="site_BBBB2", tenant_id="tenant_b",
                                     name="Other", pages={"/": {"page_id": "page_zzz", "enabled": True}},
                                     hosting={"type": "platform", "platform_subdomain": "axel-mart"}))
        self.assertEqual(clash["statusCode"], 400)
        self.assertIn("already taken", json.loads(clash["body"])["message"])

    def test_resave_keeps_own_subdomain(self):
        created = json.loads(self._post(base_site(site_id="site_AAAA1"))["body"])["site"]
        again = self._post(created)   # same site re-claims its own label — idempotent
        self.assertEqual(again["statusCode"], 201)

    def test_reserved_subdomain_rejected(self):
        resp = self._post(base_site(hosting={"type": "platform", "platform_subdomain": "admin"}))
        self.assertEqual(resp["statusCode"], 400)
        self.assertIn("reserved", json.loads(resp["body"])["message"].lower())

    def test_check_subdomain_available_then_taken(self):
        avail = self._check("axel-mart")
        self.assertTrue(avail["available"])
        self.assertEqual(avail["normalized"], "axel-mart")
        self.assertEqual(avail["hostname"], "axel-mart.jbay.uk")
        self._post(base_site(site_id="site_AAAA1", hosting={"type": "platform", "platform_subdomain": "axel-mart"}))
        taken = self._check("Axel Mart")
        self.assertFalse(taken["available"])
        self.assertTrue(taken["suggestions"])

    def test_check_subdomain_owner_sees_own_as_available(self):
        self._post(base_site(site_id="site_AAAA1", hosting={"type": "platform", "platform_subdomain": "axel-mart"}))
        mine = self._check("axel-mart", site_id="site_AAAA1")
        self.assertTrue(mine["available"])

    def test_check_subdomain_same_tenant_other_site_offers_copy_to_live(self):
        # Tenant's Test Site owns the label; from a fresh Live create-form (no site_id) the SAME tenant should be
        # told it's theirs + pointed at Copy to Live, not given a dead-end "taken" with alternative names.
        self._post(base_site(site_id="site_AAAA1", tenant_id="tenant_demo",
                             hosting={"type": "platform", "platform_subdomain": "axel-mart"}))
        result = self._check("axel-mart", tenant_id="tenant_demo")
        self.assertFalse(result["available"])
        self.assertTrue(result["owned_by_you"])
        self.assertIn("Copy to Live", result["reason"])
        self.assertEqual(result["suggestions"], [])

    def test_check_subdomain_other_tenant_still_taken(self):
        self._post(base_site(site_id="site_AAAA1", tenant_id="tenant_a",
                             hosting={"type": "platform", "platform_subdomain": "axel-mart"}))
        result = self._check("axel-mart", tenant_id="tenant_b")
        self.assertFalse(result["available"])
        self.assertFalse(result["owned_by_you"])
        self.assertTrue(result["suggestions"])

    def test_check_subdomain_too_short(self):
        result = self._check("ab")
        self.assertFalse(result["available"])
        self.assertIn("at least", result["reason"])

    def test_update_same_site_keeps_its_pages(self):
        created = json.loads(self._post(base_site(site_id="site_AAAA1"))["body"])["site"]
        resp = self._post({**created, "name": "Renamed"})   # re-post same site_id = update
        self.assertEqual(resp["statusCode"], 201)
        self.assertEqual(json.loads(resp["body"])["site"]["name"], "Renamed")

    def test_get_and_list(self):
        self._post(base_site(site_id="site_AAAA1"))
        got = handler({"httpMethod": "GET", "pathParameters": {"site_id": "site_AAAA1"},
                       "queryStringParameters": {"tenant_id": "tenant_demo"}}, None, repository=self.repo)
        self.assertEqual(got["statusCode"], 200)
        listed = handler({"httpMethod": "GET", "queryStringParameters": {"tenant_id": "tenant_demo"}},
                         None, repository=self.repo)
        body = json.loads(listed["body"])
        self.assertEqual(len(body["sites"]), 1)
        self.assertEqual(body["hosting_domain"], "jbay.uk")  # env's free-tier domain, surfaced to the dashboard

    def test_list_reflects_env_hosting_domain(self):
        import os
        from unittest.mock import patch
        with patch.dict(os.environ, {"PLATFORM_HOSTING_DOMAIN": "jbay.be"}):
            listed = handler({"httpMethod": "GET", "queryStringParameters": {"tenant_id": "tenant_demo"}},
                             None, repository=self.repo)
        self.assertEqual(json.loads(listed["body"])["hosting_domain"], "jbay.be")

    def test_status_change_republishes_pages(self):
        from unittest.mock import patch
        from handlers import sites as sites_handler
        self._post(base_site(site_id="site_AAAA1"))
        pages = FakeDocumentRepository("page_id")
        pages.put({"tenant_id": "tenant_demo", "page_id": "page_home01", "status": "published", "updated_at": 1})
        with patch.object(sites_handler, "pages_repository", return_value=pages):
            handler({"httpMethod": "PATCH", "resource": "/sites/{site_id}/status",
                     "pathParameters": {"site_id": "site_AAAA1"},
                     "body": json.dumps({"tenant_id": "tenant_demo", "status": "archived"})}, None, repository=self.repo)
        self.assertNotEqual(pages.get("tenant_demo", "page_home01")["updated_at"], 1)  # re-rendered on archive

    def test_toggling_seo_enabled_republishes_pages(self):
        from unittest.mock import patch
        from handlers import sites as sites_handler
        self._post(base_site(site_id="site_AAAA1"))  # seo_enabled absent -> defaults on
        pages = FakeDocumentRepository("page_id")
        pages.put({"tenant_id": "tenant_demo", "page_id": "page_home01", "status": "published", "updated_at": 1})
        flipped = base_site(site_id="site_AAAA1")
        flipped["indexing"] = {"eligibility": "blocked", "seo_enabled": False}
        with patch.object(sites_handler, "pages_repository", return_value=pages):
            self._post(flipped)
        self.assertNotEqual(pages.get("tenant_demo", "page_home01")["updated_at"], 1)  # re-rendered when SEO flips

    def test_status_and_delete(self):
        self._post(base_site(site_id="site_AAAA1"))
        arch = handler({"httpMethod": "PATCH", "resource": "/sites/{site_id}/status",
                        "pathParameters": {"site_id": "site_AAAA1"},
                        "body": json.dumps({"tenant_id": "tenant_demo", "status": "archived"})}, None, repository=self.repo)
        self.assertEqual(json.loads(arch["body"])["site"]["status"], "archived")
        deleted = handler({"httpMethod": "DELETE", "pathParameters": {"site_id": "site_AAAA1"},
                           "queryStringParameters": {"tenant_id": "tenant_demo"}}, None, repository=self.repo)
        self.assertEqual(deleted["statusCode"], 200)
        self.assertIsNone(self.repo.get("tenant_demo", "site_AAAA1"))


if __name__ == "__main__":
    unittest.main()
