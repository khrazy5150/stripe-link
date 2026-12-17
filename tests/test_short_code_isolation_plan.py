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



class TheMigrationPlan(unittest.TestCase):
    """`scripts/short_code_isolation.plan`: what --apply would change."""

    def setUp(self):
        import importlib.util
        from pathlib import Path

        spec = importlib.util.spec_from_file_location(
            "short_code_isolation", Path(__file__).resolve().parents[1] / "scripts" / "short_code_isolation.py")
        self.script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.script)
        copies = {"test": {"status": "published"}, "live": {"status": "published"}}
        self.report = {
            "collisions": [
                {"tenant_id": "t1", "short_code": "Cdecided", "page_id": "p1", "copies": copies, "decision": KEEP,
                 "keep": "test", "recode": ["live"], "reason": "r", "references": {}},
                {"tenant_id": "t1", "short_code": "Creview", "page_id": "p2", "copies": copies, "decision": REVIEW,
                 "reason": "r", "references": {}}],
            "codes_shared_by_pages_of_one_mode": [
                {"tenant_id": "t1", "mode": "test", "short_code": "Cshared", "page_ids": ["a", "b", "c"], "route_serves": "b"},
                {"tenant_id": "t1", "mode": "test", "short_code": "Corphan", "page_ids": ["a", "b"], "route_serves": "z"}]}

    def codes(self, **kwargs):
        return {e["old_code"]: (e["kept"], [(c["mode"], c["page_id"]) for c in e["recoded"]])
                for e in self.script.plan(self.report, kwargs.get("decided", {}), kwargs.get("shared", False))}

    def test_a_code_sent_to_review_is_left_alone_until_the_owner_rules(self):
        self.assertEqual(list(self.codes()), ["Cdecided"])
        self.assertEqual(self.codes(decided={"Creview": "live"})["Creview"],
                         ({"mode": "live", "page_id": "p2"}, [("test", "p2")]))

    def test_a_ruling_never_overrides_a_decision_and_must_name_a_copy(self):
        self.assertEqual(self.codes(decided={"Cdecided": "live"})["Cdecided"][0]["mode"], "test")
        self.assertNotIn("Creview", self.codes(decided={"Creview": "staging"}))

    def test_pages_of_one_mode_sharing_a_code_keep_it_for_the_page_the_route_serves(self):
        self.assertNotIn("Cshared", self.codes())
        got = self.codes(shared=True)
        self.assertEqual(got["Cshared"], ({"mode": "test", "page_id": "b"}, [("test", "a"), ("test", "c")]))
        self.assertNotIn("Corphan", got, "no page the route names holds it: not decided here")

    def test_production_is_refused_for_apply_and_rollback(self):
        import sys
        from unittest import mock

        for flags in (["--apply", "--out", "x.json"], ["--rollback", "x.json"]):
            with self.subTest(flags=flags), mock.patch.object(sys, "argv", ["x", "--env", "prod", *flags]), \
                    mock.patch.object(self.script, "Tables", side_effect=AssertionError("must not reach the tables")), \
                    mock.patch("sys.stderr"), self.assertRaises(SystemExit):
                self.script.main()


if __name__ == "__main__":
    unittest.main()
