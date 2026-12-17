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
    python scripts/short_code_isolation.py --env dev --decide CODE=live --recode-shared      # the owner's rulings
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
                 "route_serves": (by_code.get(code) or {}).get("target_page_id"),
                 "references": {"registrations_by_recorded_mode": tables.usage(tenant, code)}}
                for (tenant, mode, code), ids in sorted(shared_within_a_mode(pages).items())]}


def plan(report: dict, decided: dict[str, str], recode_shared: bool) -> list[dict]:
    """What --apply will change: one entry per short code. `decided` is the owner's ruling for a code that
    `decide` sent to review (`CODE=mode`: the copy in that mode keeps it); it never overrides a decision."""
    entries = []
    for item in report["collisions"]:
        code = item["short_code"]
        keep = item["keep"] if item["decision"] == KEEP else decided.get(code)
        if keep not in item["copies"]:
            continue
        entries.append({"tenant_id": item["tenant_id"], "old_code": code,
                        "why": item["reason"] if item["decision"] == KEEP else f"the owner's decision: the {keep} copy keeps it",
                        "kept": {"mode": keep, "page_id": item["page_id"]},
                        "recoded": [{"mode": mode, "page_id": item["page_id"]} for mode in item["copies"] if mode != keep],
                        "references": item["references"]})
    for item in report["codes_shared_by_pages_of_one_mode"] if recode_shared else []:
        owner = item["route_serves"]
        if owner not in item["page_ids"]:
            continue      # nobody the route names holds the code: not decided here
        entries.append({"tenant_id": item["tenant_id"], "old_code": item["short_code"],
                        "why": "the page the route serves today keeps it; the other pages of that mode get their own",
                        "kept": {"mode": item["mode"], "page_id": owner},
                        "recoded": [{"mode": item["mode"], "page_id": page_id} for page_id in item["page_ids"] if page_id != owner],
                        "references": item.get("references")})
    return entries


def apply(tables: Tables, entries: list[dict], out: Path) -> list[dict]:
    for entry in entries:
        entry["route_before"] = _plain(tables.routes.get_item(
            Key={"PK": f"TENANT#{entry['tenant_id']}", "SK": f"ROUTE#{entry['old_code']}"}).get("Item"))
        for change in entry["recoded"]:
            change["new_code"] = generate_short_url_code()
    out.write_text(json.dumps({"written_at": int(time.time()), "entries": entries}, indent=1))
    changes = []
    for entry in entries:
        pk = f"TENANT#{entry['tenant_id']}"
        for change in entry["recoded"]:
            # The page keeps everything but its code. The stream re-renders it and registers the new route.
            tables.pages.update_item(
                Key={"PK": pk, "SK": f"PAGE#{change['mode']}#{change['page_id']}"},
                UpdateExpression="SET short_code = :new, updated_at = :now", ConditionExpression="short_code = :old",
                ExpressionAttributeValues={":new": change["new_code"], ":old": entry["old_code"], ":now": int(time.time())})
            changes.append({**change, "from": entry["old_code"]})
        # Touch the page that keeps the code AFTER the others no longer hold it: its publish is what
        # corrects a route that still names another mode (register_page_route verifies first).
        time.sleep(3)
        tables.pages.update_item(
            Key={"PK": pk, "SK": f"PAGE#{entry['kept']['mode']}#{entry['kept']['page_id']}"},
            UpdateExpression="SET updated_at = :now", ConditionExpression="short_code = :old",
            ExpressionAttributeValues={":old": entry["old_code"], ":now": int(time.time())})
    return changes


def _saved(entry: dict) -> list[dict]:
    """Both before-state shapes: this one, and the first migration's (`recoded` as `{mode: new_code}`)."""
    if isinstance(entry["recoded"], dict):
        return [{"mode": mode, "page_id": entry["page_id"], "new_code": code} for mode, code in entry["recoded"].items()]
    return entry["recoded"]


def rollback(tables: Tables, saved: Path) -> list[dict]:
    undone = []
    for entry in json.loads(saved.read_text())["entries"]:
        pk = f"TENANT#{entry['tenant_id']}"
        for change in _saved(entry):
            tables.pages.update_item(
                Key={"PK": pk, "SK": f"PAGE#{change['mode']}#{change['page_id']}"},
                UpdateExpression="SET short_code = :old, updated_at = :now", ConditionExpression="short_code = :new",
                ExpressionAttributeValues={":new": change["new_code"], ":old": entry["old_code"], ":now": int(time.time())})
            tables.routes.delete_item(Key={"PK": pk, "SK": f"ROUTE#{change['new_code']}"})
            undone.append({"page_id": change["page_id"], "mode": change["mode"], "restored": entry["old_code"],
                           "removed_route": change["new_code"]})
        if entry.get("route_before"):
            tables.routes.put_item(Item=entry["route_before"])
    return undone


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--env", choices=("dev", "prod"), required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--out", type=Path, help="where --apply keeps the before-state (required with --apply)")
    parser.add_argument("--rollback", type=Path, help="a before-state file written by --apply")
    parser.add_argument("--decide", action="append", default=[], metavar="CODE=MODE",
                        help="the owner's ruling for a code sent to review: the copy in MODE keeps it")
    parser.add_argument("--recode-shared", action="store_true",
                        help="also give their own codes to pages of one mode that share one (the route's page keeps it)")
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
    decided = dict(pair.split("=", 1) for pair in args.decide)
    report["plan"] = plan(report, decided, args.recode_shared)
    if args.apply:
        report["changes"] = apply(tables, report["plan"], args.out)
    print(json.dumps(_plain(report), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
