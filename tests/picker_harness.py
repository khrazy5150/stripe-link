"""The stand-in API and the browser runner for tests/test_picker_dialog_behaviour.py.

Builds dashboard/test-harness (the REAL Offers and Landing Pages screens, mounted alone), serves it from a
local server that also answers the API calls those screens make, and runs one scenario in headless Chrome
inside a frame of the asked-for size (a headless window will not go narrower than 500px).
"""
import http.server
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / "dashboard"
CHROME = next((path for path in (
    os.environ.get("CHROME_BIN", ""), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    shutil.which("google-chrome") or "", shutil.which("chromium") or "", shutil.which("chromium-browser") or "",
) if path and pathlib.Path(path).exists()), "")
NPX = shutil.which("npx") or ""
READY = bool(CHROME and NPX and (DASHBOARD / "node_modules" / "vite").exists())
WHY_NOT = "needs Chrome, npx and the dashboard's node_modules"

SHAPES = {"portrait": (1066, 1600), "landscape": (1600, 900), "square": (800, 800)}
LONG = " with a very long name that would take three or four lines of a card if nothing stopped it from doing so"


def svg(width, height):
    return (f"<svg xmlns='http://www.w3.org/2000/svg' width='{width}' height='{height}' viewBox='0 0 {width} {height}'>"
            f"<rect width='{width}' height='{height}' fill='#37a'/></svg>").encode()


def product(i):
    """Item i. Every seventh is a lead-generation product, which cannot join a transaction offer."""
    shape = ("portrait", "landscape", "square", None)[i % 4]
    lead = i % 7 == 3
    item = {"product_id": f"prod_{i}", "name": f"Item {i}" + (LONG if i % 10 == 0 else ""), "status": "active", "active": True,
            "product_intent": "lead_gen" if lead else "transaction", "images": [f"/img/{shape}.svg"] if shape else [],
            "default_price_id": f"price_{i}",
            "prices": [{"price_id": f"price_{i}", "unit_amount": 1000 + i * 25, "currency": "usd", "active": True, "context": "standard"}]}
    if lead:
        item["lead_capture"] = {"action": "newsletter"}
    return item


# For the mixing rule (plans/WEBINAR_SALES.md §26.117). The 46 items, of which Item 4 is the one allowed
# exception: a paid product with an "After registering" price. One service, which is a transaction item.
# And one stored offer that already holds two paid items beside a registration, as an older picker let through.
def mix_products():
    rows = [product(i) for i in range(1, 47)]
    rows[3]["prices"].append({"price_id": "price_4_after", "unit_amount": 200, "currency": "usd", "active": True,
                              "context": "post_registration"})
    return rows


MIX_SERVICE = {"service_id": "svc_1", "name": "A Service", "active": True, "default_price_id": "svcprice_1",
               "prices": [{"price_id": "svcprice_1", "unit_amount": 5000, "currency": "usd", "active": True, "context": "standard"}]}
MIXED_OFFER = {"schema_version": "2026-05-29", "document_type": "offer", "tenant_id": "tenant_harness", "offer_id": "offer_mixed",
               "name": "Mixed by an older picker", "slug": "mixed", "status": "active", "product_intent": "transaction",
               "offer_type": "bundle", "stripe_mode": "test", "discount": {"mode": "none"}, "checkout": {"mode": "payment"},
               "items": [{"product_id": "prod_1", "price_id": "price_1", "quantity": 1},
                         {"product_id": "prod_2", "price_id": "price_2", "quantity": 1},
                         {"product_id": "prod_3", "price_id": "price_3", "quantity": 1}]}


def landing_page(i, status="published"):
    shape = ("portrait", "landscape", "square", None)[i % 4]
    name = f"Page {i}" + (LONG if i % 10 == 0 else "") if status == "published" else f"Draft {i}"
    hero = [{"id": "hm", "type": "hero_media", "images": [f"/img/{shape}.svg"]}] if shape else []
    return {"page_id": f"page_{i}_{status}", "name": name, "status": status, "offer_id": f"offer_{i}", "route": {"slug": f"page-{i}"},
            "revision": 1, "updated_at": 1700000000 + i, "sections": hero + [{"id": "hero", "type": "hero", "headline": name}]}


EDITING = {"page_id": "page_editing", "name": "The page being edited", "status": "draft", "offer_id": "offer_edit",
           "route": {"slug": "editing"}, "revision": 1, "updated_at": 1800000000,
           "sections": [{"id": "hero", "type": "hero", "headline": "Editing"},
                        {"id": "ribbon", "type": "page_ribbon", "headline": "See this", "body": "A ribbon.",
                         "cta": {"action": "promote_page", "label": "Look"}}]}

# The author's own case (plans/WEBINAR_SALES.md §26.106): a page WITH an offer and a hero of its own that
# also lists products. It showed the store's house; it shows its hero. Beside it, a true storefront, which
# has no offer and shows its logo.
MARKS = [
    {"page_id": "page_gifts", "name": "Amazing Gifts Ideas", "status": "published", "offer_id": "offer_gifts",
     "route": {"slug": "amazing-gifts"}, "revision": 1, "updated_at": 1700000900,
     "sections": [{"id": "hm", "type": "hero_media", "images": ["/img/landscape.svg"]},
                  {"id": "bh", "type": "brand_hero", "logo_url": "/img/portrait.svg"},
                  {"id": "grid", "type": "catalog_grid", "heading": "Gifts"}]},
    {"page_id": "page_store", "name": "The Store", "status": "published", "route": {"slug": "store"},
     "revision": 1, "updated_at": 1700000800,
     "sections": [{"id": "bh", "type": "brand_hero", "logo_url": "/img/square.svg"},
                  {"id": "grid", "type": "catalog_grid", "heading": "Everything"}]},
]


# For the builder's destination feedback (plans/WEBINAR_SALES.md §26.122): one page holding the four
# elements a tenant types an address into, with one address of each kind. `links` is a Site on a shared
# platform address; `linksown` is the same page on a Site with its own verified domain.
LINKS_PAGE = {"page_id": "page_editing", "name": "The page being edited", "status": "draft", "offer_id": "offer_edit",
              "route": {"slug": "editing"}, "revision": 1, "updated_at": 1800000000,
              "sections": [{"id": "hero", "type": "hero", "headline": "Editing"},
                           {"id": "cards", "type": "link_cards", "items": [
                               {"url": "https://github.com/acme", "label": "Trusted"},
                               {"url": "https://google.com", "label": "Unlisted"},
                               {"url": "https://paypal.me/acme", "label": "Payment handle"},
                               {"url": "javascript:alert(1)", "label": "Not an address"},
                               {"url": "https://shop.jbay.be/thing", "label": "Ours"}]},
                           {"id": "social", "type": "social_links", "items": [
                               {"url": "https://instagram.com/acme"}, {"url": "https://social.example/acme"}]},
                           {"id": "tips", "type": "tip_jar", "url": "https://venmo.com/u/acme", "label": "Leave a tip"},
                           {"id": "ribbon", "type": "page_ribbon", "headline": "See this", "body": "A ribbon.",
                            "cta": {"action": "redirect", "target": "https://google.com", "label": "Look"}}]}


# A link hub: the one kind of page whose builder offers a tip jar.
LINKS_OFFER = {"offer_id": "offer_edit", "name": "Links", "status": "active", "active": True, "intent": "lead_gen",
               "product_intent": "lead_gen", "lead_capture_action": "social_redirect",
               "items": [{"product_id": "prod_3", "price_id": "price_3", "quantity": 1}]}


def links_site(fixture):
    site = _site("site_links", "A Site with links", ["page_editing"])
    if fixture == "linksown":
        site["hosting"] = {"type": "custom", "custom_domain": "shop.acme.example", "verification": {"verified": True}}
    return site


def pages(fixture):
    if fixture in ("links", "linksown"):
        return [LINKS_PAGE]
    if fixture == "marks":
        return [EDITING] + MARKS
    if fixture == "empty":
        return [EDITING, landing_page(901, "draft")]
    return [EDITING] + [landing_page(i) for i in range(1, count_of(fixture) + 1)] + [landing_page(i, "draft") for i in (901, 902)]


def count_of(fixture):
    found = re.match(r"n(\d+)$", fixture)
    return int(found.group(1)) if found else 3


# For the rules added after the mixing rule (plans/WEBINAR_SALES.md §26.119): a second product with an After
# registering price (Item 8), a service that is free (a price of zero), a service with no price at all, and
# three stored offers: a registration with its one After registering product, one stored with two, and a
# paid offer holding the service that has no price.
def rules_products():
    rows = mix_products()
    rows[7]["prices"].append({"price_id": "price_8_after", "unit_amount": 300, "currency": "usd", "active": True,
                              "context": "post_registration"})
    return rows


# For what each product DOES in an offer (fixture `roles`; plans/WEBINAR_SALES.md §26.133). The mixing
# catalogue plus products whose ONLY price is in one funnel context, which is what the 46 never had: Item 4
# has a standard price beside its After registering one, so it was never the product the editor's
# "will not appear anywhere" warning got wrong.
def _only(number, name, context, amount=900):
    prices = [] if context is None else [{"price_id": f"price_{number}_{context}", "unit_amount": amount, "currency": "usd",
                                          "active": True, "context": context}]
    return {"product_id": f"prod_{number}", "name": name, "status": "active", "active": True, "product_intent": "transaction",
            "images": ["/img/square.svg"], "default_price_id": prices[0]["price_id"] if prices else "", "prices": prices}


def roles_products():
    return mix_products() + [_only(47, "After Only", "post_registration"), _only(48, "Downsell Only", "downsell"),
                             _only(49, "Bump Only", "order_bump"), _only(50, "No Prices", None)]


FREE_SERVICE = {"service_id": "svc_free", "name": "A Free Service", "active": True, "default_price_id": "svcprice_free",
                "price": {"currency": "usd", "unit_amount": 0},
                "prices": [{"price_id": "svcprice_free", "unit_amount": 0, "currency": "usd", "context": "standard"}]}
UNPRICED_SERVICE = {"service_id": "svc_unpriced", "name": "An Unpriced Service", "active": True}


def _offer(offer_id, name, intent, items, **more):
    base = {"schema_version": "2026-05-29", "document_type": "offer", "tenant_id": "tenant_harness", "offer_id": offer_id,
            "name": name, "slug": offer_id.replace("_", "-"), "status": "active", "product_intent": intent,
            "offer_type": "single", "stripe_mode": "test", "discount": {"mode": "none"}, "items": items}
    if intent == "transaction":
        base["checkout"] = {"mode": "payment"}
    return {**base, **more}


def _after(product_id, price_id):
    return {"stage": "post_registration", "placement": {"surface": "primary"}, "product_id": product_id,
            "price_id": price_id, "quantity": 1}


_REG = {"product_id": "prod_3", "price_id": "price_3", "quantity": 1}
_REG_LANDING = {"stage": "landing", "placement": {"surface": "primary"}, **_REG}
RULES_OFFERS = [
    _offer("offer_one_after", "Registration with one after", "lead_gen", [_REG],
           purchase_opportunities=[_REG_LANDING, _after("prod_4", "price_4_after")]),
    _offer("offer_two_after", "Registration with two after", "lead_gen", [_REG],
           purchase_opportunities=[_REG_LANDING, _after("prod_4", "price_4_after"), _after("prod_8", "price_8_after")]),
    _offer("offer_unpriced", "Offer with an unpriced service", "transaction",
           [{"product_id": "prod_1", "price_id": "price_1", "quantity": 1}, {"service_id": "svc_unpriced", "quantity": 1}]),
]

# Stored offers for the `roles` fixture: a registration whose paid product has ONLY an After registering
# price, an ordinary paid offer with an order bump, and a paid offer holding a product that has since lost
# every price the offer could use.
ROLES_OFFERS = [
    _offer("offer_roles_registration", "Registration with an after-only product", "lead_gen", [_REG],
           purchase_opportunities=[_REG_LANDING, _after("prod_47", "price_47_post_registration")]),
    _offer("offer_roles_bump", "Offer with an order bump", "transaction", [{"product_id": "prod_1", "price_id": "price_1", "quantity": 1}],
           funnel={"order_bumps": [{"product_id": "prod_49", "price_id": "price_49_order_bump"}]}),
    _offer("offer_roles_unused", "Offer with an item nothing can use", "transaction",
           [{"product_id": "prod_1", "price_id": "price_1", "quantity": 1}, {"product_id": "prod_48", "price_id": "price_48_downsell", "quantity": 1}]),
]

# For copy-to-mode: a page whose offer is products only (with an order bump, so more than the landing
# product has to travel), one whose offer mixes a product and a service, and one whose offer is a service alone.
_P1 = {"product_id": "prod_1", "price_id": "price_1", "quantity": 1}
_SVC = {"service_id": "svc_1", "price_id": "svcprice_1", "quantity": 1}
COPY_OFFERS = [
    _offer("offer_plain", "Products only", "transaction", [_P1],
           funnel={"order_bumps": [{"product_id": "prod_2", "price_id": "price_2"}], "upsells": [], "downsells": []}),
    _offer("offer_both", "A product and a service", "transaction", [_P1, _SVC]),
    _offer("offer_service", "A service alone", "transaction", [_SVC]),
]


def _copy_page(page_id, name, offer_id):
    return {"page_id": page_id, "name": name, "status": "published", "offer_id": offer_id, "route": {"slug": page_id},
            "revision": 1, "updated_at": 1700000000, "sections": [{"id": "hero", "type": "hero", "headline": name}]}


COPY_PAGES = [_copy_page("page_plain", "Page of products", "offer_plain"),
              _copy_page("page_both", "Page with a service", "offer_both"),
              _copy_page("page_service", "Page of a service", "offer_service")]


# The Sites screen copies a whole Site: every page it serves, with each page's catalogue. One Site that
# serves only the product-only page, and one that also serves the two pages whose offers have services.
def _site(site_id, name, page_ids):
    return {"schema_version": "2026-07-01", "document_type": "site", "tenant_id": "tenant_harness", "site_id": site_id,
            "name": name, "status": "active", "environment": "test", "created_at": 1700000000, "updated_at": 1700000000,
            "hosting": {"type": "platform", "platform_hostname": f"{site_id.replace('_', '-')}.jbay.be"},
            "organization": {"name": name}, "indexing": {"eligibility": "blocked"},
            "pages": {f"/{index}": {"page_id": page_id} for index, page_id in enumerate(page_ids)}}


SITES = {"siteplain": _site("site_plain", "A Site of products", ["page_plain"]),
         "siteblocked": _site("site_blocked", "A Site with services", ["page_plain", "page_both", "page_service"])}


def kind_of(fixture):
    """`copy-refused-live` is the `copy` fixture, walked from Live; `rules-two` is `rules`. The whole name is
    the API's address, so each walk's requests can be told apart afterwards."""
    return fixture.split("-")[0]


class Handler(http.server.BaseHTTPRequestHandler):
    site = None

    def log_message(self, *args):
        pass

    def _send(self, status, kind, body):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path.startswith("/api/"):
            _, _, address, *rest = path.split("/")
            fixture = kind_of(address)
            resource = rest[0] if rest else ""
            self.server.calls.append((self.command, address, "/".join(rest), self.path.split("?", 1)[-1]))
            if fixture in SITES:
                # A Site and everything it serves, in the mode the walk started in. The OTHER mode (where a
                # copy looks before it writes) holds nothing.
                asked = re.search(r"[?&]mode=(\w+)", self.path)
                here = (asked.group(1) if asked else "test") == ("live" if address.endswith("-live") else "test")
                one = None
                if here and len(rest) == 2:
                    one = {"pages": next(({"page": page} for page in COPY_PAGES if page["page_id"] == rest[1]), None),
                           "offers": next(({"offer": offer} for offer in COPY_OFFERS if offer["offer_id"] == rest[1]), None),
                           "products": next(({"product": product(i)} for i in (1, 2, 3) if f"prod_{i}" == rest[1]), None),
                           "sites": {"site": SITES[fixture]} if rest[1] == SITES[fixture]["site_id"] else None}.get(resource)
                if one:
                    return self._send(200, "application/json", json.dumps(one).encode())
                if len(rest) == 2 and resource in ("pages", "offers", "products", "sites") and rest[1] != "subdomain":
                    return self._send(404, "application/json", json.dumps({"error": "not_found"}).encode())
                body = {"sites": [SITES[fixture]] if here else [], "pages": COPY_PAGES if here else [], "services": [MIX_SERVICE],
                        "offers": COPY_OFFERS if here else [], "products": [], "coupons": [], "events": [], "collections": []}
                return self._send(200, "application/json", json.dumps(body).encode())
            if resource == "products":
                if fixture == "error":
                    return self._send(500, "application/json", json.dumps({"error": "The catalogue could not be read."}).encode())
                if fixture == "slow":
                    time.sleep(1.0)
                rows = ([] if fixture == "empty" else mix_products() if fixture == "mix" else rules_products() if fixture == "rules"
                        else roles_products() if fixture == "roles"
                        else [product(i) for i in range(1, count_of(fixture) + 1)])
                return self._send(200, "application/json", json.dumps({"products": rows}).encode())
            if resource == "pages" and len(rest) == 1:
                return self._send(200, "application/json", json.dumps({"pages": COPY_PAGES if fixture == "copy" else pages(fixture)}).encode())
            # One service where the catalogue is slow: services arrive first, and are items too.
            services = ([MIX_SERVICE, FREE_SERVICE, UNPRICED_SERVICE] if fixture == "rules"
                        else [MIX_SERVICE] if fixture in ("slow", "mix", "copy") else [])
            stored = {"mix": [MIXED_OFFER], "rules": RULES_OFFERS, "roles": ROLES_OFFERS, "copy": COPY_OFFERS,
                      "links": [LINKS_OFFER], "linksown": [LINKS_OFFER]}.get(fixture, [])
            if resource == "offers" and len(rest) == 2:
                found = next((offer for offer in stored if offer["offer_id"] == rest[1]), None)
                if found:
                    return self._send(200, "application/json", json.dumps({"offer": found}).encode())
            body = {"services": services, "offers": stored, "sites": [], "coupons": [],
                    "events": [], "collections": []}
            if fixture in ("links", "linksown"):
                body.update({"sites": [links_site(fixture)], "hosting_domain": "jbay.be"})
            return self._send(200, "application/json", json.dumps(body).encode())
        if path.startswith("/img/"):
            shape = re.search(r"/img/(\w+)", path).group(1)
            return self._send(200, "image/svg+xml", svg(*SHAPES[shape]))
        if path == "/frame.html":
            query = self.path.split("?", 1)[1]
            width, height = re.search(r"w=(\d+)", query).group(1), re.search(r"h=(\d+)", query).group(1)
            return self._send(200, "text/html; charset=utf-8", FRAME.format(query=query, width=width, height=height).encode())
        target = (self.site / (path.lstrip("/") or "index.html")).resolve()
        if self.site not in target.parents or not target.is_file():
            return self._send(404, "text/plain", b"not found")
        kind = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".woff2": "font/woff2",
                ".webp": "image/webp", ".svg": "image/svg+xml"}.get(target.suffix, "application/octet-stream")
        return self._send(200, kind, target.read_bytes())

    # Nothing is stored; anything that tries to write is recorded, with the mode it was written for, and
    # answered emptily.
    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            sent = json.loads(raw or b"{}")
        except ValueError:
            sent = {}
        sent = sent if isinstance(sent, dict) else {}
        entries = [e for e in (sent.get("purchase_opportunities") or sent.get("items") or []) if isinstance(e, dict)]
        asked = re.search(r"[?&]mode=(\w+)", self.path)
        # `mode` is the mode the request was ADDRESSED to (?mode=, which is what the server stores under);
        # `document_mode` is what the document itself says, where it says anything.
        wrote = {"mode": asked.group(1) if asked else "", "document_mode": sent.get("stripe_mode", ""),
                 "id": sent.get("site_id") or sent.get("page_id") or sent.get("product_id") or sent.get("offer_id") or "",   # a page names its offer too
                 "after_registering": [e.get("product_id") for e in entries if e.get("stage") == "post_registration"],
                 "services": sorted({e["service_id"] for e in entries if e.get("service_id")})}
        self.server.calls.append((self.command, "", self.path, json.dumps(wrote)))
        self._send(200, "application/json", b"{}")

    do_PUT = do_DELETE = do_POST


class Server(http.server.ThreadingHTTPServer):
    """The stand-in server, with room for the connections that arrive together.

    Python's default is a queue of 5 waiting connections. Every request here is its own connection and each
    browser opens up to six at once, so with several browsers the queue filled and a connection was reset:
    a script, and the screen never mounted; a stylesheet, and it mounted unstyled; the page list, and the
    walk "timed out"; the frame, and there was no report. Six browsers on the same walks: a queue of 1, 35
    of 176 walks failed; 5, 3 of 484; 128, none of 352 (author, 2026-12-24; plans/TODO.md, the browser
    harness entry). 128 is the most this machine's kernel allows a listener.
    """
    request_queue_size = 128


FRAME = """<!doctype html><meta charset="utf-8"><body style="margin:0">
<iframe src="/index.html?{query}" style="width:{width}px;height:{height}px;border:0;display:block"></iframe>
<pre id="out" hidden></pre>
<script>addEventListener("message", function (e) {{ document.getElementById("out").textContent = e.data; }});</script>"""

_state = {}
_seen = {}
# What the page says when the screen's own script or stylesheet did not arrive: it was never mounted.
NEVER_STARTED = ("Failed to fetch dynamically imported module", "Unable to preload CSS")


def built():
    """The harness, built once per test run into a folder that is removed at the end."""
    if "site" not in _state:
        folder = tempfile.mkdtemp(prefix="picker-harness-")
        done = subprocess.run([NPX, "vite", "build", "--config", "test-harness/vite.config.js", "--outDir", folder, "--logLevel", "error"],
                              cwd=DASHBOARD, capture_output=True, text=True, timeout=300)
        if done.returncode:
            raise AssertionError("the harness did not build:\n" + done.stdout[-2000:] + done.stderr[-2000:])
        _state["site"] = pathlib.Path(folder).resolve()
        Handler.site = _state["site"]
        server = Server(("127.0.0.1", 0), Handler)
        server.calls = []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        _state["server"] = server
    return _state["server"]


def close():
    if "server" in _state:
        _state["server"].shutdown()
        shutil.rmtree(_state["site"], ignore_errors=True)
        _state.clear()


BROWSER_LIMIT = 240


def browse(command, key):
    """One browser from start to exit. Returns what it printed and what it complained of.

    Its output goes to files and the wait is on the BROWSER. Through pipes the wait was on the pipes, and
    Chrome starts its updater twenty seconds in: the updater inherits the pipes and outlives the browser, so
    a walk that ran past twenty seconds was waited on long after the browser had left with its report
    written (author, 2026-12-24; plans/TODO.md, the browser harness entry).

    A browser still running at the limit is a failure, said with what it had printed and complained of. It
    is asked to leave before it is ended: one that is asked removes its own profile folder, one that is
    ended leaves it behind. It is not given a profile folder of its own to make that tidier: with one, it
    prints its report and then never leaves.
    """
    folder = tempfile.mkdtemp(prefix="picker-walk-")
    try:
        with open(os.path.join(folder, "out"), "w+", encoding="utf-8", errors="replace") as out, \
                open(os.path.join(folder, "err"), "w+", encoding="utf-8", errors="replace") as err:
            browser = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=err)
            try:
                browser.wait(timeout=BROWSER_LIMIT)
            except BaseException as stopped:
                browser.terminate()
                try:
                    browser.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    browser.kill()
                    browser.wait()
                if not isinstance(stopped, subprocess.TimeoutExpired):
                    raise
                out.seek(0)
                err.seek(0)
                raise AssertionError(f"the browser for {key} was still running after {BROWSER_LIMIT} seconds. "
                                     f"It had printed {len(out.read())} characters and said: {err.read()[-600:]}") from stopped
            out.seek(0)
            err.seek(0)
            return out.read(), err.read()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def run(screen, scenario, fixture="n46", size=(1440, 900)):
    """One walk through a real screen. Returns what the scenario reported."""
    key = (screen, scenario, fixture, size)
    if key not in _seen:
        server = built()
        query = f"screen={screen}&scenario={scenario}&fixture={fixture}&w={size[0]}&h={size[1]}"
        command = [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--window-size=1700,1300",
                   "--virtual-time-budget=30000", "--dump-dom", f"http://127.0.0.1:{server.server_address[1]}/frame.html?{query}"]
        # A browser that printed nothing is asked once more: several start side by side, and one that is
        # starved of the machine gives up before the page has spoken. A walk that REPORTS a failure is
        # never run again.
        # The same for a page whose own script or stylesheet never arrived (NEVER_STARTED): the screen was
        # never mounted, so no walk was made and there is nothing to disbelieve.
        for attempt in (1, 2):
            printed, complaints = browse(command, key)
            found = re.search(r'<pre id="out"[^>]*>([^<]*)</pre>', printed)
            if found and found.group(1) and not (attempt == 1 and any(text in found.group(1) for text in NEVER_STARTED)):
                break
        else:
            raise AssertionError(f"no report from {key}: {complaints[-600:]}")
        result = json.loads(found.group(1).replace("&quot;", '"').replace("&amp;", "&").replace("&gt;", ">").replace("&lt;", "<"))
        if "error" in result:
            raise AssertionError(f"{key}: {result['error']}\n{result.get('errors')}")
        if (result["width"], result["height"]) != size:
            raise AssertionError(f"{key}: drawn at {result['width']} x {result['height']}")
        _seen[key] = result
    return _seen[key]


def prewarm(cases, workers=3):
    """Run many walks side by side: each is its own Chrome, and one at a time is most of a minute per ten.

    Three at once, not six (author, 2026-12-23). Six on an eight-core machine starved a walk often enough
    that the file failed alone one run in three ("timed out waiting for the page in the list"); three passed
    five of five and finished sooner. plans/TODO.md, the browser harness entry.
    """
    from concurrent.futures import ThreadPoolExecutor
    built()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(lambda case: run(*case), cases))


def calls():
    return list(built().calls)


def writes(fixture):
    """Every write a walk made, as (resource, what was written). The fixture's whole name is in the address."""
    found = []
    for method, _, path, wrote in built().calls:
        if method != "GET" and f"/api/{fixture}/" in path:
            found.append((path.split(f"/api/{fixture}/", 1)[1].split("?", 1)[0], json.loads(wrote)))
    return found


if __name__ == "__main__":
    import sys
    try:
        print(json.dumps(run(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "n46",
                             (int(sys.argv[4]), int(sys.argv[5])) if len(sys.argv) > 5 else (1440, 900)), indent=1)[:6000])
    finally:
        close()
