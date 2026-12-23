"""What a visitor's browser actually does with an outbound link.

plans/CREATOR_LINK_POLICY.md §4c, plans/WEBINAR_SALES.md §26.122. tests/test_outbound_links.py says what is
WRITTEN into a page. This opens a real rendered page in headless Chrome, presses the links, and watches
where the browser goes:

  - every name resolves to a local server (`--host-resolver-rules`), which records each request it receives
    with the Host it was sent to. A destination is "reached" when that server is asked for it, by a new tab
    the browser really opened. Nothing leaves the machine;
  - the page is served from that server under a tenant's address, the click beacon goes to it under the
    API's address, so what is COUNTED is observed the same way;
  - the page presses its own links in turn and marks the server between steps, so the order of arrivals is
    known: nothing may arrive between pressing a link that asks and pressing Continue.

The same walk is made on a shared platform address and on the tenant's own verified domain.
"""
import http.server
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from stripe_link.runtime import html as html_module
from stripe_link.runtime.html import render_page

CHROME = next((path for path in (
    os.environ.get("CHROME_BIN", ""), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    shutil.which("google-chrome") or "", shutil.which("chromium") or "", shutil.which("chromium-browser") or "",
) if path and pathlib.Path(path).exists()), "")

LONG_HOST = ".".join(["a-very-long-label-that-goes-on-and-on-for-as-long-as-a-label-may"[:60]] * 3) + ".example"

DRIVER = r"""
<script>
addEventListener("load", function () {
  var out = { steps: {} };
  var sleep = function (ms) { return new Promise(function (done) { setTimeout(done, ms); }); };
  var mark = function (name) { return fetch("/mark?" + name).then(function () { return sleep(60); }); };
  var settle = function () { return sleep(700); };
  var press = function (el) {
    el.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
    el.click();
  };
  var shown = function (cls) {
    var o = document.querySelector(".sl-notice-backdrop." + cls);
    return o && getComputedStyle(o).display !== "none" ? o : null;
  };
  var key = function (name, shift) {
    var e = new KeyboardEvent("keydown", { key: name, shiftKey: !!shift, bubbles: true, cancelable: true });
    document.dispatchEvent(e);
    return e.defaultPrevented;
  };
  var text = function (root, sel) { var el = root.querySelector(sel); return el ? el.textContent : null; };
  var by = function (sel) { return document.querySelector(sel); };
  var card = function (label) {
    return [].filter.call(document.querySelectorAll(".sl-link-card"), function (el) {
      return el.querySelector(".sl-catalog-title").getAttribute("title") === label;
    })[0];
  };
  var describe = function (el) {
    return { tag: el.tagName, href: el.getAttribute("href"), leave: el.getAttribute("data-sl-leave"),
             adult: el.getAttribute("data-sl-adult"), track: el.getAttribute("data-sl-link"),
             target: el.getAttribute("target"), rel: el.getAttribute("rel") };
  };
  var dialog = function (o) {
    var c = o.querySelector(".sl-notice-card"), r = c.getBoundingClientRect(), h = o.querySelector(".sl-leave-host");
    return { role: c.getAttribute("role"), modal: c.getAttribute("aria-modal"),
             named: (document.getElementById(c.getAttribute("aria-labelledby")) || {}).textContent || null,
             described: (document.getElementById(c.getAttribute("aria-describedby") || "") || {}).textContent || null,
             title: text(o, ".sl-notice-msg"), host: text(o, ".sl-leave-host"), note: text(o, ".sl-leave-note"),
             cancel: text(o, ".sl-notice-cancel"), ok: text(o, ".sl-notice-ok"),
             focus: document.activeElement && document.activeElement.className,
             inside: r.left >= 0 && r.right <= innerWidth + 1,
             hostFits: h ? h.scrollWidth <= h.clientWidth + 1 : null,
             hostChildren: h ? h.children.length : null };
  };
  var walk = async function () {
    out.own = document.body.getAttribute("data-test-own") === "1";
    out.leaveLinks = document.querySelectorAll("[data-sl-leave]").length;
    out.cards = {};
    [].forEach.call(document.querySelectorAll(".sl-link-card"), function (el) {
      out.cards[el.querySelector(".sl-catalog-title").getAttribute("title")] = describe(el);
    });
    out.ribbons = [].map.call(document.querySelectorAll(".sl-ribbon-cta"), describe);
    out.social = [].map.call(document.querySelectorAll(".sl-social-row > li > *"), describe);
    out.tip = describe(by(".sl-tip-jar-btn"));
    out.anchorsWithOddHref = [].filter.call(document.querySelectorAll("main a[href]"), function (a) {
      return !/^(https?:\/\/[a-z0-9.-]+(:\d+)?([\/?#]|$)|\/(?!\/)|#)/.test(a.getAttribute("href"));
    }).map(function (a) { return a.getAttribute("href"); });

    // A. A trusted card: straight there, counted when pressed.
    var trusted = card("Trusted");
    press(trusted.querySelector(".sl-catalog-title"));
    out.steps.A = { gate: !!shown("sl-leave-gate") || !!shown("sl-age-gate") };
    await settle(); await mark("A");

    // B. An unlisted card, pressed on its title: asked first. Go back.
    var unlisted = card("Unlisted");
    unlisted.focus();
    out.focusable = document.activeElement === unlisted;
    press(unlisted.querySelector(".sl-catalog-title"));
    var o = shown("sl-leave-gate");
    out.steps.B = { asked: !!o, age: !!shown("sl-age-gate") };
    if (o) {
      out.steps.B.dialog = dialog(o);
      o.querySelector(".sl-notice-cancel").click();
      out.steps.B.closed = !shown("sl-leave-gate");
      out.steps.B.focusBack = document.activeElement === unlisted;
    }
    await settle(); await mark("B");

    // C. Escape, and D. a press on the backdrop: both go back.
    press(unlisted); key("Escape");
    out.steps.C = { closed: !shown("sl-leave-gate"), focusBack: document.activeElement === unlisted };
    press(unlisted); shown("sl-leave-gate") && shown("sl-leave-gate").click();
    out.steps.D = { closed: !shown("sl-leave-gate"), focusBack: document.activeElement === unlisted };
    await settle(); await mark("D");

    // E. Tab stays inside the dialog; then Continue.
    press(unlisted);
    o = shown("sl-leave-gate");
    if (o) {
      var first = o.querySelector(".sl-notice-cancel"), last = o.querySelector(".sl-notice-ok");
      last.focus();
      var stopped = key("Tab");
      var wrapped = document.activeElement === first;
      var stoppedBack = key("Tab", true);
      var wrappedBack = document.activeElement === last;
      first.focus();
      var free = key("Tab");            // from the first button the browser's own Tab reaches the second
      document.body.focus(); unlisted.blur();
      var outside = by(".sl-catalog-title"); outside.tabIndex = -1; outside.focus();
      var pulled = key("Tab") && o.contains(document.activeElement);
      out.steps.E = { wrapped: stopped && wrapped, wrappedBack: stoppedBack && wrappedBack, free: !free, pulled: pulled };
      last.click();
      out.steps.E.closed = !shown("sl-leave-gate");
    }
    await settle(); await mark("E");

    // F. No picture, same behaviour.
    var bare = card("Unlisted bare");
    press(bare);
    o = shown("sl-leave-gate");
    out.steps.F = { asked: !!o, host: o && text(o, ".sl-leave-host") };
    o && o.querySelector(".sl-notice-ok").click();
    await settle(); await mark("F");

    // G. What is not a link is not one.
    ["Prohibited", "Script", "Backslash", "Userinfo", "Relative"].forEach(function (label) {
      var el = card(label); el.click();
      out.steps["G " + label] = { tag: el.tagName, gate: !!shown("sl-leave-gate") || !!shown("sl-age-gate"),
                                  links: el.querySelectorAll("a").length };
    });
    await settle(); await mark("G");

    // H. The adult warning, as it was: cancel, then continue.
    var adult = card("Adult");
    press(adult);
    out.steps.H = { age: !!shown("sl-age-gate"), leave: !!shown("sl-leave-gate") };
    shown("sl-age-gate") && shown("sl-age-gate").querySelector(".sl-notice-cancel").click();
    out.steps.H.closed = !shown("sl-age-gate");
    await settle(); await mark("H-cancel");
    press(adult);
    shown("sl-age-gate") && shown("sl-age-gate").querySelector(".sl-notice-ok").click();
    await settle(); await mark("H");

    // I. A link that needs BOTH answers. No listed host is both, so one is made for the purpose.
    var both = unlisted.cloneNode(true);
    both.setAttribute("href", unlisted.getAttribute("href").replace("unlisted.example", "both.example"));
    both.setAttribute("data-sl-leave", "both.example"); both.setAttribute("data-sl-adult", "1");
    both.setAttribute("data-sl-link", "bothbothbothboth");
    unlisted.parentNode.appendChild(both);
    press(both);
    out.steps.I = { first: !!shown("sl-leave-gate") && !shown("sl-age-gate") };
    shown("sl-leave-gate") && shown("sl-leave-gate").querySelector(".sl-notice-ok").click();
    out.steps.I.second = !shown("sl-leave-gate") && !!shown("sl-age-gate");
    await settle(); await mark("I-between");
    shown("sl-age-gate") && shown("sl-age-gate").querySelector(".sl-notice-cancel").click();
    out.steps.I.backFocus = document.activeElement === both;
    await settle(); await mark("I-cancel");
    press(both);
    shown("sl-leave-gate") && shown("sl-leave-gate").querySelector(".sl-notice-ok").click();
    shown("sl-age-gate") && shown("sl-age-gate").querySelector(".sl-notice-ok").click();
    await settle(); await mark("I");

    // J. The ribbon, the social row and the tip jar ask the same question.
    var ribbon = [].filter.call(document.querySelectorAll(".sl-ribbon-cta"), function (a) { return /ribbon\.example/.test(a.href); })[0];
    press(ribbon);
    o = shown("sl-leave-gate");
    out.steps.J = { ribbonAsked: !!o, ribbonHost: o && text(o, ".sl-leave-host") };
    o && o.querySelector(".sl-notice-cancel").click();
    await settle(); await mark("J-ribbon-cancel");
    press(ribbon); shown("sl-leave-gate") && shown("sl-leave-gate").querySelector(".sl-notice-ok").click();
    await settle(); await mark("J-ribbon");
    var social = [].filter.call(document.querySelectorAll("a.sl-social-glyph"), function (a) { return /social\.example/.test(a.href); })[0];
    press(social);
    o = shown("sl-leave-gate");
    out.steps.J.socialAsked = !!o; out.steps.J.socialHost = o && text(o, ".sl-leave-host");
    o && o.querySelector(".sl-notice-ok").click();
    await settle(); await mark("J-social");
    var tip = by("a.sl-tip-jar-btn");
    press(tip);
    o = shown("sl-leave-gate");
    out.steps.J.tipAsked = !!o; out.steps.J.tipHost = o && text(o, ".sl-leave-host");
    o && o.querySelector(".sl-notice-ok").click();
    await settle(); await mark("J-tip");

    // K. A very long host is shown whole, inside the card, and as text.
    var long = card("Long host");
    press(long);
    o = shown("sl-leave-gate");
    out.steps.K = o ? dialog(o) : null;
    o && o.querySelector(".sl-notice-cancel").click();
    await settle(); await mark("K");
  };
  walk().catch(function (error) { out.error = String(error && error.stack || error); }).then(function () {
    return fetch("/report", { method: "POST", body: JSON.stringify(out) });
  });
});
</script>
"""


class Recorder(http.server.BaseHTTPRequestHandler):
    pages = {}
    seen = []
    report = None
    done = threading.Event()

    def log_message(self, *args):
        pass

    def _answer(self, body=b"<!doctype html><title>ok</title>ok", kind="text/html; charset=utf-8"):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _note(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        type(self).seen.append({"host": host, "path": self.path, "method": self.command})
        return host

    def do_GET(self):
        self._note()
        page = type(self).pages.get(self.path)
        self._answer(page.encode("utf-8") if page else b"<!doctype html><title>ok</title>ok")

    def do_POST(self):
        self._note()
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path == "/report":
            type(self).report = json.loads(body.decode("utf-8"))
            type(self).done.set()
        self._answer(b"ok", "text/plain")


def page_document(port):
    def to(host, path):
        return f"http://{host}:{port}/dest/{path}"

    def item(label, url, **more):
        return {"url": url, "label": label, "description": "A line about it.", **more}

    return {"page_id": "page_links", "name": "Links", "status": "published", "sections": [
        {"id": "brand", "type": "brand_label", "text": "Acme"},
        {"id": "hero", "type": "hero", "headline": "Everything in one place"},
        {"id": "cards", "type": "link_cards", "items": [
            item("Trusted", to("github.com", "trusted"), image=f"http://cdn.example:{port}/img.png"),
            item("Unlisted", to("unlisted.example", "unlisted"), image=f"http://cdn.example:{port}/img.png"),
            {"url": to("bare.example", "bare"), "label": "Unlisted bare"},
            item("Ours", to("nora.jbay.uk", "ours")),
            item("Prohibited", to("paypal.me", "prohibited")),
            item("Adult", to("onlyfans.com", "adult")),
            item("Script", "javascript:fetch('/dest/script')"),
            item("Backslash", f"http://evil.example:{port}\\.github.com/dest/backslash"),
            item("Userinfo", f"http://github.com@evil.example:{port}/dest/userinfo"),
            item("Relative", f"//evil.example:{port}/dest/relative"),
            item("Long host", to(LONG_HOST, "long")),
        ]},
        {"id": "ribbon-a", "type": "page_ribbon", "headline": "A ribbon", "body": "Its body.",
         "cta": {"action": "redirect", "target": to("ribbon.example", "ribbon"), "label": "Go there"}},
        {"id": "ribbon-b", "type": "page_ribbon", "headline": "Another", "body": "Its body.",
         "cta": {"action": "redirect", "target": "javascript:fetch('/dest/ribbon-script')", "label": "Never"}},
        {"id": "social", "type": "social_links", "items": [
            {"url": to("instagram.com", "social-trusted")}, {"url": to("social.example", "social")},
            {"url": to("venmo.com", "social-prohibited")}]},
        {"id": "tips", "type": "tip_jar", "url": to("tips.example", "tip"), "label": "Leave a tip"},
        {"id": "legal", "type": "legal_footer"}]}


OWN_SITE = {"site_id": "site_1", "hosting": {"custom_domain": "shop.acme.example", "verification": {"verified": True}}}
_walks = {}


def walked(own):
    """One Chrome run per kind of domain; every test reads from it."""
    if own in _walks:
        return _walks[own]

    class Handler(Recorder):
        pages, seen, report, done = {}, [], None, threading.Event()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with mock.patch.dict(os.environ, {"PLATFORM_HOSTING_DOMAIN": "jbay.uk"}):
            markup = render_page(page_document(port), {}, {}, api_base_url=f"http://api.test:{port}",
                                 site=OWN_SITE if own else {"site_id": "site_1", "hosting": {}},
                                 kind="published")      # counting is the published artifact's alone
        html_module._RENDER_STATE["own_domain"] = False
        markup = markup.replace("<body", f'<body data-test-own="{1 if own else 0}"', 1).replace("</body>", DRIVER + "</body>")
        Handler.pages["/page.html"] = markup
        address = f"http://{'shop.acme.example' if own else 'acme.jbay.uk'}:{port}/page.html"
        with tempfile.TemporaryDirectory() as profile:
            chrome = subprocess.Popen(
                [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                 "--disable-popup-blocking", "--host-resolver-rules=MAP * 127.0.0.1",
                 f"--user-data-dir={profile}", "--window-size=1200,900", address],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                arrived = Handler.done.wait(90)
                time.sleep(0.5)
            finally:
                chrome.terminate()
                try:
                    chrome.wait(15)
                except subprocess.TimeoutExpired:
                    chrome.kill()
    finally:
        server.shutdown()
        server.server_close()
    if not arrived or Handler.report is None:
        raise AssertionError("the page never reported")
    if Handler.report.get("error"):
        raise AssertionError(Handler.report["error"])
    _walks[own] = {"out": Handler.report, "seen": list(Handler.seen), "markup": markup}
    return _walks[own]


def between(seen, after, before):
    """What the server was asked for between two marks: destinations reached, and clicks counted."""
    marks = {entry["path"].split("?", 1)[1]: index for index, entry in enumerate(seen) if entry["path"].startswith("/mark?")}
    start = marks[after] if after else -1
    window = seen[start + 1:marks[before]]
    reached = [(entry["host"], entry["path"]) for entry in window if entry["path"].startswith("/dest/")]
    counted = [parse_qs(urlsplit(entry["path"]).query).get("l", [""])[0] for entry in window
               if entry["host"] == "api.test" and entry["path"].startswith("/t/view") and "l=" in entry["path"]]
    return reached, counted


@unittest.skipUnless(CHROME, "needs Chrome")
class OnASharedPlatformAddressTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.walk = walked(False)
        cls.out, cls.seen = cls.walk["out"], cls.walk["seen"]

    def track(self, label):
        return self.out["cards"][label]["track"]

    def test_the_page_was_served_as_a_platform_address(self):
        self.assertFalse(self.out["own"])
        self.assertEqual(self.seen[0]["host"], "acme.jbay.uk")

    def test_a_trusted_destination_opens_directly_and_is_counted(self):
        self.assertFalse(self.out["steps"]["A"]["gate"])
        reached, counted = between(self.seen, None, "A")
        self.assertEqual(reached, [("github.com", "/dest/trusted")])
        self.assertEqual(counted, [self.track("Trusted")])

    def test_an_unlisted_destination_asks_first(self):
        step = self.out["steps"]["B"]
        self.assertTrue(step["asked"])
        self.assertFalse(step["age"])
        self.assertEqual(step["dialog"]["title"], "You\u2019re leaving this site.".replace("\u2019", "'"))
        self.assertEqual(step["dialog"]["host"], "unlisted.example")
        self.assertEqual(step["dialog"]["note"], "This website is not operated or endorsed by Junior Bay.")
        self.assertEqual((step["dialog"]["cancel"], step["dialog"]["ok"]), ("Go back", "Continue to website"))

    def test_the_dialog_is_one_a_screen_reader_can_announce(self):
        dialog = self.out["steps"]["B"]["dialog"]
        self.assertEqual((dialog["role"], dialog["modal"]), ("dialog", "true"))
        self.assertEqual(dialog["named"], "You're leaving this site.")
        self.assertEqual(dialog["described"], "This website is not operated or endorsed by Junior Bay.")
        self.assertIn("sl-notice-ok", dialog["focus"])       # focus moved into it
        self.assertTrue(dialog["inside"])

    def test_going_back_reaches_nothing_counts_nothing_and_returns_to_the_link(self):
        step = self.out["steps"]["B"]
        self.assertTrue(step["closed"])
        self.assertTrue(step["focusBack"])
        self.assertEqual(between(self.seen, "A", "B"), ([], []))

    def test_escape_and_the_backdrop_go_back_too(self):
        for name in ("C", "D"):
            self.assertEqual(self.out["steps"][name], {"closed": True, "focusBack": True}, name)
        self.assertEqual(between(self.seen, "B", "D"), ([], []))

    def test_tab_stays_inside_the_dialog(self):
        step = self.out["steps"]["E"]
        self.assertTrue(step["wrapped"])         # Tab on the last button goes to the first
        self.assertTrue(step["wrappedBack"])     # Shift+Tab on the first goes to the last
        self.assertTrue(step["free"])            # between them the browser's own Tab is left alone
        self.assertTrue(step["pulled"])          # focus that has left the dialog is brought back

    def test_continue_reaches_the_destination_once_and_counts_it_once(self):
        self.assertTrue(self.out["steps"]["E"]["closed"])
        reached, counted = between(self.seen, "D", "E")
        self.assertEqual(reached, [("unlisted.example", "/dest/unlisted")])
        self.assertEqual(counted, [self.track("Unlisted")])

    def test_a_card_with_no_picture_behaves_the_same(self):
        self.assertEqual(self.out["steps"]["F"], {"asked": True, "host": "bare.example"})
        reached, counted = between(self.seen, "E", "F")
        self.assertEqual(reached, [("bare.example", "/dest/bare")])
        self.assertEqual(counted, [self.track("Unlisted bare")])

    def test_the_whole_card_is_the_link(self):
        """Pressed on its title, not on the anchor: steps A and B both went through the card's own link."""
        for label in ("Trusted", "Unlisted", "Unlisted bare", "Ours", "Adult", "Long host"):
            self.assertEqual(self.out["cards"][label]["tag"], "A", label)
        self.assertTrue(self.out["focusable"])

    def test_what_is_not_permitted_or_not_an_address_is_not_a_link(self):
        for label in ("Prohibited", "Script", "Backslash", "Userinfo", "Relative"):
            with self.subTest(label=label):
                self.assertEqual(self.out["steps"]["G " + label], {"tag": "DIV", "gate": False, "links": 0})
                self.assertIsNone(self.out["cards"][label]["href"])
        self.assertEqual(between(self.seen, "F", "G"), ([], []))

    def test_nothing_unsafe_was_ever_reached_by_any_route(self):
        reached = {(entry["host"], entry["path"]) for entry in self.seen if entry["path"].startswith("/dest/")}
        for host, path in reached:
            self.assertNotEqual(host, "evil.example", path)
            self.assertNotIn(path, ("/dest/script", "/dest/ribbon-script", "/dest/backslash", "/dest/userinfo",
                                    "/dest/relative", "/dest/prohibited", "/dest/social-prohibited"))
        self.assertEqual(self.out["anchorsWithOddHref"], [])

    def test_our_own_address_opens_directly(self):
        card = self.out["cards"]["Ours"]
        self.assertIsNone(card["leave"])
        self.assertTrue(card["href"].startswith("http://nora.jbay.uk:"))

    def test_the_adult_warning_is_unchanged_and_is_not_the_leaving_question(self):
        self.assertEqual(self.out["steps"]["H"], {"age": True, "leave": False, "closed": True})
        self.assertEqual(between(self.seen, "G", "H-cancel"), ([], []))
        reached, counted = between(self.seen, "H-cancel", "H")
        self.assertEqual(reached, [("onlyfans.com", "/dest/adult")])
        self.assertEqual(counted, [self.track("Adult")])

    def test_a_link_that_needs_both_answers_is_asked_both_in_turn(self):
        step = self.out["steps"]["I"]
        self.assertTrue(step["first"])       # leaving first, alone
        self.assertTrue(step["second"])      # then the adult warning, alone
        self.assertEqual(between(self.seen, "H", "I-between"), ([], []))     # one yes is not enough
        self.assertTrue(step["backFocus"])
        self.assertEqual(between(self.seen, "I-between", "I-cancel"), ([], []))
        reached, counted = between(self.seen, "I-cancel", "I")
        self.assertEqual(reached, [("both.example", "/dest/unlisted")])
        self.assertEqual(counted, ["bothbothbothboth"])

    def test_the_ribbon_asks_the_same_question_and_is_still_not_counted(self):
        step = self.out["steps"]["J"]
        self.assertEqual((step["ribbonAsked"], step["ribbonHost"]), (True, "ribbon.example"))
        self.assertEqual(between(self.seen, "I", "J-ribbon-cancel"), ([], []))
        self.assertEqual(between(self.seen, "J-ribbon-cancel", "J-ribbon"), ([("ribbon.example", "/dest/ribbon")], []))
        self.assertEqual(len(self.out["ribbons"]), 1)        # the ribbon whose link is not an address has no button
        self.assertIsNone(self.out["ribbons"][0]["track"])

    def test_the_social_row_and_the_tip_jar_ask_it_too(self):
        step = self.out["steps"]["J"]
        self.assertEqual((step["socialAsked"], step["socialHost"]), (True, "social.example"))
        self.assertEqual((step["tipAsked"], step["tipHost"]), (True, "tips.example"))
        reached, counted = between(self.seen, "J-ribbon", "J-social")
        self.assertEqual(reached, [("social.example", "/dest/social")])
        self.assertEqual(len(counted), 1)
        reached, counted = between(self.seen, "J-social", "J-tip")
        self.assertEqual(reached, [("tips.example", "/dest/tip")])
        self.assertEqual(counted, [self.out["tip"]["track"]])
        social = {entry["href"] and urlsplit(entry["href"]).hostname: entry for entry in self.out["social"]}
        self.assertIsNone(social["instagram.com"]["leave"])
        self.assertEqual(social["social.example"]["leave"], "social.example")
        self.assertIn(None, social)                           # the payment handle: shown, not linked
        self.assertEqual(social[None]["tag"], "SPAN")

    def test_a_very_long_host_is_shown_whole_inside_the_card_as_text(self):
        step = self.out["steps"]["K"]
        self.assertEqual(step["host"], LONG_HOST)
        self.assertTrue(step["inside"])
        self.assertTrue(step["hostFits"])
        self.assertEqual(step["hostChildren"], 0)

    def test_every_link_still_opens_in_a_new_tab_that_cannot_reach_back(self):
        for label in ("Trusted", "Unlisted", "Ours", "Adult"):
            card = self.out["cards"][label]
            self.assertEqual((card["target"], card["rel"]), ("_blank", "nofollow ugc noopener"), label)
        self.assertEqual((self.out["ribbons"][0]["target"], self.out["ribbons"][0]["rel"]), ("_blank", "noopener"))
        self.assertIn("window.open(href, '_blank', 'noopener')", self.walk["markup"])

    def test_the_page_itself_went_nowhere(self):
        pages = [entry for entry in self.seen if entry["path"] == "/page.html"]
        self.assertEqual(len(pages), 1)


@unittest.skipUnless(CHROME, "needs Chrome")
class OnTheTenantsOwnVerifiedDomainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.walk = walked(True)
        cls.out, cls.seen = cls.walk["out"], cls.walk["seen"]

    def test_the_page_was_served_as_the_tenants_own(self):
        self.assertTrue(self.out["own"])
        self.assertEqual(self.seen[0]["host"], "shop.acme.example")

    def test_nothing_on_the_page_asks_about_leaving(self):
        self.assertEqual(self.out["leaveLinks"], 0)
        for name in ("B", "F"):
            self.assertFalse(self.out["steps"][name]["asked"], name)
        step = self.out["steps"]["J"]
        self.assertEqual((step["ribbonAsked"], step["socialAsked"], step["tipAsked"]), (False, False, False))

    def test_an_unlisted_destination_opens_directly_and_is_counted(self):
        reached, counted = between(self.seen, "A", "B")
        self.assertEqual(reached, [("unlisted.example", "/dest/unlisted")])
        self.assertEqual(counted, [self.out["cards"]["Unlisted"]["track"]])

    def test_a_payment_handle_is_a_link_here_as_it_always_was(self):
        card = self.out["cards"]["Prohibited"]
        self.assertEqual(card["tag"], "A")
        self.assertTrue(card["href"].startswith("http://paypal.me:"))

    def test_what_is_not_an_address_is_still_not_a_link(self):
        """The reported defect: here, whatever was typed used to go into the href."""
        for label in ("Script", "Backslash", "Userinfo", "Relative"):
            with self.subTest(label=label):
                self.assertEqual(self.out["steps"]["G " + label], {"tag": "DIV", "gate": False, "links": 0})
        self.assertEqual(self.out["anchorsWithOddHref"], [])
        self.assertEqual(len(self.out["ribbons"]), 1)
        reached = {(entry["host"], entry["path"]) for entry in self.seen if entry["path"].startswith("/dest/")}
        for host, path in reached:
            self.assertNotEqual(host, "evil.example", path)
            self.assertNotIn(path, ("/dest/script", "/dest/ribbon-script", "/dest/backslash", "/dest/userinfo", "/dest/relative"))

    def test_the_adult_warning_still_asks(self):
        self.assertEqual(self.out["steps"]["H"], {"age": True, "leave": False, "closed": True})
        self.assertEqual(between(self.seen, "G", "H-cancel"), ([], []))
        self.assertEqual(between(self.seen, "H-cancel", "H")[0], [("onlyfans.com", "/dest/adult")])

    def test_the_ribbon_the_social_row_and_the_tip_jar_open_directly(self):
        self.assertEqual(between(self.seen, "I", "J-ribbon-cancel")[0], [("ribbon.example", "/dest/ribbon")])
        self.assertEqual(between(self.seen, "J-ribbon", "J-social")[0], [("social.example", "/dest/social")])
        self.assertEqual(between(self.seen, "J-social", "J-tip")[0], [("tips.example", "/dest/tip")])


if __name__ == "__main__":
    unittest.main()
