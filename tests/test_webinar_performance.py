"""What the management screen reports (plans/WEBINAR_SALES.md §9.3; P6's acceptance, §11).

The counters are written by registration, the room and the payment webhooks, and tested where they are
written (test_webinar_sales.py). These tests hold the READING of them: that the screen's numbers are the
counters', that they equal a recount of the facts, and that each rate is divided by what it was approved
to be divided by.

One scripted run, in the in-memory store that applies a transaction all-or-nothing as DynamoDB does:

    four people register for a session
    lead_1 attends, reaches the offer, sees it, buys in the session at the limited-time price,
           and then buys in the session AGAIN at the regular price
    lead_2 attends, and buys nothing
    lead_3 does not attend; watches the replay and buys from it; that order is later refunded in full
    lead_4 buys the after-registration offer, and never attends
"""
import copy
import json
import unittest

from sitting_fakes import InMemorySittingStore
from stripe_link.domain import webinar_performance as wp
from stripe_link.domain import webinar_sales as ws

START = 1_800_000_000
TENANT = "ten_1"
AT = dict(tenant_id=TENANT, mode="test", event_id="evt_1", occurrence_id="occ_1")
KEY = ws.sitting_key("test", "evt_1", "occ_1")


def _lead(lead_id, **extra):
    return {"tenant_id": TENANT, "lead_id": lead_id, "offer_id": "off_reg", "event_id": "evt_1",
            "occurrence_id": "occ_1", "attend_token": f"tok_{lead_id}", "stripe_mode": "test", "status": "new", **extra}


def _buy(store, order_id, lead_id, source, basis, amount):
    return ws.record_purchase(store, **AT, lead_id=lead_id, order_id=order_id, source=source, basis=basis,
                              amount=amount, currency="usd", product_id="prod_course", offer_id="off_room",
                              now=START + 1500)


def scripted_run():
    store = InMemorySittingStore([_lead(f"lead_{n}") for n in (1, 2, 3, 4)])
    store.transact([ws.materialize_write(TENANT, "test", "evt_1", {"occurrence_id": "occ_1", "starts_at": START},
                                         seats=4)])
    flag = lambda lead_id, name: ws.count_once(store, **AT, lead_id=lead_id, flag=name, now=START + 60)  # noqa: E731
    for name in ("live_attended", "live_pitch", "live_offer_seen", "live_clicked"):
        flag("lead_1", name)
    flag("lead_2", "live_attended")
    for name in ("replay_opened", "replay_watched", "replay_pitch", "replay_offer_seen", "replay_clicked"):
        flag("lead_3", name)
    flag("lead_4", "post_registration_clicked")
    _buy(store, "ord_1", "lead_1", ws.SOURCE_ROOM, ws.BASIS_FLASH, 9900)
    _buy(store, "ord_2", "lead_1", ws.SOURCE_ROOM, ws.BASIS_REGULAR, 19900)
    _buy(store, "ord_3", "lead_3", ws.SOURCE_REPLAY, ws.BASIS_REGULAR, 19900)
    _buy(store, "ord_4", "lead_4", ws.SOURCE_POST_REGISTRATION, ws.BASIS_REGULAR, 2700)
    ws.record_refund(store, **AT, order_id="ord_3", refunded_total=19900)
    return store


def leads_of(store):
    return [store.lead(TENANT, f"lead_{n}") for n in (1, 2, 3, 4)]


def stage(report, key):
    return next(row for group in report["groups"] for row in group["stages"] if row["key"] == key)


def source(report, key):
    return next(row for row in report["sources"] if row["key"] == key)


class TheScreenEqualsARecount(unittest.TestCase):
    """*Accept:* the screen's numbers equal a recount for a scripted run."""

    def setUp(self):
        self.store = scripted_run()
        self.shown = wp.session_performance(self.store.get(TENANT, KEY))

    def test_the_stored_figures_and_the_recounted_ones_are_the_same_report(self):
        report = wp.recount_report(self.store, leads_of(self.store), **AT)
        self.assertTrue(report["matches"], report["differences"])
        self.assertEqual(report["shown"], report["recounted"])
        self.assertEqual(report["shown"], self.shown)

    def test_a_counter_that_has_drifted_is_reported_not_hidden(self):
        self.store.items[(TENANT, KEY)]["n_live_attended"] = 9
        report = wp.recount_report(self.store, leads_of(self.store), **AT)
        self.assertFalse(report["matches"])
        self.assertEqual(report["differences"], [{"name": "n_live_attended", "stored": 9, "computed": 2}])
        self.assertEqual(stage(report["shown"], "live_attended")["count"], 9)
        self.assertEqual(stage(report["recounted"], "live_attended")["count"], 2)

    def test_a_recount_corrects_nothing(self):
        self.store.items[(TENANT, KEY)]["n_live_attended"] = 9
        before = copy.deepcopy(self.store.items)
        writes = self.store.transactions
        wp.recount_report(self.store, leads_of(self.store), **AT)
        self.assertEqual(self.store.items, before)
        self.assertEqual(self.store.transactions, writes)

    def test_the_other_modes_registrations_are_not_read_into_it(self):
        """A live registration handed in by mistake must not be counted into a test session."""
        stray = _lead("lead_live", stripe_mode="live", funnel_live_attended=START)
        report = wp.recount_report(self.store, leads_of(self.store) + [stray], **AT)
        self.assertTrue(report["matches"], report["differences"])

    def test_the_report_is_plain_json(self):
        json.dumps(wp.recount_report(self.store, leads_of(self.store), **AT))


class EachRateHasItsOwnDenominator(unittest.TestCase):
    def setUp(self):
        self.shown = wp.session_performance(scripted_run().get(TENANT, KEY))

    def test_attendance_is_of_the_registered(self):
        row = stage(self.shown, "live_attended")
        self.assertEqual((row["count"], row["of"], row["of_label"], row["rate"]), (2, 4, "of registered", 0.5))

    def test_reaching_the_offer_is_of_those_who_attended(self):
        row = stage(self.shown, "live_pitch")
        self.assertEqual((row["count"], row["of"], row["of_label"], row["rate"]), (1, 2, "of those who attended", 0.5))

    def test_session_conversion_is_buyers_in_the_session_over_attended(self):
        """*Accept:* session and replay conversion use their own denominators."""
        row = stage(self.shown, "live_bought")
        self.assertEqual((row["count"], row["of"], row["rate"]), (1, 2, 0.5))

    def test_replay_conversion_is_buyers_from_the_replay_over_those_who_watched_it(self):
        row = stage(self.shown, "replay_bought")
        self.assertEqual((row["count"], row["of"], row["of_label"], row["rate"]),
                         (1, 1, "of those who watched the replay", 1.0))

    def test_a_sale_after_registering_is_absent_from_session_conversion(self):
        """*Accept:* a post-registration sale is absent from session conversion. lead_4 bought and never
        attended: one buyer after registering, measured against the four registered, and nowhere else."""
        self.assertEqual(stage(self.shown, "live_bought")["count"], 1)
        self.assertEqual(stage(self.shown, "replay_bought")["count"], 1)
        row = stage(self.shown, "post_registration_bought")
        self.assertEqual((row["count"], row["of"], row["of_label"], row["rate"]), (1, 4, "of registered", 0.25))
        self.assertEqual(source(self.shown, ws.SOURCE_ROOM)["paid"], 9900 + 19900)

    def test_opening_the_replay_page_has_no_rate(self):
        row = stage(self.shown, "replay_opened")
        self.assertEqual(row, {"key": "replay_opened", "label": "Opened the replay page", "count": 1})

    def test_nothing_to_divide_by_is_no_rate_rather_than_zero(self):
        empty = wp.performance({}, registered=0)
        for group in empty["groups"]:
            for row in group["stages"]:
                self.assertIsNone(row.get("rate"), row["key"])
        self.assertFalse(empty["has_activity"])

    def test_there_is_no_registration_rate(self):
        """Decision I (§15.2): no store counts visitors in a way registrations can be divided by."""
        text = json.dumps(self.shown).lower()
        self.assertNotIn("registration rate", text)
        self.assertNotIn("visitors", text)


class PurchasesAndBuyersAreDifferentFigures(unittest.TestCase):
    """*Accept:* purchases and buyers differ when one registrant buys twice."""

    def setUp(self):
        self.shown = wp.session_performance(scripted_run().get(TENANT, KEY))

    def test_one_registrant_buying_twice_is_one_buyer_and_two_purchases(self):
        room = source(self.shown, ws.SOURCE_ROOM)
        self.assertEqual((room["purchases"], room["buyers"]), (2, 1))

    def test_the_two_prices_are_reported_apart(self):
        room = {row["key"]: row for row in source(self.shown, ws.SOURCE_ROOM)["by_price"]}
        self.assertEqual((room["flash"]["paid"], room["regular"]["paid"]), (9900, 19900))
        self.assertEqual(room["flash"]["label"], "Limited-time price")

    def test_no_figure_adds_buyers_across_the_places_they_bought(self):
        """A person who bought in two places is a buyer in each. A total would count them twice, so the
        counters give none: the total is set only from the buyer records (`unique_buyers`), below."""
        self.assertNotIn("buyers", self.shown["totals"])
        self.assertEqual(self.shown["totals"]["purchases"], 4)


class BuyersInTotalArePeopleCountedOnce(unittest.TestCase):
    """The Total row of the sales table (author, 2026-12-20)."""

    def records(self, store):
        return store.query(TENANT, ws.event_buyers_prefix("test", "evt_1"))

    def test_someone_who_bought_in_two_places_is_one_buyer(self):
        store = scripted_run()
        _buy(store, "ord_5", "lead_1", ws.SOURCE_POST_REGISTRATION, ws.BASIS_REGULAR, 2700)
        shown = wp.session_performance(store.get(TENANT, KEY))
        self.assertEqual(sum(row["buyers"] for row in shown["sources"]), 4, "the rows: 1 + 1 + 2")
        self.assertEqual(wp.unique_buyers(self.records(store)), {"occ_1": 3}, "the people: leads 1, 3 and 4")

    def test_it_is_history_like_the_rows_beside_it(self):
        """lead_3's only purchase was refunded. They still bought: the row says 1 buyer and so does this."""
        self.assertEqual(wp.unique_buyers(self.records(scripted_run())), {"occ_1": 3})

    def test_each_session_has_its_own_and_the_event_is_their_sum(self):
        store = scripted_run()
        store.transact([ws.materialize_write(TENANT, "test", "evt_1", {"occurrence_id": "occ_2", "starts_at": START + 86_400}, seats=1)])
        ws.record_purchase(store, tenant_id=TENANT, mode="test", event_id="evt_1", occurrence_id="occ_2", lead_id="lead_9",
                           order_id="ord_9", source=ws.SOURCE_ROOM, basis=ws.BASIS_REGULAR, amount=100, currency="usd",
                           product_id="p", offer_id="o", now=START)
        self.assertEqual(wp.unique_buyers(self.records(store)), {"occ_1": 3, "occ_2": 1})

    def test_the_other_mode_and_another_event_are_not_read(self):
        store = scripted_run()
        for mode, event_id in (("live", "evt_1"), ("test", "evt_2")):
            ws.record_purchase(store, tenant_id=TENANT, mode=mode, event_id=event_id, occurrence_id="occ_1", lead_id="lead_x",
                               order_id=f"ord_{mode}_{event_id}", source=ws.SOURCE_ROOM, basis=ws.BASIS_REGULAR, amount=100,
                               currency="usd", product_id="p", offer_id="o", now=START)
        self.assertEqual(wp.unique_buyers(self.records(store)), {"occ_1": 3})
        self.assertEqual(wp.unique_buyers(store.query(TENANT, ws.event_buyers_prefix("live", "evt_1"))), {"occ_1": 1})
        self.assertEqual(store.query("ten_2", ws.event_buyers_prefix("test", "evt_1")), [])

    def test_records_that_are_not_buyers_are_ignored(self):
        self.assertEqual(wp.unique_buyers([None, {}, {"occurrence_id": "o", "lead_id": "l", "source": "elsewhere"},
                                           {"occurrence_id": "o", "lead_id": "", "source": ws.SOURCE_ROOM}]), {})
        self.assertEqual(wp.unique_buyers(None), {})

    def test_the_total_is_set_only_on_figures_that_have_totals(self):
        shown = wp.performance({}, registered=0)
        self.assertEqual(wp.with_unique_buyers(shown, 2)["totals"]["buyers"], 2)
        self.assertIsNone(wp.with_unique_buyers(None, 2))


class ARefundMovesTheFiguresOnce(unittest.TestCase):
    """*Accept:* a refund moves revenue and purchases once however often the webhook is redelivered."""

    def test_the_refunded_order_is_history_and_the_money_is_net(self):
        replay = source(wp.session_performance(scripted_run().get(TENANT, KEY)), ws.SOURCE_REPLAY)
        self.assertEqual((replay["purchases"], replay["refunded_purchases"], replay["net_purchases"]), (1, 1, 0))
        self.assertEqual((replay["buyers"], replay["refunded_buyers"], replay["net_buyers"]), (1, 1, 0))
        self.assertEqual((replay["paid"], replay["refunded"], replay["net_sales"]), (19900, 19900, 0))

    def test_redelivering_the_refund_and_the_payment_changes_no_figure(self):
        store = scripted_run()
        before = wp.session_performance(store.get(TENANT, KEY))
        for _ in range(3):
            self.assertEqual(ws.record_refund(store, **AT, order_id="ord_3", refunded_total=19900), 0)
            self.assertFalse(_buy(store, "ord_1", "lead_1", ws.SOURCE_ROOM, ws.BASIS_FLASH, 9900)["counted"])
        self.assertEqual(wp.session_performance(store.get(TENANT, KEY)), before)
        self.assertTrue(wp.recount_report(store, leads_of(store), **AT)["matches"])

    def test_the_totals_are_the_sources_added_up(self):
        totals = wp.session_performance(scripted_run().get(TENANT, KEY))["totals"]
        self.assertEqual(totals, {"purchases": 4, "refunded_purchases": 1, "net_purchases": 3,
                                  "paid": 9900 + 19900 + 19900 + 2700, "refunded": 19900,
                                  "net_sales": 9900 + 19900 + 2700})


class AnEventIsItsSessionsSummed(unittest.TestCase):
    def setUp(self):
        self.store = scripted_run()
        second = dict(AT, occurrence_id="occ_2")
        self.store.transact([ws.materialize_write(TENANT, "test", "evt_1", {"occurrence_id": "occ_2", "starts_at": START + 86_400}, seats=2)])
        self.store.leads[(TENANT, "lead_9")] = _lead("lead_9", occurrence_id="occ_2")
        ws.count_once(self.store, **second, lead_id="lead_9", flag="live_attended", now=START + 86_500)
        # Another mode's session and another event's: neither belongs in this event's test figures.
        self.store.transact([ws.materialize_write(TENANT, "live", "evt_1", {"occurrence_id": "occ_1", "starts_at": START}, seats=50)])
        self.store.transact([ws.materialize_write(TENANT, "test", "evt_10", {"occurrence_id": "occ_1", "starts_at": START}, seats=70)])
        self.rows = self.store.query(TENANT, ws.event_sittings_prefix("test", "evt_1"))

    def test_the_read_finds_this_events_sessions_in_this_mode_only(self):
        """Order and buyer records live beside the sessions and must not be read as sessions."""
        self.assertEqual(sorted(row["occurrence_id"] for row in self.rows), ["occ_1", "occ_2"])
        self.assertTrue(all(row["stripe_mode"] == "test" and row["event_id"] == "evt_1" for row in self.rows))

    def test_registered_and_every_stage_are_the_sum(self):
        event = wp.event_performance(self.rows)
        self.assertEqual((event["registered"], event["sessions"]), (6, 2))
        row = stage(event, "live_attended")
        self.assertEqual((row["count"], row["of"], row["rate"]), (3, 6, 0.5))
        self.assertEqual(event["totals"]["purchases"], 4)

    def test_it_equals_adding_the_sessions_reports_by_hand(self):
        event = wp.event_performance(self.rows)
        each = [wp.session_performance(row) for row in self.rows]
        self.assertEqual(event["totals"]["paid"], sum(one["totals"]["paid"] for one in each))
        self.assertEqual(stage(event, "live_bought")["count"], sum(stage(one, "live_bought")["count"] for one in each))


class TheCurrencyIsTheFrozenOffers(unittest.TestCase):
    def test_it_is_read_from_the_terms_a_session_was_frozen_with(self):
        sitting = {"occurrence_id": "o", "terms": {"offer": {"regular": {"currency": "EUR"}}}}
        self.assertEqual(wp.session_performance(sitting)["currency"], "eur")
        self.assertEqual(wp.event_performance([{"occurrence_id": "a"}, sitting])["currency"], "eur")

    def test_it_is_empty_rather_than_guessed(self):
        self.assertEqual(wp.session_performance({"occurrence_id": "o", "terms": {"offer": None}})["currency"], "")


class TheWordingNeverImpliesAPresenter(unittest.TestCase):
    """§15.3 refinement 7: "attended the session", never "attended live"."""

    def test_no_label_says_live(self):
        report = wp.performance({}, registered=0)
        labels = [group["label"] for group in report["groups"]]
        labels += [row["label"] for group in report["groups"] for row in group["stages"]]
        labels += [row.get("of_label", "") for group in report["groups"] for row in group["stages"]]
        labels += [row["label"] for row in report["sources"]]
        for label in labels:
            self.assertNotRegex(label.lower(), r"\blive\b", label)

    def test_stage_labels_are_the_one_shared_wording(self):
        report = wp.performance({}, registered=0)
        for group in report["groups"]:
            for row in group["stages"]:
                if row["key"] in ws.FLAG_LABELS:
                    self.assertEqual(row["label"], ws.FLAG_LABELS[row["key"]])


from tests.test_event_changes import Changes, OCC as BOOKED, NOW as LIST_NOW   # noqa: E402


class TheSessionsEndpointCarriesTheFigures(Changes):
    """Through the real events handler: `GET /events/{id}/sessions`, the request the Events editor
    already makes. No new route; the figures ride the answer, and a recount is one query parameter."""

    def ask(self, mode="test", recount=""):
        query = {"tenant_id": "t1", "mode": mode, **({"recount": recount} if recount else {})}
        response = self.call({"httpMethod": "GET", "resource": "/events/{event_id}/sessions",
                              "queryStringParameters": query, "pathParameters": {"event_id": "ev_1"}}, LIST_NOW)
        self.assertEqual(response["statusCode"], 200, response["body"])
        return json.loads(response["body"])

    def book(self):
        for n in (1, 2, 3):
            self.assertEqual(self.register(n), ws.REGISTERED)
        self.assertEqual(self.register(1, mode="live"), ws.REGISTERED)
        at = dict(tenant_id="t1", mode="test", event_id="ev_1", occurrence_id=BOOKED)
        ws.count_once(self.store, **at, lead_id="lead_test_1", flag="live_attended", now=LIST_NOW)
        ws.count_once(self.store, **at, lead_id="lead_test_2", flag="live_attended", now=LIST_NOW)
        ws.record_purchase(self.store, **at, lead_id="lead_test_1", order_id="ord_1", source=ws.SOURCE_ROOM,
                           basis=ws.BASIS_REGULAR, amount=5000, currency="usd", product_id="p", offer_id="o",
                           now=LIST_NOW)

    def test_each_booked_session_and_the_event_carry_their_figures(self):
        self.book()
        body = self.ask()
        row = next(item for item in body["sessions"] if item["occurrence_id"] == BOOKED)
        self.assertEqual(row["performance"]["registered"], 3)
        self.assertEqual(stage(row["performance"], "live_attended")["rate"], round(2 / 3, 4))
        self.assertEqual(stage(row["performance"], "live_bought")["count"], 1)
        self.assertEqual(body["performance"]["registered"], 3)
        self.assertEqual(body["performance"]["totals"]["paid"], 5000)
        self.assertEqual(body["performance"]["sessions"], 1)

    def test_a_session_nobody_booked_has_no_figures(self):
        body = self.ask()
        self.assertTrue(body["sessions"])
        self.assertTrue(all(item["performance"] is None for item in body["sessions"]))
        self.assertEqual(body["performance"]["registered"], 0)
        self.assertFalse(body["performance"]["has_activity"])

    def test_test_and_live_are_never_shown_together(self):
        """§22.9, §15.3-8: the live dashboard sees its one registration and none of the test sale."""
        self.book()
        live = self.ask(mode="live")
        self.assertEqual(live["mode"], "live")
        self.assertEqual(live["performance"]["registered"], 1)
        self.assertEqual(live["performance"]["totals"]["paid"], 0)
        self.assertEqual(stage(live["performance"], "live_attended")["count"], 0)

    def test_a_recount_is_given_only_when_asked_for(self):
        self.book()
        self.assertNotIn("recount", self.ask())
        report = self.ask(recount=BOOKED)["recount"]
        self.assertTrue(report["matches"], report["differences"])
        self.assertEqual(report["shown"], report["recounted"])
        self.assertEqual(report["occurrence_id"], BOOKED)

    def test_a_recount_reports_a_drifted_counter_and_writes_nothing(self):
        self.book()
        self.store.items[("t1", ws.sitting_key("test", "ev_1", BOOKED))]["n_live_attended"] = 7
        before, writes = copy.deepcopy(self.store.items), self.store.transactions
        report = self.ask(recount=BOOKED)["recount"]
        self.assertEqual(report["differences"], [{"name": "n_live_attended", "stored": 7, "computed": 2}])
        self.assertEqual((self.store.items, self.store.transactions), (before, writes))

    def test_a_recount_of_a_session_that_does_not_exist_is_empty_not_an_error(self):
        report = self.ask(recount="occ_nothing")["recount"]
        self.assertTrue(report["matches"])
        self.assertEqual(report["shown"]["registered"], 0)

    # -- The Total row's buyers, and earlier sessions (the author's P6 refinement, 2026-12-20) -----------
    def test_the_totals_carry_buyers_counted_once(self):
        self.book()
        at = dict(tenant_id="t1", mode="test", event_id="ev_1", occurrence_id=BOOKED)
        ws.record_purchase(self.store, **at, lead_id="lead_test_1", order_id="ord_2", source=ws.SOURCE_POST_REGISTRATION,
                           basis=ws.BASIS_REGULAR, amount=700, currency="usd", product_id="p", offer_id="o", now=LIST_NOW)
        body = self.ask()
        row = next(item for item in body["sessions"] if item["occurrence_id"] == BOOKED)
        self.assertEqual([source(row["performance"], key)["buyers"] for key in (ws.SOURCE_ROOM, ws.SOURCE_POST_REGISTRATION)], [1, 1])
        self.assertEqual(row["performance"]["totals"]["buyers"], 1, "one person, two places")
        self.assertEqual(body["performance"]["totals"]["buyers"], 1)
        self.assertEqual(body["performance"]["totals"]["purchases"], 2)
        self.assertEqual(self.ask(mode="live")["performance"]["totals"]["buyers"], 0, "the test buyer is not a live one")

    def later(self, mode="test", days=30):
        response = self.call({"httpMethod": "GET", "resource": "/events/{event_id}/sessions",
                              "queryStringParameters": {"tenant_id": "t1", "mode": mode},
                              "pathParameters": {"event_id": "ev_1"}}, LIST_NOW + days * 86_400)
        self.assertEqual(response["statusCode"], 200, response["body"])
        return json.loads(response["body"])

    def test_a_finished_session_stays_reachable_as_history(self):
        """The list lets a session go a day or two after it ends. Before this its figures and its
        registrants could not be reached again from any screen; the event's totals still counted it."""
        self.book()
        now = self.ask()
        self.assertEqual(now["history"], {"sessions": [], "more": 0}, "still in the list: not listed twice")
        body = self.later()
        self.assertNotIn(BOOKED, [row["occurrence_id"] for row in body["sessions"]])
        (row,) = body["history"]["sessions"]
        self.assertEqual((row["occurrence_id"], row["registered"], row["phase"]), (BOOKED, 3, "ended"))
        self.assertEqual(row["performance"]["totals"], {**row["performance"]["totals"], "paid": 5000, "buyers": 1})
        self.assertEqual(stage(row["performance"], "live_attended")["count"], 2)
        self.assertEqual(body["performance"]["totals"]["paid"], 5000, "and the event's figures are what they were")

    def test_history_is_this_modes_only(self):
        self.book()
        (live,) = self.later(mode="live")["history"]["sessions"]
        self.assertEqual((live["registered"], live["performance"]["totals"]["paid"]), (1, 0))
        (test,) = self.later()["history"]["sessions"]
        self.assertEqual(test["registered"], 3)

    def test_history_writes_nothing(self):
        self.book()
        before, writes = copy.deepcopy(self.store.items), self.store.transactions
        self.later()
        self.assertEqual((self.store.items, self.store.transactions), (before, writes))

    def test_history_is_most_recent_first_and_capped(self):
        from stripe_link.domain.event_changes import session_history
        event = self.stored()
        records = [{"occurrence_id": f"occ_s{LIST_NOW - n * 86_400}", "starts_at": LIST_NOW - n * 86_400,
                    "timezone": "America/New_York", "stripe_mode": "test", ws.SEATS: 1} for n in range(10, 16)]
        out = session_history(event, [], records, mode="test", now=LIST_NOW, limit=4)
        self.assertEqual([row["starts_at"] for row in out["sessions"]], [LIST_NOW - n * 86_400 for n in (10, 11, 12, 13)])
        self.assertEqual(out["more"], 2)
        listed = [{"occurrence_id": records[0]["occurrence_id"]}]
        self.assertNotIn(records[0]["occurrence_id"],
                         [row["occurrence_id"] for row in session_history(event, listed, records, mode="test", now=LIST_NOW)["sessions"]])

    def test_the_cap_is_on_the_list_only_never_on_the_totals(self):
        """100 is how many earlier sessions are LISTED. Nothing is deleted, and the webinar's figures
        and its buyers are computed from every record, listed or not."""
        from stripe_link.domain.event_changes import session_history
        records = []
        for n in range(10, 16):
            occurrence_id = f"occ_s{LIST_NOW - n * 86_400}"
            self.store.transact([ws.materialize_write("t1", "test", "ev_1", {"occurrence_id": occurrence_id,
                                                                            "starts_at": LIST_NOW - n * 86_400}, seats=2)])
            ws.record_purchase(self.store, tenant_id="t1", mode="test", event_id="ev_1", occurrence_id=occurrence_id,
                               lead_id=f"lead_{n}", order_id=f"ord_{n}", source=ws.SOURCE_ROOM, basis=ws.BASIS_REGULAR,
                               amount=1000, currency="usd", product_id="p", offer_id="o", now=LIST_NOW)
        records = self.store.query("t1", ws.event_sittings_prefix("test", "ev_1"))
        before = copy.deepcopy(self.store.items)
        listed = session_history(self.stored(), [], records, mode="test", now=LIST_NOW, limit=2)
        self.assertEqual((len(listed["sessions"]), listed["more"]), (2, 4))
        whole = wp.event_performance(records)
        self.assertEqual((whole["sessions"], whole["registered"], whole["totals"]["purchases"], whole["totals"]["paid"]),
                         (6, 12, 6, 6000))
        people = wp.unique_buyers(self.store.query("t1", ws.event_buyers_prefix("test", "ev_1")))
        self.assertEqual(sum(people.values()), 6)
        self.assertEqual(self.store.items, before, "listing removes nothing")
        body = self.ask()
        self.assertEqual((body["performance"]["totals"]["paid"], body["performance"]["totals"]["buyers"]), (6000, 6))

    def test_the_same_person_on_two_sessions_is_two_buyers(self):
        """Deduplicated WITHIN a registration, not across registrations: nothing here knows that two
        registrations are one person, and no identity is invented to say so."""
        for n, occurrence_id in ((1, "occ_s1"), (2, "occ_s2")):
            ws.record_purchase(self.store, tenant_id="t1", mode="test", event_id="ev_1", occurrence_id=occurrence_id,
                               lead_id=f"lead_same_person_{n}", order_id=f"ord_{n}", source=ws.SOURCE_ROOM,
                               basis=ws.BASIS_REGULAR, amount=1000, currency="usd", product_id="p", offer_id="o", now=LIST_NOW)
        people = wp.unique_buyers(self.store.query("t1", ws.event_buyers_prefix("test", "ev_1")))
        self.assertEqual(people, {"occ_s1": 1, "occ_s2": 1})
        self.assertEqual(sum(people.values()), 2)

    def test_figures_do_not_depend_on_the_builder_or_on_readiness(self):
        """This event was made by hand: no `status`, no `builder`, never asked for readiness (D1)."""
        stored = self.stored()
        self.assertNotIn("status", stored)
        self.assertNotIn("builder", stored)
        self.book()
        self.assertEqual(self.ask()["performance"]["registered"], 3)
        self.assertEqual(len(self.later()["history"]["sessions"]), 1)

    def test_another_tenants_event_is_not_answered(self):
        self.book()
        response = self.call({"httpMethod": "GET", "resource": "/events/{event_id}/sessions",
                              "queryStringParameters": {"tenant_id": "t2", "mode": "test", "recount": BOOKED},
                              "pathParameters": {"event_id": "ev_1"}}, LIST_NOW)
        self.assertEqual(response["statusCode"], 404)


if __name__ == "__main__":
    unittest.main()
