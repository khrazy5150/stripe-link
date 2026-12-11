#!/usr/bin/env python3
"""Manual reconciliation of a label purchase whose outcome could not be established.

plans/SHIPPING_MANAGEMENT.md §9.14. A label purchase the carrier never confirmed stays `purchasing`. The
application asks the carrier again on every later attempt and adopts the label if it appears, and it
releases the claim only when the carrier has the attempt on record as FAILED. When the carrier simply lists
nothing, the application does not decide: an empty listing is not proof that nothing was bought, and being
wrong is a second label. A person decides, here.

  --list                       every held purchase for the tenant (READ-ONLY, the default)
  --release <shipment_id>      mark ONE held purchase as not bought, so rates can be requested again

Before releasing, look in the tenant's carrier account for a label for that order (the row's
`provider.rate_id`, and our shipment id in the transaction's metadata). Release only when there is none.
If there IS one, do not release: the next purchase attempt adopts it once the carrier lists it.

The release is a conditional write: it applies only while the row is still `purchasing`, and it records who
released it and why. It buys nothing, emails nobody and touches no other row.

Usage:
  scripts/reconcile_label_purchase.py --env dev --tenant <tenant_id> --mode test
  scripts/reconcile_label_purchase.py --env dev --tenant <tenant_id> --mode test \\
      --release shp_order_..._outbound_1 --by <name> --confirmed-no-label "checked Shippo 2026-12-11, none"
"""
from __future__ import annotations

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))


def held(rows):
    return [row for row in rows if str(row.get("status") or "") == "purchasing"]


def released(row, *, by, note, now):
    """The row as it is written when a person releases it. Pure, so it can be tested without a table."""
    out = {key: value for key, value in row.items() if key != "reconciliation"}
    out.update(status="failed", updated_at=int(now),
               error="Released by an operator: no label was found at the carrier.",
               reconciliation_resolved={"by": by, "note": note[:400], "at": int(now), "outcome": "not_bought",
                                        "was": row.get("reconciliation") or {}})
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--env", required=True, choices=("dev", "prod"))
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--mode", required=True, choices=("test", "live"))
    parser.add_argument("--release", metavar="SHIPMENT_ID")
    parser.add_argument("--by")
    parser.add_argument("--confirmed-no-label", metavar="NOTE")
    args = parser.parse_args(argv)

    os.environ["SHIPMENTS_TABLE"] = f"jb-shipments-{args.env}"
    os.environ.setdefault("AWS_DEFAULT_REGION", os.environ.get("AWS_REGION", "us-west-2"))
    from stripe_link.repositories.documents import shipments_repository

    repo = shipments_repository(mode=args.mode)
    rows = held(repo.list_for_tenant(args.tenant) or [])
    if not args.release:
        print(f"{len(rows)} held label purchase(s) for {args.tenant} ({args.env}, {args.mode})")
        for row in rows:
            state = row.get("reconciliation") or {}
            print(f"  {row.get('shipment_id')}  order={row.get('order_id')}  claimed_at={row.get('claimed_at')}"
                  f"  rate={(row.get('provider') or {}).get('rate_id')}  state={state.get('state') or 'in flight'}"
                  f"  checks={state.get('checks') or 0}  reason={state.get('reason') or ''}")
        return 0

    if not args.by or not args.confirmed_no_label:
        print("--release needs --by <name> and --confirmed-no-label \"what you checked\".", file=sys.stderr)
        return 2
    row = next((r for r in rows if str(r.get("shipment_id")) == args.release), None)
    if not row:
        print(f"{args.release} is not a held purchase for this tenant and mode. Nothing written.", file=sys.stderr)
        return 1
    if repo.put_if_status(released(row, by=args.by, note=args.confirmed_no_label, now=time.time()),
                          allowed=("purchasing",)):
        print(f"Released {args.release}. The merchant can request rates again.")
        return 0
    print("The row changed while this ran (it is no longer `purchasing`). Nothing written.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
