"""A landing page's server-owned fields survive an ordinary save (plans/WEBINAR_SALES.md §26.105 D, §26.127).

`short_code`, `site_id` and `republish_requested_at` are the server's. The editor posts the whole page back,
from a copy that can be old, can lack them, or can be another page's (a duplicate). Before this rule the
stored page became whatever that copy said.

Everything here runs on in-memory repositories: the handler, the Site save's own link writes, the checkout's
and the publisher's choice of a Site's shipping settings, and the real repository class over a table that
honours the condition it sends.
"""
import copy
import json
import re
import unittest
from pathlib import Path
from unittest import mock

from handlers import checkout, pages, sites
from handlers.pages import handler
from stripe_link.domain.page_fields import (CARRIED, SERVER_OWNED_PAGE_FIELDS, carry_server_owned_fields,
                                            stored_server_owned_fields)
from stripe_link.domain.shipping import config_for_site
from stripe_link.domain.sites import site_for_page, site_id_of_page
from stripe_link.repositories.documents import DynamoDocumentRepository
from tests.fakes import FakeDocumentRepository

ROOT = Path(__file__).resolve().parents[1]
TENANT, PAGE = "tenant_demo", "page_creatine_standard"
SITE_A, SITE_B = "site_AAAAAAAAAAAAAA", "site_BBBBBBBBBBBBBB"


def fixture():
    return json.loads((ROOT / "schemas" / "examples" / "page-creatine-standard.json").read_text())


def save(repository, document):
    response = handler({"httpMethod": "POST", "body": json.dumps(document)}, None, repository=repository)
    return response["statusCode"], json.loads(response["body"])


class TheInventoryTests(unittest.TestCase):
    def test_it_is_these_three_and_no_more(self):
        self.assertEqual(sorted(SERVER_OWNED_PAGE_FIELDS), ["republish_requested_at", "short_code", "site_id"])
        self.assertEqual(sorted(CARRIED), ["republish_requested_at", "site_id"])

    def test_the_handler_uses_the_one_inventory(self):
        self.assertIs(pages.SERVER_OWNED_PAGE_FIELDS, SERVER_OWNED_PAGE_FIELDS)
        source = (ROOT / "src" / "handlers" / "pages.py").read_text()
        self.assertEqual(source.count("carry_server_owned_fields(existing, document)"), 1)
        self.assertNotIn("repository.put(document)", source)         # no unconditional write of a page is left

    def test_the_rule_reads_nothing_the_browser_sent(self):
        for sent in ({}, {"site_id": None}, {"site_id": ""}, {"site_id": SITE_B}, {"site_id": 7},
                     {"republish_requested_at": 1}, {"republish_requested_at": None}):
            with self.subTest(sent=sent):
                stored = {"site_id": SITE_A, "republish_requested_at": 1798000000, "name": "stored"}
                out = carry_server_owned_fields(stored, {"name": "sent", **sent})
                self.assertEqual(out, {"name": "sent", "site_id": SITE_A, "republish_requested_at": 1798000000})
                self.assertEqual(carry_server_owned_fields({"name": "stored"}, {"name": "sent", **sent}), {"name": "sent"})
                self.assertEqual(carry_server_owned_fields(None, {"name": "sent", **sent}), {"name": "sent"})

    def test_what_is_stored_is_kept_as_stored_and_never_repaired(self):
        """An empty or null stored value is not turned into a missing one, nor a missing one into anything."""
        for stored_value in ("", None, "site_gone_not_checked"):
            with self.subTest(stored=stored_value):
                out = carry_server_owned_fields({"site_id": stored_value}, {"site_id": SITE_B})
                self.assertIn("site_id", out)
                self.assertEqual(out["site_id"], stored_value)

    def test_what_the_write_is_conditional_on(self):
        self.assertIsNone(stored_server_owned_fields(None))
        self.assertEqual(stored_server_owned_fields({"name": "x"}), {})
        self.assertEqual(stored_server_owned_fields({"short_code": "0cAAA", "site_id": SITE_A, "name": "x"}),
                         {"short_code": "0cAAA", "site_id": SITE_A})


class AnOrdinarySaveTests(unittest.TestCase):
    def setUp(self):
        self.repository = FakeDocumentRepository("page_id")
        status, body = save(self.repository, fixture())
        self.assertEqual(status, 201)
        self.code = body["page"]["short_code"]
        self.repository.set_site_id(TENANT, PAGE, SITE_A)
        self.repository.request_republish(TENANT, PAGE, now=1798000000, drafts=True)

    def stored(self):
        return self.repository.get(TENANT, PAGE)

    def owned(self):
        return {field: self.stored().get(field, "ABSENT") for field in SERVER_OWNED_PAGE_FIELDS}

    KEPT = None

    def assert_kept(self):
        self.assertEqual(self.owned(), {"short_code": self.code, "site_id": SITE_A, "republish_requested_at": 1798000000})

    def test_a_save_that_omits_them_keeps_them(self):
        status, body = save(self.repository, {**fixture(), "name": "Renamed"})
        self.assertEqual(status, 201)
        self.assert_kept()
        self.assertEqual(self.stored()["name"], "Renamed")
        self.assertEqual({f: body["page"].get(f) for f in SERVER_OWNED_PAGE_FIELDS},
                         {"short_code": self.code, "site_id": SITE_A, "republish_requested_at": 1798000000})

    def test_a_save_that_sends_nulls_keeps_them(self):
        status, _ = save(self.repository, {**fixture(), "short_code": None, "site_id": None, "republish_requested_at": None})
        self.assertEqual(status, 201)
        self.assert_kept()

    def test_a_save_that_sends_empty_values_keeps_them(self):
        status, _ = save(self.repository, {**fixture(), "short_code": "", "site_id": "", "republish_requested_at": 0})
        self.assertEqual(status, 201)
        self.assert_kept()

    def test_a_save_that_tries_to_replace_them_is_overridden(self):
        status, _ = save(self.repository, {**fixture(), "short_code": "0cOTHER", "site_id": SITE_B, "republish_requested_at": 5})
        self.assertEqual(status, 201)
        self.assert_kept()

    def test_a_value_the_validator_would_refuse_is_not_even_read(self):
        """`site_id: "nonsense"` used to fail the save. It is not the browser's field, so it is not judged."""
        status, _ = save(self.repository, {**fixture(), "site_id": "nonsense"})
        self.assertEqual(status, 201)
        self.assert_kept()

    def test_an_old_copy_cannot_withdraw_a_requested_render(self):
        self.repository.request_republish(TENANT, PAGE, now=1798000999, drafts=True)
        save(self.repository, {**fixture(), "republish_requested_at": 1798000000})
        self.assertEqual(self.stored()["republish_requested_at"], 1798000999)

    def test_a_page_with_no_link_stored_is_not_given_one(self):
        self.repository.set_site_id(TENANT, PAGE, "")
        status, _ = save(self.repository, {**fixture(), "site_id": SITE_B})
        self.assertEqual(status, 201)
        self.assertNotIn("site_id", self.stored())

    def test_every_other_field_is_still_the_browsers_to_set_or_remove(self):
        with_seo = {**fixture(), "seo": {"title": "A title"}}
        self.assertEqual(save(self.repository, with_seo)[0], 201)
        self.assertEqual(self.stored()["seo"], {"title": "A title"})
        without = fixture()
        del without["seo"]
        del without["analytics"]
        self.assertEqual(save(self.repository, without)[0], 201)
        self.assertNotIn("seo", self.stored())
        self.assertNotIn("analytics", self.stored())
        self.assert_kept()

    def test_a_refused_save_changes_nothing(self):
        before = self.stored()
        status, _ = save(self.repository, {**fixture(), "sections": [], "site_id": SITE_B})
        self.assertEqual(status, 400)
        self.assertEqual(self.stored(), before)


class APublishedPageTests(unittest.TestCase):
    """The published-page rule compares the stored page with what is being saved. The server's fields are
    made equal first, so a copy that lacks or mistakes them is still only a change of status."""

    def setUp(self):
        self.repository = FakeDocumentRepository("page_id")
        published = {**fixture(), "status": "published", "published_at": 1797000000}
        self.assertEqual(save(self.repository, published)[0], 201)
        self.published = self.repository.get(TENANT, PAGE)
        self.repository.set_site_id(TENANT, PAGE, SITE_A)
        self.repository.request_republish(TENANT, PAGE, now=1798000000)

    def test_it_can_be_unpublished_from_a_copy_that_lacks_the_link(self):
        copy_without = {key: value for key, value in self.published.items() if key not in SERVER_OWNED_PAGE_FIELDS}
        status, _ = save(self.repository, {**copy_without, "status": "draft"})
        self.assertEqual(status, 201)
        stored = self.repository.get(TENANT, PAGE)
        self.assertEqual((stored["status"], stored["site_id"], stored["republish_requested_at"], stored["short_code"]),
                         ("draft", SITE_A, 1798000000, self.published["short_code"]))

    def test_it_can_be_unpublished_from_a_copy_with_another_sites_id(self):
        status, _ = save(self.repository, {**self.published, "status": "draft", "site_id": SITE_B})
        self.assertEqual(status, 201)
        self.assertEqual(self.repository.get(TENANT, PAGE)["site_id"], SITE_A)

    def test_it_still_cannot_be_edited_while_published(self):
        status, body = save(self.repository, {**self.published, "name": "Edited while live"})
        self.assertEqual(status, 400)
        self.assertIn("Published pages cannot be modified", body["message"])
        self.assertEqual(self.repository.get(TENANT, PAGE)["name"], self.published["name"])

    def test_nor_edited_under_cover_of_an_unpublish(self):
        status, _ = save(self.repository, {**self.published, "status": "draft", "name": "Edited"})
        self.assertEqual(status, 400)
        self.assertEqual(self.repository.get(TENANT, PAGE)["status"], "published")


class ANewPageTests(unittest.TestCase):
    """A page with nothing stored under its own id starts with none of another page's identity."""

    def setUp(self):
        self.repository = FakeDocumentRepository("page_id")
        save(self.repository, {**fixture(), "status": "published", "published_at": 1797000000})
        self.repository.set_site_id(TENANT, PAGE, SITE_A)
        self.repository.request_republish(TENANT, PAGE, now=1798000000)
        self.source = self.repository.get(TENANT, PAGE)

    def test_a_first_save_stores_no_link_and_gets_a_code_of_its_own(self):
        new = {**fixture(), "page_id": "page_brand_new", "site_id": SITE_B, "republish_requested_at": 9, "short_code": "0cMINE"}
        status, body = save(self.repository, new)
        self.assertEqual(status, 201)
        stored = self.repository.get(TENANT, "page_brand_new")
        self.assertNotIn("site_id", stored)
        self.assertNotIn("republish_requested_at", stored)
        self.assertTrue(stored["short_code"])
        self.assertNotIn(stored["short_code"], ("0cMINE", self.source["short_code"]))
        self.assertEqual(body["page"]["short_code"], stored["short_code"])

    def test_a_duplicate_is_the_source_with_a_new_id_and_inherits_none_of_it(self):
        """What the dashboard's Duplicate posts: every field of the source, a new id, draft, not published."""
        duplicate = {**copy.deepcopy(self.source), "page_id": "page_copy", "name": "Copy", "status": "draft",
                     "published_at": None, "route": {**self.source["route"], "slug": "creatine-copy"}}
        status, _ = save(self.repository, duplicate)
        self.assertEqual(status, 201)
        stored = self.repository.get(TENANT, "page_copy")
        self.assertNotIn("site_id", stored)
        self.assertNotIn("republish_requested_at", stored)
        self.assertNotEqual(stored["short_code"], self.source["short_code"])
        self.assertEqual((stored["status"], stored["published_at"]), ("draft", None))
        self.assertEqual(self.repository.get(TENANT, PAGE), self.source)          # the source is untouched

    def test_a_duplicate_saved_again_still_has_no_link(self):
        duplicate = {**copy.deepcopy(self.source), "page_id": "page_copy", "status": "draft", "published_at": None}
        save(self.repository, duplicate)
        first = self.repository.get(TENANT, "page_copy")
        save(self.repository, {**duplicate, "name": "Copy, edited"})
        again = self.repository.get(TENANT, "page_copy")
        self.assertNotIn("site_id", again)
        self.assertEqual(again["short_code"], first["short_code"])


class TheSiteWorkflowTests(unittest.TestCase):
    """Attaching, moving and detaching a page are the Site save's, through its own narrow write. An ordinary
    page save neither does them nor undoes them."""

    def setUp(self):
        self.pages = FakeDocumentRepository("page_id")
        save(self.pages, fixture())

    def site(self, site_id, page_ids):
        return {"tenant_id": TENANT, "site_id": site_id,
                "pages": {f"slug-{index}": {"page_id": page_id} for index, page_id in enumerate(page_ids)}}

    def link(self):
        return self.pages.get(TENANT, PAGE).get("site_id", "ABSENT")

    def test_attach_then_save_then_move_then_save_then_detach_then_save(self):
        sites._reconcile_page_site_ids(self.site(SITE_A, [PAGE]), [], self.pages)
        self.assertEqual(self.link(), SITE_A)
        save(self.pages, {**fixture(), "name": "Edited once"})
        self.assertEqual(self.link(), SITE_A)

        sites._reconcile_page_site_ids(self.site(SITE_A, []), [PAGE], self.pages)        # leaves A
        sites._reconcile_page_site_ids(self.site(SITE_B, [PAGE]), [], self.pages)        # joins B
        self.assertEqual(self.link(), SITE_B)
        save(self.pages, {**fixture(), "name": "Edited twice", "site_id": SITE_A})       # an editor copy from before the move
        self.assertEqual(self.link(), SITE_B)

        sites._reconcile_page_site_ids(self.site(SITE_B, []), [PAGE], self.pages)        # detached
        self.assertEqual(self.link(), "ABSENT")
        save(self.pages, {**fixture(), "name": "Edited thrice", "site_id": SITE_B})
        self.assertEqual(self.link(), "ABSENT")
        self.assertEqual(self.pages.get(TENANT, PAGE)["name"], "Edited thrice")

    def test_the_site_save_still_writes_one_attribute_and_not_the_page(self):
        source = (ROOT / "src" / "handlers" / "sites.py").read_text()
        body = source[source.index("def _reconcile_page_site_ids"):]
        body = body[:body.index("\ndef ", 10)]
        self.assertEqual(body.count("pages_repo.set_site_id("), 2)
        self.assertNotIn(".put(", body)


class TenantAndModeIsolationTests(unittest.TestCase):
    """The stored page is the one under the SAME tenant, mode and id. A page that shares the id elsewhere
    gives nothing and is not touched."""

    def repo(self, table, mode):
        return DynamoDocumentRepository("jb-pages-dev", document_type="page", id_field="page_id", table=table,
                                        mode=mode, mode_scoped=True)

    def test_another_tenants_page_with_the_same_id_gives_nothing(self):
        repository = FakeDocumentRepository("page_id")
        save(repository, {**fixture(), "tenant_id": "tenant_other"})
        repository.set_site_id("tenant_other", PAGE, SITE_B)
        repository.request_republish("tenant_other", PAGE, now=1798000000, drafts=True)
        other = repository.get("tenant_other", PAGE)

        status, _ = save(repository, fixture())
        self.assertEqual(status, 201)
        mine = repository.get(TENANT, PAGE)
        self.assertNotIn("site_id", mine)
        self.assertNotIn("republish_requested_at", mine)
        self.assertNotEqual(mine["short_code"], other["short_code"])
        self.assertEqual(repository.get("tenant_other", PAGE), other)

    def test_the_same_page_in_the_other_mode_gives_nothing(self):
        """A copy into LIVE arrives carrying the TEST page's code and link. LIVE has nothing stored for it."""
        table = ConditionalTable()
        test, live = self.repo(table, "test"), self.repo(table, "live")
        self.assertEqual(save(test, fixture())[0], 201)
        test.set_site_id(TENANT, PAGE, SITE_A)
        test.request_republish(TENANT, PAGE, now=1798000000, drafts=True)
        in_test = test.get(TENANT, PAGE)

        status, body = save(live, {**in_test})
        self.assertEqual(status, 201)
        in_live = live.get(TENANT, PAGE)
        self.assertNotIn("site_id", in_live)
        self.assertNotIn("republish_requested_at", in_live)
        self.assertNotEqual(in_live["short_code"], in_test["short_code"])
        self.assertEqual((in_live["stripe_mode"], body["page"]["stripe_mode"]), ("live", "live"))
        self.assertEqual(test.get(TENANT, PAGE), in_test)

    def test_a_link_given_in_live_is_kept_in_live_and_never_reaches_test(self):
        table = ConditionalTable()
        test, live = self.repo(table, "test"), self.repo(table, "live")
        save(test, fixture())
        save(live, fixture())
        live.set_site_id(TENANT, PAGE, SITE_B)
        save(live, {**fixture(), "name": "Live edit"})
        save(test, {**fixture(), "name": "Test edit", "site_id": SITE_B})
        self.assertEqual(live.get(TENANT, PAGE)["site_id"], SITE_B)
        self.assertNotIn("site_id", test.get(TENANT, PAGE))


class ShippingAfterAnOrdinaryEditTests(unittest.TestCase):
    """A Site with its own shipping settings, its page saved from the editor's document: the checkout and
    the publisher still choose that Site's settings, and the sender identity still finds the Site."""

    CONFIG = {"zones": [{"name": "Account zone"}], "ship_from_address": {"city": "Account City"},
              "sites": {SITE_A: {"zones": [{"name": "Site A zone"}], "ship_from_address": {"city": "A City"}},
                        SITE_B: {"zones": [{"name": "Site B zone"}]}}}

    def setUp(self):
        self.pages = FakeDocumentRepository("page_id")
        save(self.pages, fixture())
        self.pages.set_site_id(TENANT, PAGE, SITE_A)

    def at_checkout(self):
        with mock.patch("stripe_link.repositories.documents.pages_repository", lambda mode=None: self.pages):
            return checkout._site_scoped(self.CONFIG, TENANT, PAGE, "test")

    def at_publish(self):
        page = self.pages.get(TENANT, PAGE)
        return config_for_site(self.CONFIG, str((page or {}).get("site_id") or ""))      # publishing.py's own expression

    def test_before_any_edit_the_sites_settings_are_chosen(self):
        self.assertEqual(self.at_checkout()["zones"], [{"name": "Site A zone"}])
        self.assertEqual(self.at_checkout()["effective_site"], SITE_A)

    def test_after_an_edit_from_a_copy_without_the_link(self):
        self.assertEqual(save(self.pages, {**fixture(), "name": "Edited"})[0], 201)
        scoped = self.at_checkout()
        self.assertEqual((scoped["zones"], scoped["ship_from_address"], scoped["effective_site"]),
                         ([{"name": "Site A zone"}], {"city": "A City"}, SITE_A))
        self.assertEqual(self.at_publish()["zones"], [{"name": "Site A zone"}])
        self.assertNotIn("sites", scoped)

    def test_after_an_edit_from_a_copy_naming_another_site(self):
        save(self.pages, {**fixture(), "site_id": SITE_B})
        self.assertEqual(self.at_checkout()["zones"], [{"name": "Site A zone"}])
        self.assertEqual(self.at_publish()["zones"], [{"name": "Site A zone"}])

    def test_after_a_null_link(self):
        save(self.pages, {**fixture(), "site_id": None})
        self.assertEqual(self.at_checkout()["effective_site"], SITE_A)

    def test_a_page_of_no_site_still_gets_the_accounts_settings_after_an_edit(self):
        self.pages.set_site_id(TENANT, PAGE, "")
        save(self.pages, {**fixture(), "site_id": SITE_B})
        scoped = self.at_checkout()
        self.assertEqual(scoped["zones"], [{"name": "Account zone"}])
        self.assertNotIn("effective_site", scoped)
        self.assertEqual(self.at_publish()["zones"], [{"name": "Account zone"}])

    def test_the_site_is_found_from_the_saved_page_in_one_read(self):
        """Sender identity and the Ads fields ask `site_for_page` with the page in hand: the link answers."""
        save(self.pages, {**fixture(), "name": "Edited"})
        sites_repo = mock.Mock()
        sites_repo.get.return_value = {"site_id": SITE_A, "organization": {"name": "Shop A"}}
        found = site_for_page(sites_repo, TENANT, PAGE, page=self.pages.get(TENANT, PAGE))
        self.assertEqual(found["organization"]["name"], "Shop A")
        sites_repo.get.assert_called_once_with(TENANT, SITE_A)
        sites_repo.list_for_tenant.assert_not_called()
        self.assertEqual(site_id_of_page(self.pages, TENANT, PAGE), SITE_A)


class Between(FakeDocumentRepository):
    """A repository in which something else writes between a save's read and its write."""

    def __init__(self, id_field, between):
        super().__init__(id_field)
        self.between, self.reads, self.refused = list(between), 0, 0

    def get(self, tenant_id, document_id):
        found = super().get(tenant_id, document_id)
        self.reads += 1
        if self.between:
            self.between.pop(0)(self)
        return found

    def put_if_fields_unchanged(self, document, *, fields, expected):
        written = super().put_if_fields_unchanged(document, fields=fields, expected=expected)
        self.refused += 0 if written else 1
        return written


class ConcurrentWriteTests(unittest.TestCase):
    """The page save reads, then writes. A Site save or a re-render request landing between the two changes
    one attribute. The write is conditional on what was read, so it is refused, and the save is made again
    from what is stored now. Nothing a Site did is written over."""

    def repository(self, *between):
        repository = Between("page_id", [])
        save(repository, fixture())
        FakeDocumentRepository.set_site_id(repository, TENANT, PAGE, SITE_A)
        repository.reads = 0
        repository.between = list(between)
        return repository

    def stored(self, repository):
        return FakeDocumentRepository.get(repository, TENANT, PAGE)

    def test_a_site_moves_the_page_while_it_is_being_saved(self):
        repository = self.repository(lambda r: r.set_site_id(TENANT, PAGE, SITE_B))
        status, body = save(repository, {**fixture(), "name": "Edited during the move"})
        self.assertEqual(status, 201)
        stored = self.stored(repository)
        self.assertEqual((stored["site_id"], stored["name"]), (SITE_B, "Edited during the move"))
        self.assertEqual(body["page"]["site_id"], SITE_B)
        self.assertEqual((repository.refused, repository.reads), (1, 2))

    def test_a_site_detaches_the_page_while_it_is_being_saved(self):
        repository = self.repository(lambda r: r.set_site_id(TENANT, PAGE, ""))
        self.assertEqual(save(repository, {**fixture(), "name": "Edited"})[0], 201)
        self.assertNotIn("site_id", self.stored(repository))
        self.assertEqual(repository.refused, 1)

    def test_a_site_attaches_the_page_while_it_is_being_saved(self):
        repository = self.repository()
        FakeDocumentRepository.set_site_id(repository, TENANT, PAGE, "")
        repository.between = [lambda r: r.set_site_id(TENANT, PAGE, SITE_B)]
        self.assertEqual(save(repository, {**fixture(), "name": "Edited"})[0], 201)
        self.assertEqual(self.stored(repository)["site_id"], SITE_B)

    def test_a_render_is_requested_while_it_is_being_saved(self):
        repository = self.repository(lambda r: r.request_republish(TENANT, PAGE, now=1798000500, drafts=True))
        self.assertEqual(save(repository, {**fixture(), "name": "Edited"})[0], 201)
        stored = self.stored(repository)
        self.assertEqual((stored["republish_requested_at"], stored["site_id"]), (1798000500, SITE_A))
        self.assertEqual(repository.refused, 1)

    def test_both_land_one_after_the_other(self):
        repository = self.repository(lambda r: r.set_site_id(TENANT, PAGE, SITE_B),
                                     lambda r: r.request_republish(TENANT, PAGE, now=1798000500, drafts=True))
        self.assertEqual(save(repository, {**fixture(), "name": "Edited"})[0], 201)
        stored = self.stored(repository)
        self.assertEqual((stored["site_id"], stored["republish_requested_at"], stored["name"]), (SITE_B, 1798000500, "Edited"))
        self.assertEqual((repository.refused, repository.reads), (2, 3))

    def test_a_page_that_never_stops_changing_is_refused_and_not_written_over(self):
        moves = [lambda r, n=n: r.set_site_id(TENANT, PAGE, f"site_MOVED{n:08d}") for n in range(10)]
        repository = self.repository(*moves)
        status, body = save(repository, {**fixture(), "name": "Never lands"})
        self.assertEqual((status, body["error"]), (409, "page_changed_elsewhere"))
        self.assertIn("Nothing was saved", body["message"])
        stored = self.stored(repository)
        self.assertEqual(stored["site_id"], f"site_MOVED{pages.SAVE_READINGS - 1:08d}")     # the last thing a Site did
        self.assertNotEqual(stored["name"], "Never lands")
        self.assertEqual((repository.reads, repository.refused), (pages.SAVE_READINGS, pages.SAVE_READINGS))

    def test_two_first_saves_of_one_page_do_not_give_it_two_codes(self):
        """The second finds the page already there, is refused, and saves again with the first one's code."""
        repository = Between("page_id", [])
        first = {}
        repository.between = [lambda r: first.update(FakeDocumentRepository.put(r, {**fixture(), "short_code": "0cFIRST"}))]
        status, body = save(repository, {**fixture(), "name": "Second"})
        self.assertEqual(status, 201)
        self.assertEqual((body["page"]["short_code"], self.stored(repository)["name"]), ("0cFIRST", "Second"))

    def test_an_undisturbed_save_reads_once_and_writes_once(self):
        repository = self.repository()
        self.assertEqual(save(repository, {**fixture(), "name": "Quiet"})[0], 201)
        self.assertEqual((repository.reads, repository.refused), (1, 0))


class ConditionalTable:
    """An in-memory table that evaluates the condition the repository sends, for the three forms it sends:
    `attribute_exists(PK)`, `attribute_not_exists(...)`, `#f = :v` and `attribute_type(#f, :null)`, joined by
    AND. Anything else is an error here, so a changed expression cannot pass unread."""

    class ConditionalCheckFailedException(Exception):
        pass

    def __init__(self):
        self.items, self.sent = {}, []

    def get_item(self, Key, **_):
        item = self.items.get((Key["PK"], Key["SK"]))
        return {"Item": dict(item)} if item else {}

    def put_item(self, Item, ConditionExpression=None, ExpressionAttributeNames=None, ExpressionAttributeValues=None):
        self.sent.append({"condition": ConditionExpression, "names": ExpressionAttributeNames, "values": ExpressionAttributeValues})
        stored = self.items.get((Item["PK"], Item["SK"]))
        if ConditionExpression is not None and not self.holds(ConditionExpression, ExpressionAttributeNames or {},
                                                              ExpressionAttributeValues or {}, stored):
            raise self.ConditionalCheckFailedException("The conditional request failed")
        self.items[(Item["PK"], Item["SK"])] = dict(Item)

    def update_item(self, Key, UpdateExpression, ConditionExpression=None, ExpressionAttributeNames=None,
                    ExpressionAttributeValues=None):
        stored = self.items.get((Key["PK"], Key["SK"]))
        if stored is None:
            raise self.ConditionalCheckFailedException("The conditional request failed")
        name = next(iter(v for k, v in ExpressionAttributeNames.items() if k in ("#s", "#r") and k in UpdateExpression))
        if UpdateExpression.startswith("REMOVE"):
            stored.pop(name, None)
        else:
            stored[name] = ExpressionAttributeValues[UpdateExpression.split("= ")[1]]

    @staticmethod
    def holds(expression, names, values, stored):
        for clause in expression.split(" AND "):
            exists = re.fullmatch(r"attribute_exists\(PK\)", clause)
            absent = re.fullmatch(r"attribute_not_exists\((PK|#f\d+)\)", clause)
            equal = re.fullmatch(r"(#f\d+) = (:v\d+)", clause)
            null = re.fullmatch(r"attribute_type\((#f\d+), :null\)", clause)
            if exists:
                ok = stored is not None
            elif absent:
                ok = stored is None or (absent.group(1) != "PK" and names[absent.group(1)] not in stored)
            elif equal:
                ok = stored is not None and names[equal.group(1)] in stored and stored[names[equal.group(1)]] == values[equal.group(2)]
            elif null:
                ok = stored is not None and names[null.group(1)] in stored and stored[names[null.group(1)]] is None and values[":null"] == "NULL"
            else:
                raise AssertionError(f"a condition this table does not know: {clause!r}")
            if not ok:
                return False
        return True


class TheRealRepositorysConditionTests(unittest.TestCase):
    """`DynamoDocumentRepository.put_if_fields_unchanged`, over a table that evaluates what it is sent."""

    FIELDS = ("short_code", "site_id", "republish_requested_at")

    def setUp(self):
        self.table = ConditionalTable()
        self.repo = DynamoDocumentRepository("jb-pages-dev", document_type="page", id_field="page_id",
                                             table=self.table, mode="test", mode_scoped=True)
        self.page = {"tenant_id": "t1", "page_id": "p1", "name": "first", "short_code": "0cAAA"}

    def put(self, document, expected):
        return self.repo.put_if_fields_unchanged(document, fields=self.FIELDS, expected=expected)

    def test_a_page_that_must_not_exist_yet(self):
        self.assertTrue(self.put(self.page, None))
        self.assertEqual(self.table.sent[-1], {"condition": "attribute_not_exists(PK)", "names": None, "values": None})
        self.assertFalse(self.put({**self.page, "name": "second"}, None))
        self.assertEqual(self.repo.get("t1", "p1")["name"], "first")

    def test_the_condition_names_every_field_present_or_absent(self):
        self.put(self.page, None)
        self.assertTrue(self.put({**self.page, "name": "second"}, {"short_code": "0cAAA"}))
        sent = self.table.sent[-1]
        self.assertEqual(sent["condition"], "attribute_exists(PK) AND #f0 = :v0 AND attribute_not_exists(#f1) "
                                            "AND attribute_not_exists(#f2)")
        self.assertEqual(sent["names"], {"#f0": "short_code", "#f1": "site_id", "#f2": "republish_requested_at"})
        self.assertEqual(sent["values"], {":v0": "0cAAA"})

    def test_a_link_given_since_the_read_refuses_the_write(self):
        self.put(self.page, None)
        self.repo.set_site_id("t1", "p1", SITE_A)
        self.assertFalse(self.put({**self.page, "name": "stale"}, {"short_code": "0cAAA"}))
        stored = self.repo.get("t1", "p1")
        self.assertEqual((stored["name"], stored["site_id"]), ("first", SITE_A))

    def test_a_link_changed_or_removed_since_the_read_refuses_the_write(self):
        self.put(self.page, None)
        self.repo.set_site_id("t1", "p1", SITE_A)
        read = {"short_code": "0cAAA", "site_id": SITE_A}
        self.repo.set_site_id("t1", "p1", SITE_B)
        self.assertFalse(self.put({**self.page, "site_id": SITE_A}, read))
        self.repo.set_site_id("t1", "p1", "")
        self.assertFalse(self.put({**self.page, "site_id": SITE_A}, read))
        self.assertNotIn("site_id", self.repo.get("t1", "p1"))

    def test_a_render_requested_since_the_read_refuses_the_write(self):
        self.put({**self.page, "status": "draft"}, None)
        self.repo.request_republish("t1", "p1", now=1798000000, drafts=True)
        self.assertFalse(self.put({**self.page, "status": "draft"}, {"short_code": "0cAAA"}))
        self.assertTrue(self.put({**self.page, "status": "draft", "republish_requested_at": 1798000000},
                                 {"short_code": "0cAAA", "republish_requested_at": 1798000000}))

    def test_a_stored_null_is_asked_for_by_type(self):
        self.put({**self.page, "site_id": None}, None)
        self.assertTrue(self.put({**self.page, "site_id": None, "name": "second"}, {"short_code": "0cAAA", "site_id": None}))
        self.assertIn("attribute_type(#f1, :null)", self.table.sent[-1]["condition"])
        self.assertEqual(self.table.sent[-1]["values"][":null"], "NULL")

    def test_a_page_deleted_since_the_read_refuses_the_write(self):
        self.put(self.page, None)
        self.table.items.clear()
        self.assertFalse(self.put({**self.page, "name": "ghost"}, {"short_code": "0cAAA"}))
        self.assertEqual(self.table.items, {})

    def test_the_mode_is_stamped_as_put_stamps_it(self):
        self.put(self.page, None)
        self.assertEqual(self.repo.get("t1", "p1")["stripe_mode"], "test")

    def test_any_other_failure_is_raised_and_not_read_as_a_refusal(self):
        class Broken(ConditionalTable):
            def put_item(self, **_):
                raise RuntimeError("AccessDeniedException")
        repo = DynamoDocumentRepository("jb-pages-dev", document_type="page", id_field="page_id", table=Broken(),
                                        mode="test", mode_scoped=True)
        with self.assertRaises(RuntimeError):
            repo.put_if_fields_unchanged(self.page, fields=self.FIELDS, expected=None)

    def test_a_number_stored_as_a_decimal_is_kept_matched_and_answered(self):
        """DynamoDB returns every number as a Decimal. The stored re-render time is one: it must be carried,
        must satisfy the condition against itself, and must not break the answer (feedback: Decimal from
        DynamoDB)."""
        from decimal import Decimal
        published = {**fixture(), "status": "published", "published_at": 1797000000}
        status, body = save(self.repo, published)
        self.assertEqual(status, 201)
        held = body["page"]                      # the copy the browser holds: as answered, before either write below
        key = next(iter(self.table.items))
        self.table.items[key]["republish_requested_at"] = Decimal("1798000000")
        self.table.items[key]["site_id"] = SITE_A
        status, body = save(self.repo, {**held, "status": "draft"})
        self.assertEqual(status, 201)
        self.assertEqual(body["page"]["republish_requested_at"], 1798000000)
        stored = self.repo.get(TENANT, PAGE)
        self.assertEqual((stored["status"], stored["republish_requested_at"], stored["site_id"]),
                         ("draft", Decimal("1798000000"), SITE_A))

    def test_the_handler_over_the_real_repository_class(self):
        self.assertEqual(save(self.repo, fixture())[0], 201)
        self.repo.set_site_id(TENANT, PAGE, SITE_A)
        self.assertEqual(save(self.repo, {**fixture(), "name": "Edited", "site_id": SITE_B})[0], 201)
        stored = self.repo.get(TENANT, PAGE)
        self.assertEqual((stored["name"], stored["site_id"]), ("Edited", SITE_A))


if __name__ == "__main__":
    unittest.main()
