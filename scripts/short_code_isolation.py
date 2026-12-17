"""One short code, one page, one mode: audit stored routes and pages, and re-code a shared code.

Before P3A (plans/WEBINAR_SALES.md §21, §22) a page copied to the other mode kept its source's short code,
so one link named two pages. The code no longer lets that happen; this finds what is already stored.

It reports, per environment:
  * routes that name no mode (the viewer no longer serves them);
  * short codes held by both the test and the live copy of a page, with each copy's status, who the route
    serves today, the stored registrations whose link carries the code (by the mode they recorded), and
    the decision (`stripe_link.domain.short_links.decide`).

Dry run by default, and READ-ONLY on production always:
    python scripts/short_code_isolation.py --env dev
    python scripts/short_code_isolation.py --env prod                     # a proposal, never a change
    python scripts/short_code_isolation.py --env dev --apply --out before.json
    python scripts/short_code_isolation.py --env dev --rollback before.json

`--apply` needs P3A deployed first: it changes the page's `short_code`, and it is the publish stream that
re-renders the page and registers the new route. Only decided collisions are changed; one that needs
review is reported and left alone.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from decimal import Decimal
from pathlib import Path

import boto3

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from stripe_link.domain.short_links import KEEP, collisions, decide, shared_within_a_mode  # noqa: E402
from stripe_link.ids import generate_short_url_code  # noqa: E402

REGION = "us-west-2"


def _scan(table, **kwargs):
    items, extra = [], {}
    while True:
        page = table.scan(**kwargs, **extra)
        items += page["Items"]
        if "LastEvaluatedKey" not in page:
            return items
        extra = {"ExclusiveStartKey": page["LastEvaluatedKey"]}


def _plain(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


class Tables:
    def __init__(self, env: str):
        db = boto3.resource("dynamodb", region_name=REGION)
        self.pages = db.Table(f"jb-pages-{env}")
        self.routes = db.Table(f"jb-routes-{env}")
        self.leads = db.Table(f"jb-lead-capture-{env}")
        self.sites = db.Table(f"jb-sites-{env}")

    def page_rows(self):
        return [row for row in _scan(self.pages) if str(row.get("SK", "")).startswith("PAGE#")]

    def route_rows(self):
        return [row for row in _scan(self.routes) if str(row.get("SK", "")).startswith("ROUTE#")]

    def usage(self, tenant_id: str, code: str) -> dict[str, int]:
        """Stored registrations whose link carries the code, by the mode each RECORDED (never guessed)."""
        from boto3.dynamodb.conditions import Attr, Key
        counts = {"test": 0, "live": 0, "unrecorded": 0}
        extra = {}
        while True:
            page = self.leads.query(KeyConditionExpression=Key("PK").eq(f"TENANT#{tenant_id}"),
                                    FilterExpression=Attr("page_url").contains(f"/{code}"),
                                    ProjectionExpression="stripe_mode", **extra)
            for row in page["Items"]:
                mode = str(row.get("stripe_mode") or "").lower()
                counts[mode if mode in ("test", "live") else "unrecorded"] += 1
            if "LastEvaluatedKey" not in page:
                return counts
            extra = {"ExclusiveStartKey": page["LastEvaluatedKey"]}

    def sites_showing(self, tenant_id: str, page_id: str) -> dict[str, int]:
        """Sites reference pages by PAGE ID, never by short code, so none of this changes for them. Counted
        so the report can say so from the data."""
        from boto3.dynamodb.conditions import Key
        counts = {"test": 0, "live": 0}
        try:
            rows = self.sites.query(KeyConditionExpression=Key("PK").eq(f"TENANT#{tenant_id}"))["Items"]
        except Exception:  # noqa: BLE001
            return counts
        for row in rows:
            mode = str(row.get("stripe_mode") or "").lower()
            if mode in counts and page_id in json.dumps(_plain(row)):
                counts[mode] += 1
        return counts


def audit(tables: Tables) -> dict:
    pages, routes = tables.page_rows(), tables.route_rows()
    by_code = {str(r.get("short_code")): r for r in routes}
    modeless = [{"short_code": r.get("short_code"), "target_type": r.get("target_type"),
                 "target_page_id": r.get("target_page_id")}
                for r in routes if r.get("target_type") == "page"
                and str(r.get("stripe_mode") or "").lower() not in ("test", "live")]
    found = []
    for (tenant_id, code), copies in sorted(collisions(pages).items()):
        route = by_code.get(code)
        usage = tables.usage(tenant_id, code)
        page_id = str(next(iter(copies.values())).get("page_id") or "")
        found.append({
            "tenant_id": tenant_id, "short_code": code, "page_id": page_id,
            "copies": {mode: {"status": page.get("status"), "name": page.get("name") or page.get("title") or "",
                              "updated_at": _plain(page.get("updated_at")), "page_type": page.get("page_type")}
                       for mode, page in copies.items()},
            "route": {"serves": (route or {}).get("stripe_mode"), "target_page_id": (route or {}).get("target_page_id"),
                      "tenant_id": (route or {}).get("tenant_id")} if route else None,
            "references": {"registrations_by_recorded_mode": usage,
                           "sites_showing_the_page": tables.sites_showing(tenant_id, page_id)},
            **decide(copies, route, usage),
        })
    return {"pages": len(pages), "routes": len(routes),
            "routes_by_mode": {mode: sum(1 for r in routes if str(r.get("stripe_mode") or "") == mode)
                               for mode in ("test", "live")},
            "routes_without_a_mode": modeless, "collisions": found,
            # Report only. Never changed by --apply: these are not copies of one page.
            "codes_shared_by_pages_of_one_mode": [
                {"tenant_id": tenant, "mode": mode, "short_code": code, "page_ids": ids,
                 "route_serves": (by_code.get(code) or {}).get("target_page_id")}
                for (tenant, mode, code), ids in sorted(shared_within_a_mode(pages).items())]}


def apply(tables: Tables, report: dict, out: Path) -> list[dict]:
    before, changes = [], []
    for item in report["collisions"]:
        if item["decision"] != KEEP:
            continue
        tenant_id, code, page_id = item["tenant_id"], item["short_code"], item["page_id"]
        route = tables.routes.get_item(Key={"PK": f"TENANT#{tenant_id}", "SK": f"ROUTE#{code}"}).get("Item")
        entry = {"tenant_id": tenant_id, "page_id": page_id, "old_code": code, "route_before": _plain(route),
                 "recoded": {}, "kept": item["keep"]}
        for mode in item["recode"]:
            entry["recoded"][mode] = generate_short_url_code()
        before.append(entry)
    out.write_text(json.dumps({"written_at": int(time.time()), "entries": before}, indent=1))
    for entry in before:
        now = int(time.time())
        for mode, new_code in entry["recoded"].items():
            # The page keeps everything but its code. The stream re-renders it and registers the new route.
            tables.pages.update_item(
                Key={"PK": f"TENANT#{entry['tenant_id']}", "SK": f"PAGE#{mode}#{entry['page_id']}"},
                UpdateExpression="SET short_code = :new, updated_at = :now",
                ConditionExpression="short_code = :old",
                ExpressionAttributeValues={":new": new_code, ":old": entry["old_code"], ":now": now})
            changes.append({"page_id": entry["page_id"], "mode": mode, "from": entry["old_code"], "to": new_code})
        # Touch the copy that keeps the code AFTER the other no longer holds it: its publish is what
        # corrects a route that still names the other mode (register_page_route verifies first).
        time.sleep(3)
        tables.pages.update_item(
            Key={"PK": f"TENANT#{entry['tenant_id']}", "SK": f"PAGE#{entry['kept']}#{entry['page_id']}"},
            UpdateExpression="SET updated_at = :now", ConditionExpression="short_code = :old",
            ExpressionAttributeValues={":old": entry["old_code"], ":now": int(time.time())})
    return changes


def rollback(tables: Tables, saved: Path) -> list[dict]:
    undone = []
    for entry in json.loads(saved.read_text())["entries"]:
        for mode, new_code in entry["recoded"].items():
            tables.pages.update_item(
                Key={"PK": f"TENANT#{entry['tenant_id']}", "SK": f"PAGE#{mode}#{entry['page_id']}"},
                UpdateExpression="SET short_code = :old, updated_at = :now", ConditionExpression="short_code = :new",
                ExpressionAttributeValues={":new": new_code, ":old": entry["old_code"], ":now": int(time.time())})
            tables.routes.delete_item(Key={"PK": f"TENANT#{entry['tenant_id']}", "SK": f"ROUTE#{new_code}"})
            undone.append({"page_id": entry["page_id"], "mode": mode, "restored": entry["old_code"], "removed_route": new_code})
        if entry.get("route_before"):
            tables.routes.put_item(Item=entry["route_before"])
    return undone


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--env", choices=("dev", "prod"), required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--out", type=Path, help="where --apply keeps the before-state (required with --apply)")
    parser.add_argument("--rollback", type=Path, help="a before-state file written by --apply")
    args = parser.parse_args()
    if (args.apply or args.rollback) and args.env != "dev":
        parser.error("production is read-only here: no --apply and no --rollback.")
    if args.apply and not args.out:
        parser.error("--apply needs --out, so there is a before-state to roll back to.")
    tables = Tables(args.env)
    if args.rollback:
        print(json.dumps({"rolled_back": rollback(tables, args.rollback)}, indent=1))
        return 0
    report = audit(tables)
    report["env"] = args.env
    if args.apply:
        report["changes"] = apply(tables, report, args.out)
    print(json.dumps(_plain(report), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
