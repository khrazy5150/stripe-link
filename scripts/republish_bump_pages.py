#!/usr/bin/env python3
"""B1.9 of plans/ORDER_BUMP_PLATFORM_FEE.md: find, republish and verify the pages that offer add-ons.

A published page freezes its checkout script. Once the server stops emitting Stripe `optional_items`, a page
still carrying the old script offers no add-ons at all, so every published page whose offer has a
checkout-stage opportunity is republished IN THE SAME RELEASE as the server, and then verified.

Three steps, each opt-in:
- **Inventory (default).** Every published page in every mode whose offer offers add-ons. Changes nothing.
- **--apply.** Re-puts each listed page document (fresh `updated_at`), which fires the publish stream -- the
  same mechanism as `handlers/sites._republish_page`, but every failure is reported instead of swallowed.
- **--verify.** Reads each page's published artifacts from the pages bucket and checks the buyer path the
  offer should have (B1.15): the checkout runtime marker (`data-jb-checkout-runtime="2"`) on the landing page,
  then EITHER the Extras step -- a landing CTA pointing at the extras router, no add-on panel on the landing
  page, and a noindex `{page_id}__extras` artifact -- OR, for a listicle, the add-on panel in the cart
  drawer. Prints the CDN URLs to test.

Usage:
    python scripts/republish_bump_pages.py --env dev                 # inventory only
    python scripts/republish_bump_pages.py --env dev --apply         # republish the inventory
    python scripts/republish_bump_pages.py --env dev --verify        # check the artifacts

Temporary migration code: delete once the cutover is verified in both environments (B1.9 step 8).
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

REGION = os.environ.get("AWS_REGION", "us-west-2")
ACCOUNT = "150544707159"
MARKER = 'data-jb-checkout-runtime="2"'
PANEL = 'class="sl-addon-input"'
EXTRAS_CTA = 'data-checkout-extras-url='
EXTRAS_SECTION = 'data-section-type="order_extras"'
NOINDEX = 'noindex'


def inventory(env: str) -> list[dict]:
    import boto3
    from boto3.dynamodb.conditions import Attr

    os.environ.setdefault("PAGES_TABLE", f"jb-pages-{env}")
    os.environ.setdefault("OFFERS_TABLE", f"jb-offers-{env}")
    os.environ.setdefault("PRODUCTS_TABLE", f"jb-products-{env}")
    from stripe_link.domain import order_bumps
    from stripe_link.domain.opportunities import STAGE_CHECKOUT, STAGE_LANDING, derived_offer_type, stage_opportunities
    from stripe_link.repositories.documents import offers_repository, products_repository

    table = boto3.resource("dynamodb", region_name=REGION).Table(f"jb-pages-{env}")
    kwargs = {"FilterExpression": Attr("status").eq("published") & Attr("SK").begins_with("PAGE#")}
    rows = []
    while True:
        page = table.scan(**kwargs)
        rows.extend(page.get("Items") or [])
        if not page.get("LastEvaluatedKey"):
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    affected = []
    for row in rows:
        _, mode, page_id = str(row["SK"]).split("#", 2)
        tenant_id = str(row.get("tenant_id") or str(row["PK"]).split("#", 1)[1])
        offer_id = str(row.get("offer_id") or "")
        if not offer_id:
            continue
        offer = offers_repository(mode=mode).get(tenant_id, offer_id) or {}
        bumps = stage_opportunities(offer, STAGE_CHECKOUT)
        if bumps:
            products_by_id = {}
            for item in stage_opportunities(offer, STAGE_LANDING):
                product = products_repository(mode=mode).get(tenant_id, str(item.get("product_id") or ""))
                if product:
                    products_by_id[str(item["product_id"])] = product
            order_bumps.load_products(tenant_id, offer, products_by_id, products_repository(mode=mode))
            listicle = derived_offer_type(offer) == "listicle"
            sellable = order_bumps.offered(offer, products_by_id, key_mode=order_bumps.key_mode(offer))
            affected.append({"tenant_id": tenant_id, "mode": mode, "page_id": page_id, "offer_id": offer_id,
                             "slug": str((row.get("route") or {}).get("slug") or ""),
                             "bumps": [str(b.get("price_id") or "") for b in bumps],
                             "path": ("cart_drawer" if listicle and sellable else
                                      "extras" if order_bumps.extras_offered(offer, products_by_id) else "none")})
    return sorted(affected, key=lambda a: (a["tenant_id"], a["page_id"], a["mode"]))


def republish(env: str, entries: list[dict]) -> None:
    from stripe_link.repositories.documents import pages_repository

    now = int(time.time())
    for entry in entries:
        repo = pages_repository(mode=entry["mode"])
        page = repo.get(entry["tenant_id"], entry["page_id"])
        if not page or page.get("status") != "published":
            print(f"  SKIP  {entry['mode']:4} {entry['page_id']}: no longer published")
            continue
        page["updated_at"] = now
        repo.put(page)  # a MODIFY fires page_publish, which re-runs publish_page_document
        print(f"  PUT   {entry['mode']:4} {entry['page_id']} updated_at={now}")


def verify(env: str, entries: list[dict]) -> bool:
    import boto3
    from stripe_link.runtime.artifacts import artifact_paths

    s3 = boto3.client("s3", region_name=REGION)
    bucket = f"jb-pages-{env}-{ACCOUNT}"
    cdn = boto3.client("lambda", region_name=REGION).get_function_configuration(
        FunctionName=f"jb-page-publish-{env}")["Environment"]["Variables"].get("PAGES_DISTRIBUTION_DOMAIN", "")
    def read(key):
        obj = s3.get_object(Bucket=bucket, Key=key)
        return obj["Body"].read().decode("utf-8"), obj["LastModified"].isoformat(timespec="seconds")

    ok = True
    for entry in entries:
        key = artifact_paths(entry["tenant_id"], entry["page_id"], mode=entry["mode"])["published"]
        extras_key = artifact_paths(entry["tenant_id"], f"{entry['page_id']}__extras", mode=entry["mode"])["published"]
        try:
            html, stamp = read(key)
        except Exception as exc:  # noqa: BLE001 - reported, and the run fails
            print(f"  FAIL  {entry['mode']:4} {entry['page_id']}: {type(exc).__name__}: {exc}")
            ok = False
            continue
        try:
            extras_html, _ = read(extras_key)
        except Exception:  # noqa: BLE001 - absence is a finding, judged below
            extras_html = ""
        checks = {"marker": MARKER in html}
        if entry["path"] == "extras":
            checks.update({
                "cta_routes_to_extras": EXTRAS_CTA in html,
                "no_landing_panel": PANEL not in html,
                "extras_page": EXTRAS_SECTION in extras_html,
                "extras_noindex": NOINDEX in extras_html.split("</head>", 1)[0],
            })
        elif entry["path"] == "cart_drawer":
            checks.update({"drawer_panel": PANEL in html, "no_extras_page": not extras_html})
        else:
            checks.update({"no_extras_cta": EXTRAS_CTA not in html, "no_extras_page": not extras_html})
        passed = all(checks.values())
        ok = ok and passed
        print(f"  {'OK  ' if passed else 'FAIL'}  {entry['mode']:4} {entry['page_id']} path={entry['path']} "
              + " ".join(f"{k}={v}" for k, v in checks.items()) + f" artifact={stamp}")
        print(f"          landing https://{cdn}/{key}")
        if extras_html:
            print(f"          extras  https://{cdn}/{extras_key}")
    return ok


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--env", choices=("dev", "prod"), required=True)
    parser.add_argument("--apply", action="store_true", help="republish every listed page")
    parser.add_argument("--verify", action="store_true", help="check each published artifact")
    args = parser.parse_args(argv)

    entries = inventory(args.env)
    print(f"{len(entries)} published page(s) offering add-ons in {args.env}:")
    for e in entries:
        print(f"  {e['mode']:4} {e['page_id']}  tenant={e['tenant_id'][:8]}  offer={e['offer_id']}  "
              f"slug={e['slug']}  path={e['path']}  add-ons={','.join(e['bumps'])}")
    if args.apply:
        print("Republishing:")
        republish(args.env, entries)
    if args.verify:
        print("Verifying artifacts:")
        return 0 if verify(args.env, entries) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
