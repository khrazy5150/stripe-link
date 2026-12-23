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


def pages(fixture):
    if fixture == "marks":
        return [EDITING] + MARKS
    if fixture == "empty":
        return [EDITING, landing_page(901, "draft")]
    return [EDITING] + [landing_page(i) for i in range(1, count_of(fixture) + 1)] + [landing_page(i, "draft") for i in (901, 902)]


def count_of(fixture):
    found = re.match(r"n(\d+)$", fixture)
    return int(found.group(1)) if found else 3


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
            _, _, fixture, *rest = path.split("/")
            resource = rest[0] if rest else ""
            self.server.calls.append((self.command, fixture, "/".join(rest), self.path.split("?", 1)[-1]))
            if resource == "products":
                if fixture == "error":
                    return self._send(500, "application/json", json.dumps({"error": "The catalogue could not be read."}).encode())
                if fixture == "slow":
                    time.sleep(1.0)
                rows = [] if fixture == "empty" else mix_products() if fixture == "mix" else [product(i) for i in range(1, count_of(fixture) + 1)]
                return self._send(200, "application/json", json.dumps({"products": rows}).encode())
            if resource == "pages" and len(rest) == 1:
                return self._send(200, "application/json", json.dumps({"pages": pages(fixture)}).encode())
            # One service where the catalogue is slow: services arrive first, and are items too.
            services = [MIX_SERVICE] if fixture in ("slow", "mix") else []
            if resource == "offers" and len(rest) == 2 and fixture == "mix":
                return self._send(200, "application/json", json.dumps({"offer": MIXED_OFFER}).encode())
            body = {"services": services, "offers": [MIXED_OFFER] if fixture == "mix" else [], "sites": [], "coupons": [],
                    "events": [], "collections": []}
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

    # A scenario never saves; anything that tries is recorded and answered emptily.
    def do_POST(self):
        self.server.calls.append((self.command, "", self.path, ""))
        self._send(200, "application/json", b"{}")

    do_PUT = do_DELETE = do_POST


FRAME = """<!doctype html><meta charset="utf-8"><body style="margin:0">
<iframe src="/index.html?{query}" style="width:{width}px;height:{height}px;border:0;display:block"></iframe>
<pre id="out" hidden></pre>
<script>addEventListener("message", function (e) {{ document.getElementById("out").textContent = e.data; }});</script>"""

_state = {}
_seen = {}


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
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.calls = []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        _state["server"] = server
    return _state["server"]


def close():
    if "server" in _state:
        _state["server"].shutdown()
        shutil.rmtree(_state["site"], ignore_errors=True)
        _state.clear()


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
        for _attempt in (1, 2):
            done = subprocess.run(command, capture_output=True, text=True, timeout=240)
            found = re.search(r'<pre id="out"[^>]*>([^<]*)</pre>', done.stdout)
            if found and found.group(1):
                break
        else:
            raise AssertionError(f"no report from {key}: {done.stderr[-600:]}")
        result = json.loads(found.group(1).replace("&quot;", '"').replace("&amp;", "&").replace("&gt;", ">").replace("&lt;", "<"))
        if "error" in result:
            raise AssertionError(f"{key}: {result['error']}\n{result.get('errors')}")
        if (result["width"], result["height"]) != size:
            raise AssertionError(f"{key}: drawn at {result['width']} x {result['height']}")
        _seen[key] = result
    return _seen[key]


def prewarm(cases, workers=6):
    """Run many walks side by side: each is its own Chrome, and one at a time is most of a minute per ten."""
    from concurrent.futures import ThreadPoolExecutor
    built()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(lambda case: run(*case), cases))


def calls():
    return list(built().calls)


if __name__ == "__main__":
    import sys
    try:
        print(json.dumps(run(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "n46",
                             (int(sys.argv[4]), int(sys.argv[5])) if len(sys.argv) > 5 else (1440, 900)), indent=1)[:6000])
    finally:
        close()
