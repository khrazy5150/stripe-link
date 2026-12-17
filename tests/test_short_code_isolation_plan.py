"""Which copy of a page keeps a short code two copies share (plans/WEBINAR_SALES.md §22.4)."""
import unittest

from stripe_link.domain.short_links import KEEP, REVIEW, collisions, decide, shared_within_a_mode


def _page(mode, status="published", code="C1", page_id="page_1"):
    return {"tenant_id": "t1", "page_id": page_id, "stripe_mode": mode, "short_code": code, "status": status}


def _route(mode, page_id="page_1"):
    return {"tenant_id": "t1", "short_code": "C1", "target_page_id": page_id, **({"stripe_mode": mode} if mode else {})}


class Collisions(unittest.TestCase):
    def test_a_code_held_by_several_pages_of_one_mode_is_reported_apart(self):
        """Not two copies of one page: nothing here may decide it."""
        pages = [_page("test", page_id="a"), _page("test", page_id="b"), _page("test", page_id="c", status="archived"),
                 _page("live", code="C2", page_id="a")]
        self.assertEqual(shared_within_a_mode(pages), {("t1", "test", "C1"): ["a", "b"]})

    def test_only_codes_held_by_two_live_copies_collide(self):
        pages = [_page("test"), _page("live"), _page("test", code="C2"), _page("test", code="C3"),
                 _page("live", code="C3", status="archived"), {"tenant_id": "t1", "page_id": "p", "stripe_mode": "test"}]
        self.assertEqual(list(collisions(pages)), [("t1", "C1")])

    def test_the_same_code_under_two_tenants_is_not_one_collision(self):
        other = {**_page("live"), "tenant_id": "t2"}
        self.assertEqual(collisions([_page("test"), other]), {})


class Decisions(unittest.TestCase):
    def test_the_only_published_copy_keeps_its_code_whatever_the_route_says(self):
        copies = {"test": _page("test"), "live": _page("live", "draft")}
        for serving in ("live", "test", ""):
            with self.subTest(serving=serving):
                got = decide(copies, _route(serving), {"test": 0, "live": 3})
                self.assertEqual((got["decision"], got["keep"], got["recode"]), (KEEP, "test", ["live"]))

    def test_both_published_keeps_the_mode_the_link_serves_when_usage_agrees(self):
        copies = {"test": _page("test"), "live": _page("live")}
        got = decide(copies, _route("test"), {"test": 12, "live": 0})
        self.assertEqual((got["decision"], got["keep"], got["recode"]), (KEEP, "test", ["live"]))

    def test_both_published_with_usage_in_the_other_mode_goes_back_for_review(self):
        copies = {"test": _page("test"), "live": _page("live")}
        got = decide(copies, _route("test"), {"test": 11, "live": 2})
        self.assertEqual(got["decision"], REVIEW)
        self.assertIn("2 stored reference(s) were made in live mode", got["reason"])

    def test_both_published_and_a_link_that_serves_live_goes_back_for_review(self):
        """The link lives on the test host and is handed out in test mode; serving live is the defect."""
        copies = {"test": _page("test"), "live": _page("live")}
        got = decide(copies, _route("live"), {"test": 0, "live": 0})
        self.assertEqual(got["decision"], REVIEW)

    def test_both_published_and_a_route_with_no_mode_goes_back_for_review(self):
        copies = {"test": _page("test"), "live": _page("live")}
        self.assertEqual(decide(copies, _route(""), {})["decision"], REVIEW)

    def test_a_route_that_names_another_page_is_never_decided(self):
        copies = {"test": _page("test"), "live": _page("live", "draft")}
        self.assertEqual(decide(copies, _route("test", page_id="page_other"), {})["decision"], REVIEW)

    def test_two_drafts_keep_the_preview_link_where_it_points(self):
        copies = {"test": _page("test", "draft"), "live": _page("live", "draft")}
        self.assertEqual(decide(copies, _route("live"), {})["keep"], "live")


if __name__ == "__main__":
    unittest.main()
