#!/usr/bin/env python3
"""Runbook step 1 for an order the payment-confirmation gate recorded unconfirmed. READ-ONLY.

plans/PAYMENT_METHOD_SETTINGS.md §8c. A checkout that completed `unpaid` keeps its order (status `unpaid`) and
nothing paid-only happens. If Stripe later says the money arrived -- or that it never will -- an operator
reconciles it by hand. This script does the identity checks, so nobody has to put the platform key in a shell:

  Tenant    the tenant's stripe_keys document names the connected account the session is on
  Account   the session and its PaymentIntent are on that account, in that mode
  Order     order_id == "order_" + session id; the order is still `unpaid`; same PaymentIntent
  Payment   the PaymentIntent succeeded, its charge has a balance transaction, the application fee was collected
  Currency  PaymentIntent currency == order currency
  Amount    amount_received == order amount_total

It writes NOTHING. When every check passes it prints, IN ORDER, the effects the operator must account for
(step 2) and then the conditional `update-item` that releases the order (step 3). The release comes last
because downloads and label purchase follow it the moment it lands. A status update is not reconciliation.
An order with an effect that must be escalated (a service purchase, an appointment) gets no release command
until the operator says the escalation is resolved (`--escalations-resolved`).

Usage:
  scripts/check_unconfirmed_order.py --env dev --tenant <tenant_id> --mode test --order order_cs_test_... --by <name>
      [--escalations-resolved]
Exit status: 0 all checks pass, 1 a mismatch (stop: escalate or arrange a verified refund), 2 still processing.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import urllib.parse
import urllib.request

import boto3

REGION = os.environ.get("AWS_REGION", "us-west-2")
STRIPE_VERSION = "2024-06-20"  # the platform's pinned version; never change it here
FAILED_PI_STATUSES = {"canceled", "requires_payment_method"}


def _stripe(path: str, *, api_key: str, account: str, params: dict | None = None) -> dict:
    url = f"https://api.stripe.com/v1{path}" + (f"?{urllib.parse.urlencode(params, doseq=True)}" if params else "")
    req = urllib.request.Request(url, headers={
        "Authorization": "Basic " + base64.b64encode(f"{api_key}:".encode()).decode(),
        "Stripe-Account": account, "Stripe-Version": STRIPE_VERSION})
    try:
        return json.load(urllib.request.urlopen(req, timeout=20))
    except urllib.error.HTTPError as exc:  # code and request id only: never the body, never the key
        return {"_error": f"HTTP {exc.code} {exc.headers.get('Request-Id', '')}".strip()}


def _unmarshal(item: dict) -> dict:
    from boto3.dynamodb.types import TypeDeserializer

    d = TypeDeserializer()
    return {k: d.deserialize(v) for k, v in (item or {}).items()}


def checks(order: dict, keys: dict, session: dict, pi: dict, *, mode: str, order_id: str) -> list[tuple[str, bool, str]]:
    """Pure: (name, passed, detail) per row of the identity table."""
    charge = pi.get("latest_charge") if isinstance(pi.get("latest_charge"), dict) else {}
    account = str(keys.get("connect_account_id") or "")
    session_id = str(session.get("id") or "")
    fee_due = int(pi.get("application_fee_amount") or 0)
    return [
        ("Tenant", bool(account) and bool(order), f"stripe_keys account={account or 'MISSING'}"),
        ("Account", bool(session_id) and "_error" not in session and "_error" not in pi
         and bool(session.get("livemode")) == (mode == "live") and bool(pi.get("livemode")) == (mode == "live"),
         f"session={session_id or session.get('_error', '?')} pi={pi.get('id') or pi.get('_error', '?')} mode={mode}"),
        ("Order", order_id == f"order_{session_id}" and str(order.get("status")) == "unpaid"
         and str(order.get("session_id")) == session_id
         # Non-empty: two missing PaymentIntents are not the same payment.
         and bool(pi.get("id"))
         and str(session.get("payment_intent") or "") == str(order.get("payment_intent_id") or "") == str(pi.get("id")),
         f"status={order.get('status')} order_pi={order.get('payment_intent_id')} session_pi={session.get('payment_intent')}"),
        ("Payment", pi.get("status") == "succeeded" and bool(charge.get("balance_transaction"))
         and (fee_due == 0 or bool(charge.get("application_fee"))),
         f"pi_status={pi.get('status')} balance_txn={'yes' if charge.get('balance_transaction') else 'no'} "
         f"application_fee={'collected' if charge.get('application_fee') else ('none due' if not fee_due else 'MISSING')}"),
        ("Currency", str(pi.get("currency") or "") == str(order.get("currency") or ""),
         f"pi={pi.get('currency')} order={order.get('currency')}"),
        ("Amount", int(pi.get("amount_received") or 0) == int(order.get("amount_total") or 0),
         f"received={pi.get('amount_received')} order={order.get('amount_total')}"),
    ]


def effects(order: dict) -> list[str]:
    """Which withheld effects this order needs accounted for (§8c step 2), before step 3 releases it."""
    meta = order.get("metadata") or {}
    rows = ["Buyer receipt: NO tool issues a first receipt. Tenant confirms to the buyer, or Stripe's email covers it.",
            "Sale ledger entry: NO operator entry point. Record the balance-transaction figures printed above on the order "
            "notes and flag them to the tenant.",
            "Customer totals (orders, lifetime value): NOT counted by the gate, NO operator entry point. Record on the "
            "order notes and flag to the tenant."]
    if (order.get("product") or {}).get("product_id"):
        rows.append("Review invite: not re-created; record as skipped (harmless).")
    if any(str(i.get("product_type") or "") == "digital" for i in order.get("line_items") or []) \
            or str(meta.get("product_type") or "") == "digital":
        rows.append("Download access: released by the step 3 update; verify the buyer's link in step 4.")
    if order.get("shipping_address"):
        rows.append("Shipping: released by the step 3 update, if the order also passes the fulfilment gate; verify in step 4.")
    if meta.get("service_id"):
        rows.append("ESCALATE: pay-then-book service purchase (appointments / booking credits). Do not create by hand.")
    if meta.get("appointment_id"):
        rows.append("ESCALATE: appointment checkout (appointment not marked paid). Do not edit by hand.")
    return rows


def update_command(*, env: str, pk: str, order_id: str, session_id: str, pi_id: str, amount: int, by: str,
                   verdict: str, now: int) -> str:
    paid = verdict == "paid"
    values = {
        ":unpaid": {"S": "unpaid"}, ":cs": {"S": session_id}, ":pi": {"S": pi_id},
        ":v": {"S": verdict}, ":now": {"N": str(now)},
        ":mc": {"M": {"by": {"S": by}, "at": {"N": str(now)}, "payment_intent_id": {"S": pi_id},
                      "reason": {"S": "delayed payment " + ("succeeded" if paid else "failed") + " after checkout; "
                                      "plans/PAYMENT_METHOD_SETTINGS.md 8c"}}},
    }
    sets = "#s = :v, payment_status = :v, manual_confirmation = :mc, updated_at = :now"
    if paid:
        values[":amt"] = {"N": str(amount)}
        sets += ", amount_paid = :amt, refundable_amount = :amt"
    return (
        f"aws dynamodb update-item --table-name jb-orders-{env} \\\n"
        f"  --key '{json.dumps({'PK': {'S': pk}, 'SK': {'S': order_id}})}' \\\n"
        f"  --condition-expression '#s = :unpaid AND session_id = :cs AND payment_intent_id = :pi' \\\n"
        f"  --update-expression 'SET {sets}' \\\n"
        f"  --expression-attribute-names '{json.dumps({'#s': 'status'})}' \\\n"
        f"  --expression-attribute-values '{json.dumps(values)}'"
    )


def main(argv: list[str] | None = None) -> int:
    import time

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--env", required=True, choices=("dev", "prod"))
    ap.add_argument("--tenant", required=True)
    ap.add_argument("--mode", required=True, choices=("test", "live"))
    ap.add_argument("--order", required=True)
    ap.add_argument("--by", required=True, help="who is doing this, recorded on the order")
    ap.add_argument("--escalations-resolved", action="store_true",
                    help="the escalated effects for this order have been resolved by the author")
    args = ap.parse_args(argv)

    ddb = boto3.client("dynamodb", region_name=REGION)
    pk = f"TENANT#{args.tenant}#{args.mode}"
    order = _unmarshal(ddb.get_item(TableName=f"jb-orders-{args.env}",
                                    Key={"PK": {"S": pk}, "SK": {"S": args.order}}).get("Item"))
    keys = _unmarshal(ddb.get_item(TableName=f"jb-stripe-keys-v2-{args.env}",
                                   Key={"tenant_id": {"S": args.tenant}, "mode": {"S": args.mode}}).get("Item"))
    platform = json.loads(boto3.client("ssm", region_name=REGION).get_parameter(
        Name=f"/jb/platform-stripe/{args.env}", WithDecryption=True)["Parameter"]["Value"])
    api_key = platform[f"sk_{args.mode}"]
    account = str(keys.get("connect_account_id") or "")
    session_id = str(order.get("session_id") or "")
    session = _stripe(f"/checkout/sessions/{session_id}", api_key=api_key, account=account) \
        if account and session_id else {"_error": "no account or session"}
    pi_id = str(session.get("payment_intent") or "")
    pi = _stripe(f"/payment_intents/{pi_id}", api_key=api_key, account=account,
                 params={"expand[]": ["latest_charge.balance_transaction", "latest_charge.application_fee"]}) \
        if pi_id else {"_error": "session has no payment_intent"}
    del api_key, platform

    rows = checks(order, keys, session, pi, mode=args.mode, order_id=args.order)
    print(f"Order {args.order}  tenant={args.tenant}  mode={args.mode}  env={args.env}")
    for name, ok, detail in rows:
        print(f"  {'PASS' if ok else 'FAIL'}  {name:<8} {detail}")
    identity = [r for r in rows if r[0] != "Payment"]
    if not all(ok for _, ok, _ in identity):
        print("\nSTOP: identity mismatch. Escalate, or arrange a verified refund (§8c step 5). Nothing was written.")
        return 1
    status = str(pi.get("status") or "")
    if status in FAILED_PI_STATUSES:
        print("\nThe payment FAILED. Mark the order payment_failed (§8c step 6) and tell the tenant not to ship:\n")
        print(update_command(env=args.env, pk=pk, order_id=args.order, session_id=session_id, pi_id=pi_id,
                             amount=0, by=args.by, verdict="payment_failed", now=int(time.time())))
        return 0
    if not rows[3][1]:
        print(f"\nNot settled (PaymentIntent {status or 'unknown'}). Nothing to do yet; check again later.")
        return 2
    bt = (pi.get("latest_charge") or {}).get("balance_transaction") or {}
    print(f"\nLedger figures for the tenant (balance transaction {bt.get('id')}): gross={bt.get('amount')} "
          f"fee={bt.get('fee')} net={bt.get('net')} {bt.get('currency')}")
    rows_needed = effects(order)
    print("\nIdentity checks pass. STEP 2 FIRST: account for every effect below (done, or N/A with a reason). The "
          "update in step 3 RELEASES the order for download and shipping, so it comes last:")
    for row in rows_needed:
        print(f"  - {row}")
    if any(row.startswith("ESCALATE") for row in rows_needed) and not args.escalations_resolved:
        print("\nThis order has effects that must be ESCALATED. Do not release it until they are resolved; if they "
              "can't be, escalate or arrange a verified refund (§8c step 5). No release command is printed.")
        return 1
    print("\nSTEP 3, only after every item above is accounted for (conditional: refused if anything changed):\n")
    print(update_command(env=args.env, pk=pk, order_id=args.order, session_id=session_id, pi_id=pi_id,
                         amount=int(order.get("amount_total") or 0), by=args.by, verdict="paid", now=int(time.time())))
    print("\nSTEP 4: verify the release (download link / Orders row) and tell the tenant what was done, what wasn't, "
          "and what they must do.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
