"""Replace each offer's stored `presentation.brand` with its products' own brand (author decision 2026-11-29).

Before that date the field could hold the SELLER's name ("Poliaxis Nutrition"), which the semantic model read
as the product's brand, so it reached slugs, keywords and ad copy. The offer save path now derives the field
from the products (`semantic.product_brand`); this brings stored offers into line without waiting for a save.

Slugs are deliberately NOT touched: existing addresses stay as they are so no shared or indexed link breaks.

Dry run by default. Usage:
    python scripts/clear_legacy_offer_brands.py --env dev            # show what would change
    python scripts/clear_legacy_offer_brands.py --env dev --apply    # change it

Run prod only after prod runs the renderer that no longer reads `presentation.brand` as the seller.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import boto3

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from stripe_link.domain.opportunities import STAGE_LANDING, stage_opportunities  # noqa: E402
from stripe_link.domain.semantic import product_brand  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--env", choices=("dev", "prod"), required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    dynamo = boto3.resource("dynamodb", region_name="us-west-2")
    offers = dynamo.Table(f"jb-offers-{args.env}")
    products = dynamo.Table(f"jb-products-{args.env}")

    changed = 0
    scan = {"FilterExpression": "begins_with(SK, :o) AND attribute_exists(presentation.brand)",
            "ExpressionAttributeValues": {":o": "OFFER#"}}
    while True:
        page = offers.scan(**scan)
        for offer in page["Items"]:
            mode = offer["SK"].split("#")[1]
            landing = []
            for opp in stage_opportunities(offer, STAGE_LANDING):
                product_id = str((opp or {}).get("product_id") or "")
                if product_id:
                    item = products.get_item(Key={"PK": offer["PK"], "SK": f"PRODUCT#{mode}#{product_id}"}).get("Item")
                    if item:
                        landing.append(item)
            old = str(offer["presentation"].get("brand") or "")
            new = product_brand(landing)
            if old == new:
                continue
            changed += 1
            print(f"{'APPLY' if args.apply else 'DRY  '} {offer['SK']} slug={offer.get('slug', '')!r} "
                  f"brand {old!r} -> {new or '(none)'!r}")
            if args.apply:
                # Conditioned on the value just read, so an offer saved meanwhile is left to its own save.
                key = {"PK": offer["PK"], "SK": offer["SK"]}
                if new:
                    offers.update_item(Key=key, UpdateExpression="SET presentation.brand = :b",
                                       ConditionExpression="presentation.brand = :old",
                                       ExpressionAttributeValues={":b": new, ":old": old})
                else:
                    offers.update_item(Key=key, UpdateExpression="REMOVE presentation.brand",
                                       ConditionExpression="presentation.brand = :old",
                                       ExpressionAttributeValues={":old": old})
        if "LastEvaluatedKey" not in page:
            break
        scan["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    print(f"{changed} offer(s) {'changed' if args.apply else 'would change'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
