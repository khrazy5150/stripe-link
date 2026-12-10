#!/usr/bin/env python3
"""Part C of plans/ORDER_BUMP_PLATFORM_FEE.md: correct HISTORICAL TEST-mode bump orders. Dry run by default.

Before Part A (shipped prod 2026-12-10) an order bump's order and ledger entry recorded the platform fee our
pricing EXPECTED, which Stripe never collected (the bump was a Stripe optional item ticked after
`application_fee_amount` was fixed). Part A records what Stripe collected for every NEW order. This brings the
orders written before it into line, through the SAME path the fee sweep uses -- `true_up` on Stripe's own
balance transaction, then `_restate_ledger` -- so a corrected historical order is indistinguishable from one
Part A wrote, apart from its audit stamp.

Safety:
- **TEST mode only, twice.** `--mode` accepts only `test`; every order must sit in a `#test` partition AND its
  PaymentIntent must say `livemode: false`. Anything else is refused, not skipped quietly.
- **Idempotent.** An order whose fee already came from the balance transaction with the expected figure kept
  (Part A's shape, or this script's own earlier run) is skipped. The order write is CONDITIONAL on the fee
  block read, so an order changed meanwhile is left alone and reported.
- **Auditable.** Writes a JSON report (before / after / Stripe / ledger, per order) and stamps the order's fees
  with `corrected_by` + `corrected_at`.
- **No other writes.** Never touches Stripe, payouts, receipts, notifications or live data.

Usage:
    python scripts/correct_order_bump_fees.py --env dev  --mode test                 # dry run
    python scripts/correct_order_bump_fees.py --env prod --mode test --report out.json
    python scripts/correct_order_bump_fees.py --env dev  --mode test --apply         # ONLY after approval

Temporary migration code: delete once both environments are corrected and the report is filed.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

STAMP = "order-bump-fee-2026-12"
REGION = os.environ.get("AWS_REGION", "us-west-2")


class Refused(Exception):
    """A safety rule was broken. The run stops; nothing after it is written."""


def _whole(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def is_bump_order(order: dict[str, Any]) -> bool:
    return any((line or {}).get("is_order_bump") for line in order.get("line_items") or [])


def already_accurate(fees: dict[str, Any]) -> bool:
    """Part A's shape: the fee came from Stripe and the expected figure was kept beside it."""
    return fees.get("platform_fee_source") == "balance_transaction" and "platform_fee_expected" in fees


def is_unconfirmed_subscription_signup(order: dict[str, Any]) -> bool:
    """A subscription SIGN-UP whose fee is still our estimate.

    Until 2026-12-09 the order dropped the session's first invoice, so nothing could reach its charge and the
    estimate stood. Stripe takes `application_fee_percent` of the WHOLE first invoice, so the collected fee
    can differ from the estimate (plans/ORDER_BUMP_PLATFORM_FEE.md B1.10). Renewals are separate orders that
    always named their invoice, so they are not in this category.
    """
    return (bool(str(order.get("subscription_id") or "").strip())
            and str(order.get("line_item_type") or "") == "checkout"
            and str((order.get("fees") or {}).get("fees_source") or "") == "estimate")


def subscription_estimates(orders: list[dict[str, Any]], *,
                           read_first_invoice_fees: Callable[[dict], dict | None]) -> list[dict[str, Any]]:
    """REPORT ONLY: what each unconfirmed subscription sign-up records beside what Stripe collected.

    A separate category from the bump corrections and never written, with or without `--apply`: no
    historical write to these orders is authorized.
    """
    from stripe_link.domain.fee_reconciliation import charge_reference, true_up

    rows = []
    for order in orders:
        if not is_unconfirmed_subscription_signup(order):
            continue
        before = dict(order.get("fees") or {})
        actual = read_first_invoice_fees(order) or {}
        would_be = true_up(before, actual) if "platform_fee" in actual else None
        rows.append({
            "order_id": order.get("order_id"), "tenant_id": order.get("tenant_id"),
            "subscription_id": order.get("subscription_id"), "amount_total": _whole(order.get("amount_total")),
            "has_order_bump": is_bump_order(order),
            "bump_postage": _whole(order.get("bump_shipping_amount")),
            "names_its_charge": charge_reference(order) is not None,
            "recorded_platform_fee": _whole(before.get("platform_fee")),
            "stripe_collected": actual.get("platform_fee"),
            "would_record": would_be,
            "written": False,
        })
    return rows


def plan(order: dict[str, Any], payment_intent: dict[str, Any] | None, *, mode: str) -> dict[str, Any]:
    """What correcting ONE order would do. Pure: no I/O, so the whole decision is testable.

    Returns {"action": "correct"|"skip", "reason": str, "before": fees, "after": fees|None}. Raises `Refused`
    for anything that is not provably a TEST-mode order -- a refusal, never a skip, because a live record
    reaching this function means the selection itself is wrong.
    """
    from stripe_link.domain.fee_reconciliation import fees_from_balance_transaction, true_up

    if mode != "test":
        raise Refused(f"mode {mode!r}: this correction is TEST-mode only")
    if not str(order.get("PK") or "").endswith("#test"):
        raise Refused(f"{order.get('order_id')}: not in a #test partition ({order.get('PK')!r})")
    before = dict(order.get("fees") or {})
    result = {"action": "skip", "reason": "", "before": before, "after": None}
    if not is_bump_order(order):
        result["reason"] = "no order bump"
        return result
    if already_accurate(before):
        result["reason"] = "already records the collected fee"
        return result
    if payment_intent is None:
        result["reason"] = "PaymentIntent unreadable"
        return result
    if payment_intent.get("livemode") is not False:
        raise Refused(f"{order.get('order_id')}: PaymentIntent is not a test-mode payment")
    actual = fees_from_balance_transaction(((payment_intent.get("latest_charge") or {})
                                            .get("balance_transaction")))
    if "platform_fee" not in actual or "stripe_fee" not in actual:
        result["reason"] = "balance transaction does not itemize its fees"
        return result
    after = true_up(before, actual)
    result.update(action="correct", reason="recorded the expected fee, Stripe collected less" if
                  _whole(after.get("platform_fee_discrepancy")) else "provenance only", after=after)
    return result


def run(orders: list[dict[str, Any]], *, mode: str, read_payment_intent: Callable[[dict], dict | None],
        apply: bool, write_order: Callable[[dict, dict, dict], bool] | None = None,
        restate_ledger: Callable[[dict], None] | None = None, read_ledger: Callable[[dict], dict | None],
        now: int) -> list[dict[str, Any]]:
    """Plan every order, then (only with `apply`) write each correction: order first, ledger second.

    Every refusal is raised before ANY write, because all orders are planned first.
    """
    from stripe_link.domain.ledger import sale_entry_from_order

    planned = []
    for order in orders:
        if not is_bump_order(order):
            continue
        decision = plan(order, read_payment_intent(order), mode=mode)
        ledger_before = read_ledger(order)
        row = {"order_id": order.get("order_id"), "tenant_id": order.get("tenant_id"),
               "payment_intent_id": order.get("payment_intent_id"), **decision,
               "ledger_before": (ledger_before or {}).get("amounts"), "ledger_after": None, "written": False}
        if decision["action"] == "correct":
            preview = sale_entry_from_order({**order, "fees": decision["after"]}, now_epoch=now) or {}
            row["ledger_after"] = preview.get("amounts")
        planned.append((order, row))

    if apply:
        for order, row in planned:
            if row["action"] != "correct":
                continue
            after = {**row["after"], "corrected_by": STAMP, "corrected_at": now}
            if not write_order(order, row["before"], after):
                row["reason"] = "order changed since it was read; left alone"
                continue
            restate_ledger({**order, "fees": after, "updated_at": now})
            row["after"] = after
            row["written"] = True
    return [row for _, row in planned]


# ------------------------------------------------------------------------------------------------- I/O
def _aws_io(env: str, mode: str):
    import boto3
    from boto3.dynamodb.conditions import Attr

    from handlers.fee_reconciliation import _restate_ledger
    from stripe_link.repositories.documents import ledger_repository
    from stripe_link.stripe_client import stripe_request

    dynamo = boto3.resource("dynamodb", region_name=REGION)
    orders_table = dynamo.Table(f"jb-orders-{env}")
    keys_table = dynamo.Table(f"jb-stripe-keys-v2-{env}")
    os.environ.setdefault("LEDGER_TABLE", f"jb-ledger-{env}")
    ledger = ledger_repository(mode=mode)
    ssm = boto3.client("ssm", region_name=REGION)
    platform = json.loads(ssm.get_parameter(Name=f"/jb/platform-stripe/{env}", WithDecryption=True)
                          ["Parameter"]["Value"])
    api_key = platform["sk_test"]  # TEST key only: a live PaymentIntent cannot even be read with it

    def orders() -> list[dict]:
        out, kwargs = [], {"FilterExpression": Attr("PK").begins_with("TENANT#") & Attr("PK").contains(f"#{mode}")}
        while True:
            page = orders_table.scan(**kwargs)
            out += [o for o in page["Items"] if str(o.get("PK", "")).endswith(f"#{mode}")]
            if "LastEvaluatedKey" not in page:
                return out
            kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    accounts: dict[str, str] = {}

    def account_for(tenant_id: str) -> str:
        if tenant_id not in accounts:
            items = keys_table.scan(FilterExpression=Attr("tenant_id").eq(tenant_id) & Attr("mode").eq(mode))["Items"]
            accounts[tenant_id] = next((str(i["connect_account_id"]) for i in items if i.get("connect_account_id")), "")
        return accounts[tenant_id]

    def read_payment_intent(order: dict) -> dict | None:
        account = account_for(str(order.get("tenant_id") or ""))
        pi = str(order.get("payment_intent_id") or "")
        if not account or not pi:
            return None
        try:
            return stripe_request("GET", f"/payment_intents/{pi}", api_key=api_key, stripe_account=account,
                                  params={"expand[]": "latest_charge.balance_transaction"})
        except Exception as exc:  # noqa: BLE001 - reported per order, never fatal
            print(f"  ! {order.get('order_id')}: PaymentIntent unreadable ({type(exc).__name__})")
            return None

    def read_first_invoice_fees(order: dict) -> dict | None:
        """The fee Stripe collected on a subscription's first invoice, reached through its session. Read only."""
        from handlers.stripe_webhook import fetch_actual_fees_for_invoice
        account = account_for(str(order.get("tenant_id") or ""))
        invoice = str(order.get("invoice_id") or "")
        try:
            if account and not invoice and order.get("session_id"):
                session = stripe_request("GET", f"/checkout/sessions/{order['session_id']}", api_key=api_key,
                                         stripe_account=account)
                invoice = str(session.get("invoice") or "")
            if not account or not invoice:
                return None
            return fetch_actual_fees_for_invoice(invoice, api_key=api_key, stripe_account=account)
        except Exception as exc:  # noqa: BLE001 - reported per order, never fatal
            print(f"  ! {order.get('order_id')}: first invoice unreadable ({type(exc).__name__})")
            return None

    def read_ledger(order: dict) -> dict | None:
        return ledger.get(str(order.get("tenant_id") or ""), f"le_sale_{order.get('payment_intent_id')}")

    def write_order(order: dict, before: dict, after: dict) -> bool:
        try:
            orders_table.update_item(
                Key={"PK": order["PK"], "SK": order["SK"]},
                UpdateExpression="SET fees = :after, updated_at = :now",
                ConditionExpression="fees = :before",
                ExpressionAttributeValues={":after": _dynamo(after), ":before": _dynamo(before),
                                           ":now": after["corrected_at"]})
            return True
        except dynamo.meta.client.exceptions.ConditionalCheckFailedException:
            return False

    def restate(order: dict) -> None:
        _restate_ledger(ledger, order, int(order["updated_at"]))

    return orders, read_payment_intent, read_ledger, write_order, restate, read_first_invoice_fees


def _dynamo(value: Any) -> Any:
    from decimal import Decimal
    if isinstance(value, dict):
        return {k: _dynamo(v) for k, v in value.items()}
    if isinstance(value, float):
        return Decimal(str(value))
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--env", choices=("dev", "prod"), required=True)
    parser.add_argument("--mode", choices=("test",), required=True)
    parser.add_argument("--apply", action="store_true", help="write the corrections (needs approval)")
    parser.add_argument("--report", default="", help="where to write the JSON report")
    args = parser.parse_args()
    now = int(time.time())
    orders, read_pi, read_ledger, write_order, restate, read_first_invoice = _aws_io(args.env, args.mode)
    all_orders = orders()
    try:
        rows = run(all_orders, mode=args.mode, read_payment_intent=read_pi, apply=args.apply,
                   write_order=write_order, restate_ledger=restate, read_ledger=read_ledger, now=now)
    except Refused as exc:
        print(f"REFUSED: {exc}. Nothing was written.")
        return 2
    verb = "APPLIED" if args.apply else "DRY RUN"
    print(f"{verb} {args.env}/{args.mode}: {len(rows)} bump order(s)")
    for row in rows:
        b, a = row["before"], row["after"] or {}
        lb, la = row["ledger_before"] or {}, row["ledger_after"] or {}
        print(f"  {row['action']:7} {row['order_id'][14:30]} pf {b.get('platform_fee')}"
              f" -> {a.get('platform_fee', '-')} (expected {a.get('platform_fee_expected', '-')},"
              f" discrepancy {a.get('platform_fee_discrepancy', '-')}) net {b.get('net_payout')}"
              f" -> {a.get('net_payout', '-')} | ledger pf {lb.get('platform_fee')} -> {la.get('platform_fee', '-')}"
              f"{' WRITTEN' if row['written'] else ''} | {row['reason']}")
    # A SEPARATE CATEGORY, report only. Nothing here is written, whatever `--apply` says.
    subscriptions = subscription_estimates(all_orders, read_first_invoice_fees=read_first_invoice)
    print(f"REPORT ONLY {args.env}/{args.mode}: {len(subscriptions)} subscription sign-up(s) with an "
          f"unconfirmed fee estimate (never written)")
    for row in subscriptions:
        would = row["would_record"] or {}
        print(f"  report  {row['order_id'][14:30]} total {row['amount_total']} recorded pf"
              f" {row['recorded_platform_fee']} | Stripe collected {row['stripe_collected']}"
              f" (discrepancy {would.get('platform_fee_discrepancy', '-')})"
              f" | bump {'yes' if row['has_order_bump'] else 'no'}, postage {row['bump_postage']}"
              f" | {'sweep can reach it' if row['names_its_charge'] else 'names no charge'}")
    report = args.report or f"order_bump_fee_correction_{args.env}_{verb.replace(' ', '_').lower()}_{now}.json"
    Path(report).write_text(json.dumps({"env": args.env, "mode": args.mode, "apply": args.apply, "at": now,
                                        "stamp": STAMP, "orders": rows,
                                        "unconfirmed_subscription_estimates": subscriptions}, indent=1, default=str))
    print(f"report: {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
