"""Withhold automated reminders from the two historical live-recorded DEV registrations
(plans/WEBINAR_SALES.md §23.12).

Both were made on DEV when its page still served live. That page is a test-mode page now, so the link
a reminder would carry opens a page on which their live credential is, correctly, refused. They keep
their registration, their live classification and their token; they are simply not sent reminders.

What this writes, and all it writes: on the LIVE record of each one's session, the attribute
`reminders_withheld[<lead id>] = {reason, at}`. The sweep reads it (`handlers.event_reminders`) and
sets those registrations aside. No registration is touched, no reminder is marked sent.

This is not a feature. The two ids are written below, the environment is DEV, and there is no option
that changes either. Dry run by default; run it again any time, it changes nothing the second time.
    python scripts/withhold_reminders_dev_historical_live.py
    python scripts/withhold_reminders_dev_historical_live.py --apply
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import boto3

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from stripe_link.domain import webinar_sales as ws  # noqa: E402
from stripe_link.repositories.sittings import DynamoSittingStore  # noqa: E402

REGION = "us-west-2"
EVENTS_TABLE, LEADS_TABLE = "jb-events-dev", "jb-lead-capture-dev"
LEADS = ("lead_57f9c9cf3def78f1063364ae", "lead_7edaca07e28aa7c3fff086c4")
REASON = ("Registered on DEV while its page served live. The page is test-mode now: the reminder's link "
          "would open a page that refuses this live registration. Withheld by decision of 2026-12-16.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--tenant", required=True, help="the DEV tenant both registrations belong to")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    leads = boto3.resource("dynamodb", region_name=REGION).Table(LEADS_TABLE)
    store = DynamoSittingStore(events_table=EVENTS_TABLE, leads_table=LEADS_TABLE)
    now, report = int(time.time()), []
    for lead_id in LEADS:
        lead = leads.get_item(Key={"PK": f"TENANT#{args.tenant}", "SK": f"LEAD_SUBMISSION#{lead_id}"}).get("Item")
        row = {"lead_id": lead_id}
        report.append(row)
        if not lead:
            row["result"] = "registration not found: nothing written"
            continue
        mode, event_id, occurrence_id = (str(lead.get(k) or "") for k in ("stripe_mode", "event_id", "occurrence_id"))
        row.update(recorded_mode=mode, event_id=event_id, occurrence_id=occurrence_id)
        if mode != "live":
            row["result"] = "not recorded live: nothing written"      # the decision names live ones only
            continue
        key = ws.sitting_key(mode, event_id, occurrence_id)
        record = store.get(args.tenant, key)
        if not record:
            row["result"] = "its session has no live record: nothing written"
            continue
        held = ws.reminders_withheld(record)
        row["reminders"] = ws.reminder_summary(record)
        if lead_id in held:
            row["result"] = f"already withheld since {held[lead_id].get('at')}"
            continue
        if not args.apply:
            row["result"] = "would withhold (dry run)"
            continue
        # The whole map is set, guarded on it being as it was read: two runs cannot lose an entry.
        guard = {"expect_equal": {ws.WITHHELD: record[ws.WITHHELD]}} if ws.WITHHELD in record \
            else {"expect_absent": (ws.WITHHELD,)}
        store.transact([ws.Write(ws.SITTINGS, args.tenant, key,
                                 set={ws.WITHHELD: {**held, lead_id: {"reason": REASON, "at": now}}},
                                 expect_exists=True, **guard)])
        row["result"] = "withheld"
    print(json.dumps(report, indent=2, default=int))
    return 0


if __name__ == "__main__":
    sys.exit(main())
