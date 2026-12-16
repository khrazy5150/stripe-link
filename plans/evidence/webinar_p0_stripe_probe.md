# Webinar P0 — Stripe probe on the pinned API version (2026-12-15)

Evidence for `plans/WEBINAR_SALES.md` §14.1. Stripe **test mode**, DEV tenant's connected account. The probe
created two products, one price and four unpaid Checkout Sessions and archived or expired all of them
itself. No payment was made. Stripe object ids are redacted; no key, account id or customer data appears.

## Output

```
pinned version: 2024-06-20 | connected account: yes | key: test
{
 "T1 same key, same params -> same product": true,
 "T1 same key, different params -> refused": [
  true,
  {
   "status_code": 400,
   "code": null,
   "error_type": null,
   "msg": "Keys for idempotent requests can only be used with the same parameters they were first used with. Try using a key other than 'p0probe:1545ed5b:product' if you meant to execute a different request."
  }
 ],
 "T2 custom id accepted": true,
 "T2 second create with same id -> refused": [
  true,
  {
   "status_code": 400,
   "code": null,
   "error_type": null,
   "msg": "Product already exists."
  }
 ],
 "T2 read back by id": true,
 "T3 price same key -> same price": true,
 "T3 duplicate lookup_key without idempotency key -> refused": [
  true,
  {
   "status_code": 400,
   "code": null,
   "error_type": null,
   "msg": "Price price_<redacted> already uses this `lookup_key`. Use a unique key or transfer the key from that price."
  }
 ],
 "T3 list by lookup_key finds exactly one, immediately": true,
 "T3 list by product returns metadata.price_id": [
  "price_probe_1545ed5b"
 ],
 "T5 expires_at 25 min -> refused": [
  true,
  {
   "status_code": 400,
   "code": null,
   "error_type": null,
   "msg": "The `expires_at` timestamp must be at least 30 minutes from Checkout Session creation."
  }
 ],
 "T5 expires_at ~30 min -> accepted": {
  "status": "open",
  "expires_in_s": 1820
 },
 "T6 expire open session": "expired",
 "T6 expire again -> ": [
  false,
  {
   "status_code": 400,
   "code": null,
   "error_type": null,
   "msg": "Only Checkout Sessions with a status in [\"open\"] can be expired. This Checkout Session has a status of `expired`."
  }
 ],
 "T4 session with ARCHIVED price -> ": [
  "refused",
  {
   "status_code": 400,
   "code": null,
   "error_type": null,
   "msg": "The price specified is inactive. This field only accepts active prices."
  }
 ],
 "T4 inline price on ARCHIVED product -> ": [
  "accepted",
  null
 ],
 "T4 inline price with inline product_data -> ": [
  "accepted",
  null
 ]
}
probe objects archived; tag 1545ed5b
```

## Script

```python
"""P0 probe: Stripe behaviours on the pinned API version, TEST MODE ONLY, DEV tenant's connected account.
Creates one probe product + prices + unpaid Checkout Sessions, then archives/expires them. Prints no secrets."""
import json, os, secrets, sys, time
import boto3

REPO = "/Users/morpheus/Documents/Development/aws/sam/stripe-link"
sys.path.insert(0, f"{REPO}/src")
env = boto3.client("lambda", region_name="us-west-2").get_function_configuration(
    FunctionName="jb-product-sync-dev")["Environment"]["Variables"]
os.environ.update(env)
os.environ.setdefault("AWS_DEFAULT_REGION", "us-west-2")
os.environ.setdefault("AWS_REGION", "us-west-2")

from stripe_link import stripe_client
from stripe_link.stripe_client import stripe_request, StripeApiError
from stripe_link.repositories.documents import stripe_keys_repository
from stripe_link.stripe_platform_secrets import checkout_credentials

TENANT, MODE = "<DEV test tenant id>", "test"
keys = stripe_keys_repository().get(TENANT, mode=MODE) or {}
api_key, acct = checkout_credentials(TENANT, MODE, keys, None)
assert api_key.startswith("sk_test_"), "refusing: not a test key"
assert acct, "expected a connected account"
print("pinned version:", stripe_client.STRIPE_API_VERSION, "| connected account: yes | key: test")


def call(method, path, data=None, params=None, idem=None):
    try:
        return True, stripe_request(method, path, api_key=api_key, stripe_account=acct, data=data,
                                    params=params, idempotency_key=idem)
    except StripeApiError as exc:
        return False, {k: getattr(exc, k, None) for k in ("status_code", "code", "error_type")} | {"msg": str(exc)[:220]}


tag = secrets.token_hex(4)
out = {}

# T1 idempotency key on product create
k = f"p0probe:{tag}:product"
ok1, a = call("POST", "/products", {"name": f"P0 probe {tag}", "metadata[jb_probe]": tag}, idem=k)
ok2, b = call("POST", "/products", {"name": f"P0 probe {tag}", "metadata[jb_probe]": tag}, idem=k)
ok3, c = call("POST", "/products", {"name": f"P0 probe {tag} CHANGED", "metadata[jb_probe]": tag}, idem=k)
out["T1 same key, same params -> same product"] = ok1 and ok2 and a["id"] == b["id"]
out["T1 same key, different params -> refused"] = (not ok3, c if not ok3 else c.get("id"))
pid_a = a["id"]

# T2 caller-chosen product id
cid = f"jbprobe_{tag}"
ok, d = call("POST", "/products", {"id": cid, "name": f"P0 probe custom {tag}"})
out["T2 custom id accepted"] = ok and d.get("id") == cid
ok, e = call("POST", "/products", {"id": cid, "name": f"P0 probe custom {tag}"})
out["T2 second create with same id -> refused"] = (not ok, e if not ok else "CREATED A DUPLICATE")
ok, g = call("GET", f"/products/{cid}")
out["T2 read back by id"] = ok and g.get("id") == cid

# T3 prices: idempotency + lookup_key
lk = f"jbprobe_{tag}_1000_usd"
pk = f"p0probe:{tag}:price:1000"
pdata = {"product": cid, "unit_amount": 1000, "currency": "usd", "lookup_key": lk, "metadata[price_id]": f"price_probe_{tag}"}
ok1, p1 = call("POST", "/prices", pdata, idem=pk)
ok2, p2 = call("POST", "/prices", pdata, idem=pk)
out["T3 price same key -> same price"] = ok1 and ok2 and p1["id"] == p2["id"]
ok, p3 = call("POST", "/prices", pdata)  # no idempotency key, same lookup_key
out["T3 duplicate lookup_key without idempotency key -> refused"] = (not ok, p3 if not ok else "CREATED A DUPLICATE")
ok, lst = call("GET", "/prices", params={"lookup_keys[]": lk, "limit": 5})
out["T3 list by lookup_key finds exactly one, immediately"] = ok and [x["id"] for x in lst.get("data", [])] == [p1["id"]]
ok, lst2 = call("GET", "/prices", params={"product": cid, "limit": 10})
out["T3 list by product returns metadata.price_id"] = ok and [x.get("metadata", {}).get("price_id") for x in lst2.get("data", [])]

# T5 checkout session expiry bounds
now = int(time.time())
base = {"mode": "payment", "success_url": "https://example.com/ok", "cancel_url": "https://example.com/no",
        "line_items[0][price]": p1["id"], "line_items[0][quantity]": 1}
ok, s_short = call("POST", "/checkout/sessions", {**base, "expires_at": now + 25 * 60})
out["T5 expires_at 25 min -> refused"] = (not ok, s_short if not ok else "ACCEPTED")
ok, s30 = call("POST", "/checkout/sessions", {**base, "expires_at": now + 30 * 60 + 20})
out["T5 expires_at ~30 min -> accepted"] = ok and {"status": s30.get("status"), "expires_in_s": s30.get("expires_at", 0) - now}

# T6 expire an open session
if ok:
    okx, x = call("POST", f"/checkout/sessions/{s30['id']}/expire")
    out["T6 expire open session"] = okx and x.get("status")
    oky, y = call("POST", f"/checkout/sessions/{s30['id']}/expire")
    out["T6 expire again -> "] = (oky, y.get("status") if oky else y)

# T4 archived price / archived product at checkout
call("POST", f"/prices/{p1['id']}", {"active": "false"})
ok, s_arch = call("POST", "/checkout/sessions", base)
out["T4 session with ARCHIVED price -> "] = ("accepted" if ok else "refused", None if ok else s_arch)
inline = {"mode": "payment", "success_url": "https://example.com/ok", "cancel_url": "https://example.com/no",
          "line_items[0][quantity]": 1, "line_items[0][price_data][currency]": "usd",
          "line_items[0][price_data][unit_amount]": 1000}
call("POST", f"/products/{cid}", {"active": "false"})
ok, s_in1 = call("POST", "/checkout/sessions", {**inline, "line_items[0][price_data][product]": cid})
out["T4 inline price on ARCHIVED product -> "] = ("accepted" if ok else "refused", None if ok else s_in1)
if ok: call("POST", f"/checkout/sessions/{s_in1['id']}/expire")
ok, s_in2 = call("POST", "/checkout/sessions", {**inline, "line_items[0][price_data][product_data][name]": f"P0 probe inline {tag}"})
out["T4 inline price with inline product_data -> "] = ("accepted" if ok else "refused", None if ok else s_in2)
if ok: call("POST", f"/checkout/sessions/{s_in2['id']}/expire")
if s_arch and isinstance(s_arch, dict) and s_arch.get("id"): call("POST", f"/checkout/sessions/{s_arch['id']}/expire")

# cleanup: archive what the probe made
call("POST", f"/products/{pid_a}", {"active": "false"})
call("POST", f"/products/{cid}", {"active": "false"})
print(json.dumps(out, indent=1, default=str))
print("probe objects archived; tag", tag)
```

## Other P0 checks (commands, read-only, DEV)

- Events function vs leads table: `aws iam simulate-principal-policy` on the role of `jb-events-api-dev` for
  `dynamodb:PutItem|GetItem|Query` on `jb-lead-capture-dev` → `PutItem implicitDeny`, `GetItem allowed`,
  `Query allowed`.
- Page publish stream mapping: `aws lambda list-event-source-mappings --function-name jb-page-publish-dev` →
  batch 10, parallelization 1, 10 retries, bisect on error, `ReportBatchItemFailures`.
- Post-registration, real code, in memory: the offer validator answers "purchase opportunity stage must be
  one of: checkout, landing, post_purchase"; `resolve_offer` with the claim link's selection returns only the
  free registration product (add-on as a post-registration item), or the registration product plus the
  add-on at its **standard** 14700 instead of the advertised 2700 (add-on as a second landing item).
