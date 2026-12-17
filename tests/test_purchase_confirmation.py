"""Back from paying: a confirmation of its own (plans/WEBINAR_SALES.md §17.11).

A registrant who bought from the webinar room was sent back to the page's own address with one word on
it, and what they saw was the public registration page with a sentence at the top -- the form they had
already filled in, under a thank-you for something else (DEV, 2026-12-15).

What these tests hold:

* **The buyer is shown what they bought and what they paid**, from the order, worded by the same model
  the receipt email is built from -- so the page and the email cannot disagree, and it says "Total paid".
* **Nothing is confirmed that the order does not show.** The order is written by a webhook a moment
  after Stripe sends the buyer back; until then the page says it is confirming, and asks again.
* **The returning tab is not a second room.** It was opened from the room and inherits its session
  storage; it must not start a second player or send a second set of watch beacons.
* **"View your order" is one order, for a day.** The Checkout Session id proves "the person who just
  paid"; it mints the same single-order token the emailed link carries, and stops doing so after a day.
* **The registrant's credential is never part of it.**
"""
import json
import time
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import handlers.purchase_manage as pm
from handlers import upsell
from stripe_link.domain.receipts import confirmation_summary
from stripe_link.runtime import html, webinar_room
from tests.fakes import FakeDocumentRepository

NODE = shutil.which("node")
PAID_AT = 1_800_000_000
SESSION = "cs_test_a1"


def _order(**overrides):
    order = {
        "tenant_id": "t1", "order_id": f"order_{SESSION}", "session_id": SESSION, "payment_status": "paid",
        "status": "paid", "amount_total": 145, "currency": "usd", "created_at": str(PAID_AT - 60),
        "paid_at": PAID_AT, "customer": {"email": "buyer@example.com"},
        "product": {"product_id": "prod_1", "name": "Digital Marketing 101"},
        "line_items": [{"name": "1 × Digital Marketing 101", "quantity": 1, "amount_subtotal": 145}],
    }
    order.update(overrides)
    return order


class WhatTheBuyerIsShownTests(unittest.TestCase):
    def test_the_product_its_quantity_and_the_total_paid(self):
        summary = confirmation_summary(_order())
        self.assertEqual(summary["lines"], [{"name": "Digital Marketing 101", "quantity": 1, "amount": 145}])
        self.assertEqual((summary["total_paid"], summary["currency"]), (145, "usd"))
        self.assertEqual(summary["charges"], [])
        self.assertFalse(summary["refunded"])
        self.assertTrue(summary["reference"])
        self.assertLess(len(summary["reference"]), 20, "the short reference, as on the receipt")

    def test_tax_and_shipping_are_shown_when_they_were_charged(self):
        summary = confirmation_summary(_order(amount_total=745, tax_amount=100, shipping_amount=500))
        self.assertEqual(summary["charges"], [{"label": "Shipping", "amount": 500},
                                              {"label": "Tax", "amount": 100}])
        self.assertEqual(summary["total_paid"], 745)

    def test_an_order_that_is_not_there_or_not_paid_confirms_nothing(self):
        self.assertEqual(confirmation_summary(None), {})
        self.assertEqual(confirmation_summary({}), {})
        for status in ("unpaid", "open", "processing", ""):
            self.assertEqual(confirmation_summary(_order(payment_status=status, status=status)), {}, status)

    def test_a_refunded_order_says_so(self):
        self.assertTrue(confirmation_summary(_order(payment_status="refunded"))["refunded"])
        self.assertFalse(confirmation_summary(_order(payment_status="partially_refunded"))["refunded"])

    def test_nothing_about_the_buyer_is_in_it(self):
        self.assertNotIn("buyer@example.com", json.dumps(confirmation_summary(_order())))


class _NoStripe:
    def get(self, *args, **kwargs):
        raise AssertionError("the confirmation is read from the order; Stripe is not asked")


class TheSessionEndpointAnswersItTests(unittest.TestCase):
    def _ask(self, orders, session_id=SESSION):
        event = {"httpMethod": "GET", "queryStringParameters": {
            "view": "purchase", "clientID": "t1", "session_id": session_id}}
        with patch.dict(os.environ, {"ORDERS_TABLE": "jb-orders-test",
                                     "PUBLIC_API_BASE_URL": "https://api.example"}, clear=False), \
                patch.object(upsell, "orders_repository", lambda mode: orders), \
                patch.object(upsell, "products_repository", lambda mode: FakeDocumentRepository("product_id")):
            response = upsell.get_upsell_session(event, stripe_repo=_NoStripe(), secret_cipher=None, opener=None)
        self.assertEqual(response["statusCode"], 200)
        return json.loads(response["body"])

    def _orders(self, *orders):
        repo = FakeDocumentRepository("order_id")
        for order in orders:
            repo.put(order)
        return repo

    def test_a_paid_order_is_summarised_with_where_to_see_it(self):
        answer = self._ask(self._orders(_order()))
        self.assertEqual(answer["purchase"]["total_paid"], 145)
        link = urlparse(answer["purchase"]["order_url"])
        self.assertEqual(link.path, "/purchase/manage")
        self.assertEqual(parse_qs(link.query), {"tenant": ["t1"], "session": [SESSION]})
        self.assertEqual(set(answer), {"purchase", "download"})

    def test_before_the_order_is_written_the_answer_is_empty_not_an_error(self):
        self.assertEqual(self._ask(self._orders())["purchase"], {})

    def test_it_carries_no_customer_details(self):
        self.assertNotIn("buyer@example.com", json.dumps(self._ask(self._orders(_order()))))


class _Orders:
    def __init__(self, *orders):
        self.orders = {order["order_id"]: order for order in orders}

    def get(self, tenant_id, order_id):
        order = self.orders.get(order_id)
        return order if order and order["tenant_id"] == tenant_id else None

    def list_for_tenant(self, tenant_id):
        raise AssertionError("one order by its key; the tenant's orders are never listed for this")


class _Tokens:
    def __init__(self):
        self.rows = {}

    def put(self, document):
        self.rows[document["token"]] = document

    def find_by_id(self, token):
        return self.rows.get(token)


class ViewYourOrderTests(unittest.TestCase):
    def setUp(self):
        self.tokens = _Tokens()
        self._business = pm._business_name
        pm._business_name = lambda tenant_id, **_kw: "Delight Finds"

    def tearDown(self):
        pm._business_name = self._business

    def _open(self, order, *, now=PAID_AT + 300, tenant="t1", session=SESSION):
        with patch.dict(os.environ, {"PUBLIC_API_BASE_URL": "https://api.example"}, clear=False):
            return pm.handler({"httpMethod": "GET", "queryStringParameters": {"tenant": tenant, "session": session}},
                              None, orders_repo=_Orders(*([order] if order else [])), tokens_repo=self.tokens,
                              now_fn=lambda: now)

    def test_someone_who_just_paid_is_taken_to_that_one_order(self):
        response = self._open(_order())
        self.assertEqual(response["statusCode"], 303)
        link = urlparse(response["headers"]["Location"])
        self.assertEqual(link.path, "/purchase/manage")
        token = parse_qs(link.query)["t"][0]
        self.assertEqual(self.tokens.rows[token]["order_id"], f"order_{SESSION}")
        self.assertEqual(self.tokens.rows[token]["stripe_mode"], "test")
        self.assertNotIn(SESSION, response["headers"]["Location"])
        self.assertEqual(parse_qs(link.query)["view"], ["receipt"])

    def _follow(self, order, *, view=True):
        token = parse_qs(urlparse(self._open(order)["headers"]["Location"]).query)["t"][0]
        params = {"t": token, **({"view": "receipt"} if view else {})}
        context = pm._receipt_context
        pm._receipt_context = lambda tenant_id, **_kw: {
            "business_name": "Delight Finds", "support_email": "help@delight.example", "timezone": "UTC"}
        try:
            with patch.dict(os.environ, {"PUBLIC_API_BASE_URL": "https://api.example"}, clear=False):
                return token, pm.handler({"httpMethod": "GET", "queryStringParameters": params}, None,
                                         orders_repo=_Orders(order), tokens_repo=self.tokens,
                                         now_fn=lambda: PAID_AT + 300)
        finally:
            pm._receipt_context = context

    def test_view_your_order_is_a_receipt_not_a_refund_form(self):
        """Someone who has just paid was shown "Ask for a refund / What went wrong?" (DEV, 2026-12-15)."""
        token, response = self._follow(_order())
        body = response["body"]
        self.assertEqual(response["statusCode"], 200)
        for said in ("Your receipt from Delight Finds", "Thanks for your purchase.", "Total paid", "Reference:"):
            self.assertIn(said, body)
        for unsaid in ("refund", "Refund", "What went wrong", "<form", "<textarea", "Manage a purchase"):
            self.assertNotIn(unsaid, body)

    def test_it_is_the_receipt_the_email_carries(self):
        """Same model, same renderer: every row of the emailed receipt's table is on the page."""
        from stripe_link.domain.receipting.model import order_snapshot
        from stripe_link.domain.receipts import snapshot_receipt_content

        order = _order()
        emailed = snapshot_receipt_content({"snapshot": order_snapshot(order, now=PAID_AT)},
                                           business_name="Delight Finds", timezone_name="UTC")["html"]
        _token, response = self._follow(order)
        tables = lambda html: html.split("</h1>", 1)[1].split("<table", 1)[1].split("Payment</", 1)[0]
        self.assertEqual(tables(response["body"]), tables(emailed))

    def test_it_greets_nobody_by_name_and_is_not_an_email(self):
        order = _order()
        order["customer"] = {"name": "Jane Buyer", "email": "jane@example.com"}
        _token, response = self._follow(order)
        for unsaid in ("Jane", "jane@example.com", "reply to this email"):
            self.assertNotIn(unsaid, response["body"])
        self.assertIn("Questions? Contact Delight Finds at help@delight.example.", response["body"])

    def test_asking_for_help_is_one_link_away_and_only_there(self):
        token, response = self._follow(_order())
        self.assertIn(f'href="https://api.example/purchase/manage?t={token}"', response["body"])
        self.assertIn("Need help with this order?", response["body"])
        _token, asked = self._follow(_order(), view=False)
        self.assertIn("Send refund request", asked["body"])

    def test_a_refunded_order_says_so_on_its_receipt(self):
        _token, response = self._follow(_order(payment_status="refunded", status="refunded"))
        self.assertIn("This order has been refunded.", response["body"])

    def test_a_receipt_link_with_a_bad_token_opens_nothing(self):
        with patch.dict(os.environ, {"PUBLIC_API_BASE_URL": "https://api.example"}, clear=False):
            response = pm.handler({"httpMethod": "GET", "queryStringParameters": {"t": "nope", "view": "receipt"}},
                                  None, orders_repo=_Orders(), tokens_repo=self.tokens)
        self.assertEqual(response["statusCode"], 404)

    def test_a_day_later_the_way_in_is_the_emailed_link(self):
        response = self._open(_order(), now=PAID_AT + pm.SESSION_LINK_SECONDS + 1)
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(self.tokens.rows, {})
        self.assertIn('name="contact"', response["body"])

    def test_nothing_is_minted_for_an_order_that_is_unpaid_missing_or_someone_elses(self):
        for response in (self._open(_order(payment_status="unpaid", status="unpaid")),
                         self._open(None),
                         self._open(_order(), tenant="t2"),
                         self._open(_order(), session="order_1")):
            self.assertEqual(response["statusCode"], 200)
        self.assertEqual(self.tokens.rows, {})

    def test_a_stranger_and_a_miss_are_answered_alike(self):
        with patch.dict(os.environ, {"PUBLIC_API_BASE_URL": "https://api.example"}, clear=False):
            bare = pm.handler({"httpMethod": "GET", "queryStringParameters": {"tenant": "t1"}}, None)
        self.assertEqual(self._open(None)["body"], bare["body"])


# A DOM just large enough to run the confirmation and read what it built.
_HARNESS = r"""
const made = [];
const node = (tag) => {
  const n = { tag, className: '', textContent: '', hidden: false, kids: [], attrs: {}, href: '',
    append(...items) { items.forEach((item) => n.kids.push(item)); },
    after(item) { root.kids.push(item); }, prepend(item) { root.kids.unshift(item); },
    setAttribute(key, value) { n.attrs[key] = value; },
    querySelector() { return brand; },
    get childElementCount() { return n.kids.length; } };
  made.push(n);
  return n;
};
const brand = node('p'); const root = node('main'); root.querySelector = () => brand;
const classes = new Set();
const document = { createElement: node, querySelector: () => root,
  documentElement: { classList: { add: (name) => classes.add(name) } } };
const window = { location: { pathname: '/published/abc' }, scrollTo() {} };
const asked = [];
let answers = SCENARIO.answers.slice();
const fetch = (url) => { asked.push(url); const next = answers.length > 1 ? answers.shift() : answers[0];
  return Promise.resolve({ json: () => Promise.resolve(next) }); };
const setTimeout = (fn) => Promise.resolve().then(fn);
const regParams = new URLSearchParams(SCENARIO.query);
const purchaseWord = regParams.get('purchase');
const purchaseTab = true;
const regTenant = 't1';
const regKept = SCENARIO.kept;
const eventCta = { dataset: { purchaseSummaryUrl: 'https://api.example/upsell/session', eventSessions: JSON.stringify(SCENARIO.sessions) } };
(async () => {
BODY
  for (let i = 0; i < 200; i += 1) await Promise.resolve();
  const text = (n) => [n.textContent, n.innerHTML ? '<svg>' : ''].concat(n.kids.map(text)).join('|');
  const shown = (n) => n.hidden ? '' : [n.textContent].concat(n.kids.map(shown)).join('|');
  const box = root.kids.find((kid) => kid.className === 'sl-purchase-confirm');
  console.log(JSON.stringify({ shown: shown(box), asked, classes: [...classes],
    links: made.filter((n) => n.tag === 'a').map((n) => ({ text: n.textContent, href: n.href, target: n.target || '' })) }));
})();
"""

_PAID = {"purchase": {"reference": "A1B2C3", "total_paid": 145, "currency": "usd", "charges": [],
                      "refunded": False,
                      "lines": [{"name": "Digital Marketing 101", "quantity": 1, "amount": 145}],
                      "order_url": "https://api.example/purchase/manage?tenant=t1&session=cs_test_a1"},
         "download": {"url": "https://api.example/download?x=1", "filename": "guide.pdf"}}


@unittest.skipIf(NODE is None, "node is not installed; cannot run the emitted JavaScript")
class TheConfirmationStateTests(unittest.TestCase):
    # THEIR session, placed against the real clock: the confirmation reads the device's.
    @staticmethod
    def _session(state):
        now = int(time.time())
        start, replay = {"upcoming": (now + 3600, 0), "running": (now - 60, 0),
                         "replay": (now - 7200, now + 3600), "over": (now - 7200, now - 60)}[state]
        return [{"id": "occ_1", "start": start, "end": start + 600, "replay_until": replay},
                {"id": "occ_next", "start": now + 86400, "end": now + 87000, "replay_until": 0}]

    def _run(self, query, answers=(_PAID,), kept=None, state="running", sessions=None):
        kept = {"o": "occ_1", **(kept or {})}
        scenario = json.dumps({"query": query, "answers": list(answers), "kept": kept,
                               "sessions": self._session(state) if sessions is None else sessions})
        source = _HARNESS.replace("SCENARIO", f"({scenario})").replace(
            "BODY", "\n".join(webinar_room.PURCHASE_RETURN_SCRIPT_LINES))
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as handle:
            handle.write(source)
            path = handle.name
        try:
            result = subprocess.run([NODE, path], capture_output=True, text=True)
        finally:
            Path(path).unlink(missing_ok=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_a_purchase_from_the_room_is_confirmed_and_the_buyer_is_sent_back_to_their_tab(self):
        page = self._run("purchase=done&via=room&session_id=cs_test_a1")
        for words in ("Thank you for your purchase!",
                      "Your payment was successful. Your purchase details are on their way to your email.",
                      "Order summary", "Digital Marketing 101", "Quantity: 1", "$1.45", "Total paid",
                      "Order A1B2C3", "View your order", "Download guide.pdf", "Your webinar is still open.",
                      "Return to your original browser tab to continue watching the presentation. "
                      "You may safely close this tab."):
            self.assertIn(words, page["shown"])
        self.assertEqual(page["classes"], ["sl-purchase"])
        self.assertEqual(page["asked"], ["https://api.example/upsell/session?view=purchase&clientID=t1"
                                         "&session_id=cs_test_a1"])
        view = next(link for link in page["links"] if link["text"] == "View your order")
        self.assertEqual((view["href"], view["target"]), (_PAID["purchase"]["order_url"], "_blank"))

    def test_it_waits_for_the_order_instead_of_confirming_what_it_cannot_see(self):
        page = self._run("purchase=done&via=room&session_id=cs_test_a1", answers=({"purchase": {}}, {}, _PAID))
        self.assertEqual(len(page["asked"]), 3)
        self.assertIn("Total paid", page["shown"])

    def test_an_order_that_never_arrives_is_not_called_paid(self):
        page = self._run("purchase=done&via=room&session_id=cs_test_a1", answers=({"purchase": {}},))
        self.assertEqual(len(page["asked"]), 30)
        self.assertIn("Your order is being confirmed. Your purchase details will arrive by email.", page["shown"])
        self.assertNotIn("Your payment was successful", page["shown"])
        self.assertNotIn("Total paid", page["shown"])
        self.assertNotIn("View your order", page["shown"])

    def test_a_refunded_order_is_not_called_paid_and_offers_no_file(self):
        refunded = json.loads(json.dumps(_PAID))
        refunded["purchase"]["refunded"] = True
        page = self._run("purchase=done&via=room&session_id=cs_test_a1", answers=(refunded,))
        self.assertIn("This order has been refunded.", page["shown"])
        self.assertNotIn("Your payment was successful", page["shown"])
        self.assertNotIn("Download", page["shown"])

    def test_a_cancelled_checkout_says_nothing_was_taken_and_asks_nothing(self):
        page = self._run("purchase=cancelled&via=room")
        self.assertIn("No payment was taken.", page["shown"])
        self.assertIn("Your webinar is still open.", page["shown"])
        self.assertNotIn("Thank you", page["shown"])
        self.assertEqual(page["asked"], [])

    def test_bought_right_after_registering_the_way_on_is_their_session(self):
        page = self._run("purchase=done&via=page&session_id=cs_test_a1", kept={"r": "lead_1", "k": "tok"}, state="upcoming")
        self.assertIn("Your webinar seat is reserved.", page["shown"])
        self.assertNotIn("original browser tab", page["shown"])
        on = next(link for link in page["links"] if link["text"] == "Go to your session")
        self.assertEqual(on["href"], "/published/abc", "the page's own address, with no credential on it")

    def test_without_a_kept_link_they_are_pointed_at_their_email(self):
        page = self._run("purchase=done&via=page&session_id=cs_test_a1", state="upcoming")
        self.assertIn("The link to join is in your confirmation email.", page["shown"])
        self.assertNotIn("Go to your session", page["shown"])

    # WHAT IS SAID ABOUT THE WEBINAR FOLLOWS THE SESSION, not the button (plans/WEBINAR_SALES.md §24.8).
    WORDS = {"upcoming": "Your webinar seat is reserved.", "running": "Your webinar is still open.",
             "replay": "Your webinar has ended. You can watch the replay.", "over": "Thank you for your purchase. This webinar session has ended."}

    def test_each_state_of_their_session_has_its_own_sentence_and_only_that_one(self):
        for via in ("room", "page"):
            for state, words in self.WORDS.items():
                with self.subTest(via=via, state=state):
                    page = self._run(f"purchase=done&via={via}&session_id=cs_test_a1", state=state,
                                     kept={"r": "lead_1", "k": "tok"})
                    self.assertIn(words, page["shown"])
                    for other in set(self.WORDS.values()) - {words}:
                        self.assertNotIn(other, page["shown"])

    def test_a_checkout_they_left_is_not_thanked_for_a_purchase(self):
        page = self._run("purchase=cancelled&via=room", state="over")
        self.assertIn("No payment was taken.", page["shown"])
        self.assertIn("This webinar session has ended.", page["shown"])
        self.assertNotIn("Thank you", page["shown"])

    def test_the_way_on_matches_the_state(self):
        kept = {"r": "lead_1", "k": "tok"}
        room = lambda state: self._run("purchase=done&via=room&session_id=cs_test_a1", state=state, kept=kept)["shown"]
        tab = lambda state: self._run("purchase=done&via=page&session_id=cs_test_a1", state=state, kept=kept)
        self.assertIn("Return to your original browser tab to watch the replay.", room("replay"))
        self.assertIn("The link to the replay is also in your confirmation email.", tab("replay")["shown"])
        self.assertIn("Go to your session", tab("replay")["shown"])
        # Over, with no replay: nothing to go back to, so nothing points there.
        self.assertNotIn("original browser tab", room("over"))
        self.assertNotIn("Go to your session", tab("over")["shown"])
        self.assertNotIn("confirmation email", tab("over")["shown"])

    def test_it_is_their_session_that_is_read_not_the_next_one_on_the_page(self):
        page = self._run("purchase=done&via=room&session_id=cs_test_a1", state="over")
        self.assertNotIn("seat is reserved", page["shown"])

    def test_a_session_the_page_no_longer_carries_gets_no_guess(self):
        page = self._run("purchase=done&via=room&session_id=cs_test_a1", kept={"o": "occ_gone"})
        self.assertIn("Thank you for your purchase!", page["shown"])
        for words in self.WORDS.values():
            self.assertNotIn(words, page["shown"])

    def test_a_tab_that_names_no_session_reads_the_page_as_the_room_would(self):
        page = self._run("purchase=done&via=room&session_id=cs_test_a1", kept={"o": ""}, state="running")
        self.assertIn("Your webinar is still open.", page["shown"])


class TheReturningTabTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = Path(html.__file__).read_text(encoding="utf-8")
        cls.script = "\n".join(webinar_room.PURCHASE_RETURN_SCRIPT_LINES)

    def test_it_is_not_a_second_room(self):
        """Opened from the room, it inherits the room's session storage. Deciding it is a purchase tab
        has to come first, and has to switch the registrant off."""
        decided = self.source.index("const purchaseTab = Boolean(")
        known = self.source.index("const knownRegistrant = Boolean(regId && regKey && regTenant && regBeacon) && !purchaseTab;")
        self.assertLess(decided, known)

    def test_the_registration_page_is_hidden_before_it_paints(self):
        self.assertIn("purchase=(done|cancelled)", html.WATCH_GATE_SCRIPT)
        self.assertIn("sl-purchase", html.WATCH_GATE_SCRIPT)
        self.assertIn("html.sl-purchase main>:not(.sl-brand-label):not(.sl-purchase-confirm):not(.sl-legal){display:none}",
                      "\n".join(webinar_room.ROOM_CSS))

    def test_the_page_says_where_the_summary_is_read(self):
        markup = html._wrap_event_states("FORM", {"sessions": []}, page={"tenant_id": "t1"},
                                         api_base_url="https://api.example/")
        self.assertIn('data-purchase-summary-url="https://api.example/upsell/session"', markup)

    def test_the_old_sentence_over_the_registration_page_is_gone(self):
        self.assertNotIn("sl-purchase-note", self.source)
        self.assertNotIn("sl-purchase-note", "\n".join(webinar_room.ROOM_CSS))

    def test_the_credential_is_not_read_or_sent_by_it(self):
        for name in ("regKey", "regId", "attend_token", "regKept.k +", "regKept.r +"):
            self.assertNotIn(name, self.script)

    def test_it_never_uses_a_merchant_word(self):
        for word in ("upsell/session",):
            self.assertNotIn(word, self.script, "the address comes from the page, not the script")
        for word in ("upsell", "downsell", "order bump", "funnel", "postage"):
            self.assertNotIn(word, self.script.lower())


if __name__ == "__main__":
    unittest.main()
