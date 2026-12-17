"""Existing webinar registrations and session records, brought into agreement (plans/WEBINAR_SALES.md §5.2).

Registrations made before registration became one transaction have no marker, and their session has no
count of its own. This counts each session's registrations per Stripe mode (distinct people still holding
a seat), and writes the markers and the true count. The rules, and how a run that dies is finished by the
next, are `stripe_link.domain.registration_reconciliation`.

It reports, and never guesses:
  * every session per mode: registrations, people, the stored count, what it would do and why;
  * registrations it cannot place -- no recorded mode, an event that is gone, a session nothing describes.
    They are listed by id and left exactly as they are;
  * hand-added sessions whose count ON THE EVENT differs from the registrations (reported, never written);
  * any registration named with --flag, wherever it was placed.
No address, name or token is read into the report: registrations appear by id only.

Dry run by default. Production is READ-ONLY here; its run needs its own authorization (§5.2).
    python scripts/reconcile_webinar_registrations.py --env dev
    python scripts/reconcile_webinar_registrations.py --env dev --apply --out report.json
    python scripts/reconcile_webinar_registrations.py --env dev --flag lead_abc --flag lead_def
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from decimal import Decimal
from pathlib import Path

import boto3
from boto3.dynamodb.conditions import Attr, Key

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from stripe_link.domain import registration_reconciliation as rec  # noqa: E402
from stripe_link.repositories.sittings import DynamoSittingStore  # noqa: E402

REGION = "us-west-2"
_LEAD_KEYS = ("PK", "SK", "GSI1PK", "GSI1SK", "GSI2PK", "GSI2SK")


def _plain(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def _pages(call, **kwargs):
    items, extra = [], {}
    while True:
        page = call(**kwargs, **extra)
        items += page["Items"]
        if "LastEvaluatedKey" not in page:
            return [_plain(item) for item in items]
        extra = {"ExclusiveStartKey": page["LastEvaluatedKey"]}


class Stored:
    def __init__(self, env: str):
        db = boto3.resource("dynamodb", region_name=REGION)
        self.events = db.Table(f"jb-events-{env}")
        self.leads = db.Table(f"jb-lead-capture-{env}")
        self.store = DynamoSittingStore(events_table=self.events.name, leads_table=self.leads.name,
                                        client=boto3.client("dynamodb", region_name=REGION))

    def events_by_tenant(self, only: str = "") -> dict[str, list[dict]]:
        found: dict[str, list[dict]] = {}
        for item in _pages(self.events.scan, FilterExpression=Attr("SK").begins_with("EVENT#")):
            tenant = str(item.get("tenant_id") or "")
            if tenant and only in ("", tenant):
                found.setdefault(tenant, []).append({k: v for k, v in item.items() if k not in _LEAD_KEYS})
        return found

    def registrations(self, tenant_id: str) -> list[dict]:
        """The tenant's registrations as stored NOW (a consistent read: it is asked again after a write)."""
        items = _pages(self.leads.query, ConsistentRead=True,
                       KeyConditionExpression=Key("PK").eq(f"TENANT#{tenant_id}")
                       & Key("SK").begins_with("LEAD_SUBMISSION#"))
        return [{k: v for k, v in item.items() if k not in _LEAD_KEYS} for item in items if rec.is_registration(item)]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--env", choices=("dev", "prod"), required=True)
    parser.add_argument("--tenant", default="", help="one tenant only")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--out", type=Path, help="write the report here as JSON")
    parser.add_argument("--flag", action="append", default=[], metavar="LEAD_ID",
                        help="a registration (its id, or the start of it) to be reported on individually")
    args = parser.parse_args()
    if args.env == "prod" and args.apply:
        parser.error("production is read-only here: its reconciliation needs its own authorization.")

    stored = Stored(args.env)
    run = f"rec_{uuid.uuid4().hex[:12]}"
    report = {"environment": args.env, "run": run, "applied": bool(args.apply), "at": int(time.time()),
              "sessions": [], "unplaced": [], "event_counts": [], "flagged": [], "tenants": 0}
    for tenant_id, events in sorted(stored.events_by_tenant(args.tenant).items()):
        report["tenants"] += 1
        leads = stored.registrations(tenant_id)
        found = rec.survey(tenant_id, events, leads, stored.store)
        report["unplaced"] += [{"tenant_id": tenant_id, **row} for row in found["unplaced"]]
        report["event_counts"] += [{"tenant_id": tenant_id, **row} for row in found["event_counts"]]
        placed = {(s.mode, s.event_id, s.occurrence_id): s for s in found["sessions"]}
        unplaced = {row["lead_id"]: row["reason"] for row in found["unplaced"]}
        for lead in leads:
            if any(str(lead.get("lead_id") or "").startswith(wanted) for wanted in args.flag):
                slot = (str(lead.get("stripe_mode") or ""), str(lead["event_id"]), str(lead["occurrence_id"]))
                session = placed.get(slot)
                report["flagged"].append({
                    "tenant_id": tenant_id, "lead_id": lead["lead_id"], "recorded_mode": slot[0],
                    "event_id": slot[1], "occurrence_id": slot[2], "holds_a_seat": rec.holds_a_seat(lead),
                    "placed_in": session.key if session else "", "unplaced": unplaced.get(lead["lead_id"], ""),
                    "session_action": session.action if session else ""})
        for session in found["sessions"]:
            row = session.as_report()
            if args.apply and session.action == rec.SEED:
                def read(session=session, tenant_id=tenant_id):
                    return [lead for lead in stored.registrations(tenant_id)
                            if (str(lead.get("stripe_mode") or ""), str(lead.get("event_id")),
                                str(lead.get("occurrence_id"))) == (session.mode, session.event_id,
                                                                    session.occurrence_id)]
                row["result"] = rec.reconcile(stored.store, session, read, run=run, now=int(time.time()))
            report["sessions"].append(row)

    by_action: dict[str, int] = {}
    for row in report["sessions"]:
        by_action[row["action"]] = by_action.get(row["action"], 0) + 1
    report["summary"] = {"sessions": len(report["sessions"]), **by_action, "unplaced": len(report["unplaced"]),
                         "event_counts_differing": len(report["event_counts"])}
    if args.out:
        args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")

    print(f"{args.env}: {report['tenants']} tenant(s) with events; run {run}; "
          f"{'APPLIED' if args.apply else 'dry run, nothing written'}")
    for row in report["sessions"]:
        result = f" -> {row['result']['outcome']} seats={row['result']['seats']} " \
                 f"markers+{row['result']['markers_written']}" if "result" in row else ""
        print(f"  {row['action']:6} {row['mode']:4} {row['event_id']} {row['occurrence_id']}: "
              f"{row['registrations']} registrations, {row['people']} people, stored={row['stored_count']}, "
              f"markers missing={row['markers_missing']}{result}"
              + (f"  [{'; '.join(row['notes'])}]" if row["notes"] else ""))
    for row in report["unplaced"]:
        print(f"  UNPLACED {row['lead_id']} ({row['reason']}): event {row['event_id']} session "
              f"{row['occurrence_id']} recorded mode '{row['recorded_mode']}' holds a seat={row['holds_a_seat']}")
    for row in report["event_counts"]:
        print(f"  EVENT COUNT {row['event_id']} {row['occurrence_id']}: the event says {row['count_on_event']}; "
              f"registrations say test={row['test']} live={row['live']} no mode={row['no_recorded_mode']}")
    for row in report["flagged"]:
        print(f"  FLAGGED {row['lead_id']}: recorded mode '{row['recorded_mode']}', "
              f"{'placed in ' + row['placed_in'] if row['placed_in'] else 'UNPLACED (' + row['unplaced'] + ')'}")
    print("  " + json.dumps(report["summary"], sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
