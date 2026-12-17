"""The render guard (plans/WEBINAR_SALES.md §14.6): a render writes only while the stored page is still
the image it was rendered from, and a removal or unpublish always wins over a render that was running."""
import copy
import os
import unittest
from decimal import Decimal
from unittest.mock import patch

from handlers.page_publish import handler
from stripe_link.domain import publish_guard as guard
from tests import test_page_publishing as fixtures
from tests.test_page_publishing import FakeRepository, stream_image

ENV = {"ENVIRONMENT": "dev", "PAGES_BUCKET": "pages", "PAGES_PREVIEW_BUCKET": "preview",
       "PAGES_DISTRIBUTION_DOMAIN": "pages.example.com", "PREVIEW_DISTRIBUTION_DOMAIN": "preview.example.com"}


class Pages:
    """The stored pages, with a hook that runs on each read: how a test changes the page mid-render."""

    def __init__(self):
        self.documents, self.reads, self.on_read = {}, 0, None

    def put(self, page):
        self.documents[(page["tenant_id"], page["page_id"])] = copy.deepcopy(page)

    def remove(self, page):
        self.documents.pop((page["tenant_id"], page["page_id"]), None)

    def get(self, tenant_id, page_id, consistent=False):
        self.reads += 1
        if self.on_read:
            self.on_read(self.reads)
        found = self.documents.get((tenant_id, page_id))
        return copy.deepcopy(found) if found else None

    def list_for_tenant(self, tenant_id, **_):
        return [copy.deepcopy(d) for (t, _id), d in self.documents.items() if t == tenant_id]


class Comparison(unittest.TestCase):
    PAGE = {"tenant_id": "t", "page_id": "p", "status": "published", "updated_at": 5, "sections": [{"n": 1}]}

    def test_a_stream_image_and_a_table_read_of_the_same_page_are_the_same(self):
        stored = {**self.PAGE, "updated_at": Decimal("5"), "sections": [{"n": Decimal("1")}],
                  "PK": "TENANT#t", "SK": "PAGE#test#p", "GSI1PK": "x", "GSI1SK": "y"}
        self.assertEqual(guard.compare(self.PAGE, stored), guard.SAME)

    def test_any_difference_is_a_change_whatever_the_timestamps_say(self):
        self.assertEqual(guard.compare(self.PAGE, {**self.PAGE, "sections": []}), guard.CHANGED)
        self.assertEqual(guard.compare(self.PAGE, {**self.PAGE, "updated_at": 4}), guard.CHANGED)

    def test_absent_and_archived_are_gone(self):
        self.assertEqual(guard.compare(self.PAGE, None), guard.GONE)
        self.assertEqual(guard.compare(self.PAGE, {**self.PAGE, "status": "archived"}), guard.GONE)

    def test_a_deletion_is_held_back_only_by_a_page_published_again(self):
        self.assertTrue(guard.may_delete(guard.GONE, None))
        self.assertTrue(guard.may_delete(guard.SAME, self.PAGE))
        self.assertTrue(guard.may_delete(guard.CHANGED, {**self.PAGE, "status": "draft"}))
        self.assertFalse(guard.may_delete(guard.CHANGED, self.PAGE))


class Stream(unittest.TestCase):
    """Real renders through the stream handler, with a pages table behind the guard. The renderer's own
    fixture is borrowed; its tests are not inherited."""

    def setUp(self):
        fixtures.PagePublishingTests.setUp(self)
        self.page = {**self.page, "status": "published"}
        self.pages = Pages()
        self.pages.put(self.page)

    def record(self, new=None, old=None, name="MODIFY", event_id="r1"):
        body = {}
        if new is not None:
            body["NewImage"] = stream_image(new)
        if old is not None:
            body["OldImage"] = stream_image(old)
        return {"eventID": event_id, "eventName": name, "dynamodb": body}

    def run_stream(self, *records, **overrides):
        with patch.dict(os.environ, ENV, clear=False):
            return handler({"Records": list(records)}, None, offers_repo=overrides.get("offers", self.offers_repo),
                           products_repo=self.products_repo, pages_repo=self.pages, s3_client=self.s3,
                           cloudfront_client=self.cloudfront, tenant_profiles_repo=overrides.get("profiles"))

    def keys(self, bucket):
        return sorted(put["Key"] for put in self.s3.puts if put["Bucket"] == bucket)

    def published_written(self):
        return [key for key in self.keys("pages") if key.endswith("page_simple_coffee/index.html")]

    # -- nothing in the way -------------------------------------------------------------------------
    def test_an_unchanged_page_renders_as_before(self):
        self.assertEqual(self.run_stream(self.record(self.page)), {"batchItemFailures": []})
        self.assertTrue(self.published_written())
        self.assertTrue(self.keys("preview"))

    def test_a_renderer_that_adds_to_its_own_copy_of_the_page_is_not_mistaken_for_an_edit(self):
        """The render works on the page it was given and may add to it. The guard compares what the
        RECORD carried, or such a page's render is abandoned every time (found on DEV, 2026-12-16)."""
        import handlers.page_publish as module

        real = module.publish_page_document

        def touching(page, **kwargs):
            page["image_dims"] = {"hero": [1200, 630]}
            page.setdefault("sections", []).append({"id": "added-by-the-renderer", "type": "content_block"})
            return real(page, **kwargs)

        with patch.object(module, "publish_page_document", touching):
            self.assertEqual(self.run_stream(self.record(self.page)), {"batchItemFailures": []})
        self.assertTrue(self.published_written())

    def test_a_draft_still_gets_its_preview_and_nothing_public(self):
        draft = {**self.page, "status": "draft"}
        self.pages.put(draft)
        self.run_stream(self.record(draft))
        self.assertTrue(self.keys("preview"))
        self.assertEqual(self.keys("pages"), [])

    # -- before the render starts -------------------------------------------------------------------
    def test_a_record_older_than_the_stored_page_writes_nothing(self):
        self.pages.put({**self.page, "updated_at": 999, "title": "Edited since"})
        self.assertEqual(self.run_stream(self.record(self.page)), {"batchItemFailures": []})
        self.assertEqual(self.s3.puts, [])
        self.assertEqual(self.s3.deletes, [])

    def test_a_render_of_a_page_removed_since_writes_nothing_and_takes_its_artifacts_down(self):
        self.pages.remove(self.page)
        self.run_stream(self.record(self.page))
        self.assertEqual(self.s3.puts, [])
        self.assertTrue(any(d["Bucket"] == "pages" for d in self.s3.deletes))

    def test_a_render_of_a_page_archived_since_writes_nothing(self):
        self.pages.put({**self.page, "status": "archived"})
        self.run_stream(self.record(self.page))
        self.assertEqual(self.s3.puts, [])
        self.assertTrue(any(d["Bucket"] == "pages" for d in self.s3.deletes))

    # -- during the render --------------------------------------------------------------------------
    def during(self, change):
        """Apply `change` after the guard's first read, i.e. while the page is being rendered."""
        self.pages.on_read = lambda count: change() if count == 1 else None

    def test_an_edit_during_the_render_leaves_the_old_render_unwritten(self):
        self.during(lambda: self.pages.put({**self.page, "updated_at": 999, "title": "Edited during"}))
        self.assertEqual(self.run_stream(self.record(self.page)), {"batchItemFailures": []})
        self.assertEqual(self.s3.puts, [], "the edit has its own record, which renders the page it describes")

    def test_an_unpublish_during_the_render_stays_unpublished(self):
        draft = {**self.page, "status": "draft", "updated_at": 999}
        self.during(lambda: self.pages.put(draft))
        self.run_stream(self.record(self.page))
        self.assertEqual(self.s3.puts, [])
        # ...and the unpublish's own record then takes the public page down and writes only a preview.
        self.pages.on_read = None
        self.run_stream(self.record(draft, old=self.page, event_id="r2"))
        self.assertEqual(self.keys("pages"), [])
        self.assertTrue(any(d["Bucket"] == "pages" for d in self.s3.deletes))
        self.assertTrue(self.keys("preview"))

    def test_an_archive_during_the_render_leaves_nothing_written(self):
        self.during(lambda: self.pages.put({**self.page, "status": "archived"}))
        self.run_stream(self.record(self.page))
        self.assertEqual(self.s3.puts, [])

    def test_a_takedown_during_the_render_is_seen_though_the_page_did_not_change(self):
        class Profiles:
            calls = 0

            def get(self, tenant_id, _id):
                Profiles.calls += 1
                return {"platform_status": "suspended"} if Profiles.calls > 1 else {}

        from stripe_link.domain import platform_suspension
        with patch.object(platform_suspension, "is_suspended", lambda profile: bool((profile or {}).get("platform_status"))), \
                patch("handlers.page_publish.is_suspended", lambda profile: bool((profile or {}).get("platform_status"))):
            self.run_stream(self.record(self.page), profiles=Profiles())
        self.assertEqual(self.s3.puts, [])

    # -- removals and unpublishes always win, unless undone -----------------------------------------
    def test_a_removal_is_performed_when_the_page_is_gone(self):
        self.pages.remove(self.page)
        self.run_stream(self.record(old=self.page, name="REMOVE"))
        self.assertTrue(any(d["Bucket"] == "pages" for d in self.s3.deletes))

    def test_a_stale_unpublish_does_not_take_down_a_page_published_again(self):
        """Unpublished, then published again before the first record is handled: the page is public
        now, and the unpublish record must not delete what the later record is about to write."""
        draft = {**self.page, "status": "draft", "updated_at": 100}
        self.pages.put({**self.page, "updated_at": 200})
        self.run_stream(self.record(draft, old=self.page))
        self.assertEqual((self.s3.puts, self.s3.deletes), ([], []))

    def test_a_stale_unpublish_still_takes_the_page_down_while_it_is_still_a_draft(self):
        draft = {**self.page, "status": "draft", "updated_at": 100}
        self.pages.put({**draft, "updated_at": 200, "title": "Edited as a draft"})
        self.run_stream(self.record(draft, old=self.page))
        self.assertEqual(self.s3.puts, [])
        self.assertTrue(any(d["Bucket"] == "pages" for d in self.s3.deletes))

    # -- order under failure ------------------------------------------------------------------------
    def test_once_a_record_for_a_page_fails_every_later_one_for_it_in_the_batch_is_failed_too(self):
        class Throttled:
            calls = 0

            def get(self, tenant_id, offer_id):
                Throttled.calls += 1
                raise RuntimeError("ProvisionedThroughputExceededException")

        later = {**self.page, "updated_at": 999}
        with self.assertLogs("handlers.page_publish", level="ERROR"):
            result = self.run_stream(self.record(self.page, event_id="r1"), self.record(later, event_id="r2"),
                                     offers=Throttled())
        self.assertEqual(result, {"batchItemFailures": [{"itemIdentifier": "r1"}, {"itemIdentifier": "r2"}]})

    def test_a_record_dropped_for_good_is_counted_for_the_alarm(self):
        import io
        import json
        from contextlib import redirect_stdout

        out = io.StringIO()
        with redirect_stdout(out), self.assertLogs("handlers.page_publish", level="ERROR"):
            result = self.run_stream(self.record(self.page), offers=FakeRepository("offer_id", []))
        self.assertEqual(result, {"batchItemFailures": []})
        lines = [json.loads(line) for line in out.getvalue().splitlines() if line.startswith('{"_aws"')]
        self.assertEqual([(line["RenderDroppedPermanently"], line["_aws"]["CloudWatchMetrics"][0]["Namespace"])
                          for line in lines], [(1, "JuniorBay/Publishing")])


if __name__ == "__main__":
    unittest.main()
