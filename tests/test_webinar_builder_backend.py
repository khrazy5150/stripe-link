"""The server side of the Webinar Builder (plans/WEBINAR_SALES.md §8.2, §9.2, P5 of §11): a webinar is a
DRAFT until it is published; publishing is two writes in a fixed order, each checked; the readiness
checklist is one function that the screen shows and the server enforces; and a creation run in one tab
holds the webinar against every other."""
import json
import os
import unittest
from decimal import Decimal
from unittest import mock
from datetime import datetime
from unittest import mock
from zoneinfo import ZoneInfo

from handlers import event_reminders
from handlers import pages as pages_handler
from handlers.events import handler
from stripe_link.domain import webinar_builder
from stripe_link.domain import webinar_sales as ws
from stripe_link.domain.documents import DocumentValidationError, validate_event
from stripe_link.domain.event_schedule import session_id
from stripe_link.domain.events import accepts_registration, is_draft
from stripe_link.domain.webinar_readiness import refusal_text, webinar_readiness
from tests.fakes import FakeDocumentRepository
from tests.registration_fixtures import store_over

NY = ZoneInfo("America/New_York")
at = lambda text: int(datetime.fromisoformat(text).replace(tzinfo=NY).timestamp())   # noqa: E731
NOW = at("2027-01-02T09:00")
RULE = {"kind": "weekly_times", "timezone": "America/New_York", "days": [0, 1, 2, 3, 4, 5, 6], "times": ["19:00"]}
# On the platform's own CDN, so the recording line is the CHECKED one; `THERE` is a check that finds it.
VIDEO = "https://images.juniorbay.com/events/abc/original.mp4"
ELSEWHERE = "https://videos.example/webinars/abc.mp4"


def THERE(url):
    return "ok"


def event_doc(**extra):
    return {"schema_version": "1.0.0", "document_type": "event", "tenant_id": "t1", "event_id": "ev_w",
            "title": "Build a newsletter", "delivery": "auto", "duration_minutes": 60, "video_url": VIDEO,
            "schedule": dict(RULE), "status": "draft", **extra}


def price(price_id, amount, context="standard"):
    return {"price_id": price_id, "unit_amount": amount, "currency": "usd", "context": context,
            "pricing_model": "one_time", "stripe_price_id": f"price_stripe_{price_id}"}


def product(product_id, name="Product", prices=None, **extra):
    return {"tenant_id": "t1", "product_id": product_id, "name": name, "status": "active",
            "product_type": "digital", "prices": prices or [price(f"{product_id}_std", 19900)],
            "default_price_id": (prices or [price(f"{product_id}_std", 19900)])[0]["price_id"], **extra}


# A registration page as the builder stores it: the form is an element of the page.
FORM = {"id": "checkout-cta", "type": "checkout_cta", "label": "Reserve my free seat"}
AFTER = {"id": "post-registration-offer", "type": "post_registration_offer"}


def page_doc(*more, **extra):
    return {"tenant_id": "t1", "page_id": "pg_1", "offer_id": "o_reg", "status": "draft",
            "sections": [{"id": "hero", "type": "hero"}, FORM, *more], **extra}


def opportunity(product_id, price_id, stage="landing"):
    return {"opportunity_id": f"opp_{stage}_{product_id}", "product_id": product_id, "price_id": price_id,
            "quantity": 1, "stage": stage,
            "placement": {"surface": "primary" if stage == "landing" else "upsell", "order": 0}}


def world(**changes):
    """A webinar with everything in place: registration product, offer, page on a Site."""
    registration = product("p_reg", "Build a newsletter", [price("p_reg_free", 0)], product_intent="lead_gen",
                           lead_capture={"action": "register_event", "event_id": "ev_w"})
    docs = {
        "products": [registration],
        "offers": [{"tenant_id": "t1", "offer_id": "o_reg", "status": "active", "name": "Build a newsletter",
                    "purchase_opportunities": [opportunity("p_reg", "p_reg_free")]}],
        "pages": [page_doc()],
        "sites": [{"tenant_id": "t1", "site_id": "s_1", "name": "My website",
                   "pages": {"/newsletter-webinar": {"page_id": "pg_1", "page_type": "landing", "enabled": True}}}],
    }
    docs.update(changes)
    return docs


def check(result, key):
    return next((line for line in result["checks"] if line["key"] == key), None)


def check_line(result, key="recording"):
    return check(result, key)


def ready(event=None, **changes):
    check = changes.pop("recording_check", THERE)
    return webinar_readiness(event or event_doc(), mode="test", now=NOW, recording_check=check, **world(**changes))


class ReadinessTests(unittest.TestCase):
    """§9.2, row by row. Each failing line says what is wrong, what to do, and which step does it."""

    def test_a_complete_webinar_is_ready(self):
        result = ready()
        self.assertTrue(result["ready"], result)
        self.assertEqual([line["key"] for line in result["checks"]], ["recording", "sessions", "registration", "page"])
        self.assertEqual(check(result, "recording")["text"], "Recording ready, 1:00:00")
        self.assertEqual(check(result, "page")["text"], "Landing page is ready on My website")
        self.assertEqual(result["found"], {"registration_product_id": "p_reg", "registration_offer_id": "o_reg",
                                           "page_id": "pg_1", "site_id": "s_1"})

    def test_every_failing_line_carries_a_fix_and_a_step(self):
        result = webinar_readiness(event_doc(video_url=None, schedule=None), mode="test", now=NOW,
                                   products=[], offers=[], pages=[], sites=[])
        self.assertFalse(result["ready"])
        for line in result["checks"]:
            self.assertFalse(line["ok"])
            self.assertTrue(line["fix"], line)
            self.assertIn(line["step"], (2, 3, 4, 5), line)

    def test_recording(self):
        for change, said in (({"video_url": ""}, "There is no recording yet."),
                             ({"video_url": "https://youtu.be/abc"}, "not a file that plays"),
                             ({"duration_minutes": None}, "has no length")):
            line = check(ready(event_doc(**change)), "recording")
            self.assertFalse(line["ok"])
            self.assertIn(said, line["text"])
            self.assertEqual(line["step"], 2)
        still = webinar_readiness(event_doc(), mode="test", now=NOW, recording_ready=False, **world())
        self.assertIn("still being processed", check(still, "recording")["text"])
        self.assertFalse(still["ready"])

    def test_sessions(self):
        none = ready(event_doc(schedule=None))
        self.assertEqual(check(none, "sessions")["text"], "No upcoming session is open for registration.")
        ended = ready(event_doc(schedule={**RULE, "ends_on": "2026-12-01"}))
        self.assertFalse(ended["ready"])
        dated = ready(event_doc(schedule=None, occurrences=[
            {"occurrence_id": "o1", "starts_at": NOW + 86400, "timezone": "America/New_York", "status": "scheduled"}]))
        self.assertTrue(check(dated, "sessions")["ok"])

    def test_a_draft_is_judged_as_it_would_be_once_active(self):
        """A draft offers no sessions to anybody; the checklist must not hold that against it."""
        self.assertTrue(check(ready(event_doc(status="draft")), "sessions")["ok"])

    def test_a_schedule_that_breaks_a_rule(self):
        line = check(ready(event_doc(schedule={"kind": "weekly_times", "timezone": "America/New_York",
                                               "days": [], "times": ["19:00"]})), "schedule")
        self.assertFalse(line["ok"])
        self.assertEqual(line["step"], 2)

    def test_registration_product(self):
        self.assertIn("not set up in test mode", check(ready(products=[]), "registration")["text"])
        archived = dict(world()["products"][0], status="archived")
        self.assertEqual(check(ready(products=[archived]), "registration")["text"],
                         "The registration product is archived.")
        elsewhere = dict(world()["products"][0], lead_capture={"action": "register_event", "event_id": "ev_other"})
        self.assertFalse(check(ready(products=[elsewhere]), "registration")["ok"])

    def test_registration_offer(self):
        self.assertIn("no registration offer", check(ready(offers=[]), "registration")["text"])
        inactive = dict(world()["offers"][0], status="draft")
        line = check(ready(offers=[inactive]), "registration")
        self.assertEqual((line["text"], line["step"]), ("The registration offer is not active.", 5))
        without = dict(world()["offers"][0], purchase_opportunities=[opportunity("p_other", "x")])
        self.assertFalse(check(ready(offers=[without]), "registration")["ok"])

    def test_page_and_site_route(self):
        self.assertEqual(check(ready(pages=[]), "page")["text"], "There is no landing page for this webinar.")
        self.assertEqual(check(ready(sites=[]), "page")["text"], "The landing page is not on a Site.")
        archived = dict(world()["pages"][0], status="archived")
        self.assertFalse(check(ready(pages=[archived]), "page")["ok"])

    def test_post_registration_item(self):
        workbook = product("p_wb", "Workbook", [price("wb_std", 2900), price("wb_post", 1900, "post_registration")])
        offer = dict(world()["offers"][0], purchase_opportunities=[
            opportunity("p_reg", "p_reg_free"), opportunity("p_wb", "wb_post", "post_registration")])
        good = ready(products=world()["products"] + [workbook], offers=[offer], pages=[page_doc(AFTER)])
        self.assertTrue(good["ready"], good)
        self.assertEqual(check(good, "post_registration")["text"], "Workbook is offered after registering")

        no_price = product("p_wb", "Workbook", [price("wb_std", 2900)])
        line = check(ready(products=world()["products"] + [no_price], offers=[offer]), "post_registration")
        self.assertEqual((line["text"], line["step"], line["product_id"]),
                         ("Workbook has no after-registration price.", 4, "p_wb"))

        line = check(ready(products=world()["products"], offers=[offer]), "post_registration")
        self.assertIn("missing or archived in test mode", line["text"])
        gone = dict(workbook, status="archived")
        self.assertFalse(check(ready(products=world()["products"] + [gone], offers=[offer]), "post_registration")["ok"])

    def test_an_after_registration_offer_needs_its_element_on_the_page(self):
        """§18.5, approved 2026-12-18. Saved on the offer and absent from the page, it is offered to nobody."""
        workbook = product("p_wb", "Workbook", [price("wb_std", 2900), price("wb_post", 1900, "post_registration")])
        offer = dict(world()["offers"][0], purchase_opportunities=[
            opportunity("p_reg", "p_reg_free"), opportunity("p_wb", "wb_post", "post_registration")])
        result = ready(products=world()["products"] + [workbook], offers=[offer])
        line = check(result, "post_registration")
        self.assertFalse(result["ready"])
        self.assertEqual(line["text"], 'Workbook is set to be offered after registering, but the landing page has '
                                       'no "Offer after registering" element to show it.')
        self.assertEqual((line["step"], line["product_id"]), (4, "p_wb"))
        self.assertIn("switch the after-registration offer off", line["fix"])
        # No offer after registering: the element is asked of nobody.
        self.assertIsNone(check(ready(), "post_registration"))
        self.assertTrue(ready()["ready"])

    def test_a_page_with_no_registration_form_is_not_ready(self):
        """Approved 2026-12-18. Asked of the composer the renderer obeys, not of the stored list alone."""
        removed = page_doc()
        removed["sections"] = [row for row in removed["sections"] if row["type"] != "checkout_cta"]
        switched_off = page_doc(composition={"overrides": {"checkout_cta": {"enabled": False}}})
        for name, page in (("removed", removed), ("switched off", switched_off)):
            result = ready(pages=[page])
            line = check(result, "page")
            self.assertFalse(result["ready"], name)
            self.assertEqual((line["text"], line["step"]), ("The landing page has no registration form.", 5), name)
            self.assertIn('Switch "Call to action" back on', line["fix"], name)
        self.assertTrue(ready(pages=[page_doc(composition={"overrides": {"checkout_cta": {"enabled": True}}})])["ready"])

    def test_a_page_not_on_a_site_is_named_before_its_form(self):
        """One thing at a time, the earlier one first: a page nobody can reach is not asked about its form."""
        removed = page_doc()
        removed["sections"] = []
        self.assertEqual(check(ready(pages=[removed], sites=[]), "page")["text"], "The landing page is not on a Site.")

    def test_a_download_sold_in_the_room_needs_its_file(self):
        """§18.5, approved 2026-12-18 with a qualification: only a product that IS a download is held to one."""
        def sold(**extra):
            event, docs = self._with_room([price("c_std", 19900)])
            docs["products"][-1].update(extra)
            return webinar_readiness(event, mode="test", now=NOW, recording_check=THERE, **docs)

        result = sold(product_category="Digital Download")
        line = check(result, "room_offer")
        self.assertFalse(result["ready"])
        self.assertEqual(line["text"], "Masterclass is a digital download with no file attached, so a buyer would "
                                       "receive nothing.")
        self.assertEqual((line["step"], line["product_id"]), (4, "p_course"))
        self.assertEqual(line["fix"], "Attach its file on the Products screen, or choose another product in the "
                                      "Sales step.")
        asset = {"asset_id": "a1", "bucket_key": "downloads/t1/p_course/a1/guide.pdf", "filename": "guide.pdf"}
        self.assertTrue(sold(product_category="digital-download", digital_asset=asset)["ready"])
        self.assertFalse(sold(product_category="Digital Download", digital_asset={"filename": "x.pdf"})["ready"],
                         "a file record with nothing stored behind it is not a file")
        for category in ("Course", "Membership", "Software as a Service", "Software", "Other", "Coaching", ""):
            self.assertTrue(sold(product_category=category)["ready"], category)

    def test_a_file_is_asked_of_nothing_that_is_not_a_digital_download(self):
        from stripe_link.domain import downloads
        for kind in ("service", "physical", ""):
            self.assertFalse(downloads.promises_file({"product_type": kind, "product_category": "Digital Download"}), kind)
        self.assertTrue(downloads.promises_file({"product_type": "digital", "product_category": "Digital Download"}))
        self.assertFalse(downloads.has_file({}))
        self.assertFalse(downloads.has_file(None))

    def test_the_clock_is_named_before_the_file(self):
        """An offer that cannot be sold as configured is said first; the file is asked of one that can."""
        event, docs = self._with_room([price("c_std", 19900)], flash_minutes=10)
        docs["products"][-1]["product_category"] = "Digital Download"
        result = webinar_readiness(event, mode="test", now=NOW, recording_check=THERE, **docs)
        self.assertIsNotNone(check(result, "clock"))
        self.assertIsNone(check(result, "room_offer"))

    def _with_room(self, prices, **room):
        course = product("p_course", "Masterclass", prices)
        room_offer = {"tenant_id": "t1", "offer_id": "o_room", "status": "active", "name": "Masterclass",
                      "offer_type": "single", "purchase_opportunities": [opportunity("p_course", prices[0]["price_id"])]}
        event = event_doc(room_offer={"offer_id": "o_room", "appears_at_seconds": 2700, **room})
        docs = world()
        return event, {**docs, "products": docs["products"] + [course], "offers": docs["offers"] + [room_offer]}

    def test_room_offer(self):
        event, docs = self._with_room([price("c_std", 19900)])
        result = webinar_readiness(event, mode="test", now=NOW, recording_check=THERE, **docs)
        self.assertTrue(result["ready"], result)
        self.assertTrue(check(result, "room_offer")["ok"])

        missing = webinar_readiness(event, mode="test", now=NOW, **{**docs, "offers": docs["offers"][:1]})
        self.assertIn("missing or archived in test mode", check(missing, "room_offer")["text"])

        archived = [docs["offers"][0], dict(docs["offers"][1], status="archived")]
        self.assertFalse(check(webinar_readiness(event, mode="test", now=NOW, **{**docs, "offers": archived}),
                               "room_offer")["ok"])

    def test_a_reveal_outside_the_recording(self):
        event, docs = self._with_room([price("c_std", 19900)])
        late = {**event, "room_offer": {**event["room_offer"], "appears_at_seconds": 3600}}
        line = check(webinar_readiness(late, mode="test", now=NOW, **docs), "room_offer")
        self.assertEqual((line["text"], line["step"]), ("The offer must appear before the recording ends.", 4))

    def test_the_clock(self):
        event, docs = self._with_room([price("c_std", 19900)], flash_minutes=10)
        line = check(webinar_readiness(event, mode="test", now=NOW, recording_check=THERE, **docs), "clock")
        self.assertFalse(line["ok"])
        self.assertEqual(line["product_id"], "p_course")
        self.assertEqual(line["fix"], "Add one, or switch the limited-time price off for this webinar.")

        event, docs = self._with_room([price("c_std", 19900), price("c_flash", 19900, "flash_sale")], flash_minutes=10)
        self.assertIn("not lower", check(webinar_readiness(event, mode="test", now=NOW, recording_check=THERE, **docs), "clock")["text"])

        event, docs = self._with_room([price("c_std", 19900), price("c_flash", 9900, "flash_sale")], flash_minutes=10)
        self.assertTrue(webinar_readiness(event, mode="test", now=NOW, recording_check=THERE, **docs)["ready"])

        event, docs = self._with_room([price("c_std", 19900), price("c_flash", 9900, "flash_sale")], flash_minutes=20)
        line = check(webinar_readiness(event, mode="test", now=NOW, recording_check=THERE, **docs), "room_offer")
        self.assertIn("must end before the recording does", line["text"])

    def test_the_other_mode_s_documents_are_not_this_mode_s(self):
        """The caller passes one mode. A webinar set up in test and published in live has nothing there."""
        result = webinar_readiness(event_doc(), mode="live", now=NOW, products=[], offers=[], pages=[], sites=[])
        self.assertEqual(check(result, "registration")["text"], "Registration is not set up in live mode.")

    def test_the_ledger_is_never_what_is_read(self):
        """`builder.resources` says what the builder made. The documents say what is true now."""
        lying = event_doc(builder={"resources": {"page": {"id": "pg_gone", "origin": "created", "done": True}}})
        self.assertEqual(ready(lying)["found"]["page_id"], "pg_1")
        self.assertFalse(ready(lying, pages=[])["ready"])

    def test_the_refusal_names_the_first_thing_to_fix(self):
        text = refusal_text(ready(event_doc(video_url=""), sites=[]))
        self.assertTrue(text.startswith("This webinar is not ready to publish. There is no recording yet."), text)
        self.assertTrue(text.endswith("(1 more thing to fix.)"), text)
        self.assertEqual(refusal_text(ready()), "")


def as_stored(value):
    """A document as DynamoDB hands it back: every number a `Decimal`."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {key: as_stored(item) for key, item in value.items()}
    if isinstance(value, list):
        return [as_stored(item) for item in value]
    return value


class StoredReadinessTests(ReadinessTests):
    """Every row again, on documents as the tables return them. The checklist is only ever asked about
    STORED documents, and the first webinar finished on DEV was told "The recording has no length" and
    that its room offer's timing was not a whole number: both were `Decimal` (2026-12-17). The fakes
    keep Python's own numbers, so nothing above could see it."""

    def setUp(self):
        real = webinar_readiness

        def on_stored(event, **inputs):
            plain = {key: inputs[key] for key in ("mode", "now", "recording_ready") if key in inputs}
            rows = {key: as_stored(value) for key, value in inputs.items() if key not in plain}
            return real(as_stored(event), **rows, **plain)

        patcher = mock.patch(f"{__name__}.webinar_readiness", on_stored)
        patcher.start()
        self.addCleanup(patcher.stop)


class DraftTests(unittest.TestCase):
    def test_status_is_draft_or_active_and_absent_means_active(self):
        validate_event(event_doc())
        validate_event(event_doc(status="active"))
        with self.assertRaises(DocumentValidationError):
            validate_event(event_doc(status="published"))
        self.assertTrue(is_draft(event_doc()))
        self.assertFalse(is_draft({k: v for k, v in event_doc().items() if k != "status"}))

    def test_a_draft_needs_only_a_title(self):
        validate_event({"schema_version": "1.0.0", "document_type": "event", "tenant_id": "t1", "event_id": "ev_w",
                        "title": "Untitled so far", "status": "draft", "builder": {"step": 1, "goal": "sell"}})
        with self.assertRaises(DocumentValidationError):
            validate_event({"schema_version": "1.0.0", "document_type": "event", "tenant_id": "t1",
                            "event_id": "ev_w", "title": "", "status": "draft"})

    # -- An unfinished schedule (§25.12). The builder saves the draft on leaving EVERY step, and its form
    #    holds a rule with no days chosen until the second one.
    UNFINISHED = {
        "no days": {"kind": "weekly_times", "timezone": "America/New_York", "days": [], "times": ["19:00"]},
        "no times": {"kind": "weekly_times", "timezone": "America/New_York", "days": [0], "times": []},
        "no first and last": {"kind": "every_n_hours", "timezone": "America/New_York", "hours": 2},
        "no time zone": {"kind": "weekly_times", "days": [0], "times": ["19:00"]},
        "nothing but its kind": {"kind": "weekly_times"},
    }

    def test_a_draft_is_saved_with_its_schedule_unfinished(self):
        for name, rule in self.UNFINISHED.items():
            with self.subTest(name):
                validate_event(event_doc(schedule=rule))

    def test_the_same_schedule_is_refused_on_anything_but_a_draft(self):
        """Activation, and every event from the Events editor (no `status`), are validated as before."""
        for name, rule in self.UNFINISHED.items():
            for label, document in (("active", event_doc(schedule=rule, status="active")),
                                    ("by hand", {k: v for k, v in event_doc(schedule=rule).items() if k != "status"})):
                with self.subTest(name, as_=label):
                    with self.assertRaises(DocumentValidationError):
                        validate_event(document)
        with self.assertRaisesRegex(DocumentValidationError, "at least one day"):
            validate_event(event_doc(schedule=self.UNFINISHED["no days"], status="active"))

    def test_what_a_draft_has_chosen_is_still_held_to_the_rules(self):
        """Unfinished is allowed; WRONG is not. The allowance is for what has not been answered yet."""
        zone = "America/New_York"
        wrong = {
            "a day that does not exist": {"kind": "weekly_times", "timezone": zone, "days": [7], "times": ["19:00"]},
            "a time that is not one, days still to choose": {"kind": "weekly_times", "timezone": zone, "days": [],
                                                             "times": ["25:00"]},
            "a zone that does not exist": {"kind": "weekly_times", "timezone": "Mars/Olympus", "days": [0],
                                           "times": ["19:00"]},
            "ends before it starts": {"kind": "weekly_times", "timezone": zone, "days": [], "times": ["19:00"],
                                      "starts_on": "2027-03-01", "ends_on": "2027-02-01"},
            "an interval that is not offered": {"kind": "every_n_hours", "timezone": zone, "hours": 5},
            "sessions that overlap": {"kind": "every_n_hours", "timezone": zone, "hours": 1, "first": "08:00",
                                      "last": "20:00"},
            "not a kind": {"kind": "fortnightly", "timezone": zone},
        }
        for name, rule in wrong.items():
            with self.subTest(name):
                with self.assertRaises(DocumentValidationError):
                    validate_event(event_doc(schedule=rule, duration_minutes=90))

    def test_nothing_that_reads_a_draft_trips_on_an_unfinished_schedule(self):
        from stripe_link.domain.events import occurrences, open_occurrences
        for name, rule in self.UNFINISHED.items():
            with self.subTest(name):
                draft = event_doc(schedule=rule)
                self.assertEqual(occurrences(draft), [])
                self.assertEqual(open_occurrences(draft, now=NOW), [])
                self.assertEqual(accepts_registration(draft, session_id(at("2027-01-04T19:00")), now=NOW)[0], False)
                line = check(ready(draft), "schedule")
                self.assertFalse(line["ok"], "the checklist still says the schedule is not finished")
                self.assertEqual(line["step"], 2)

    def test_a_draft_takes_no_registrations(self):
        start = at("2027-01-04T19:00")
        occurrence_id = session_id(start)
        self.assertEqual(ws.registration_decision(event_doc(status="active"), occurrence_id, None, now=NOW)[:2],
                         (True, "open"))
        self.assertEqual(ws.registration_decision(event_doc(), occurrence_id, None, now=NOW)[:2], (False, "closed"))
        dated = event_doc(schedule=None, occurrences=[
            {"occurrence_id": "o1", "starts_at": NOW + 86400, "timezone": "America/New_York", "status": "scheduled"}])
        self.assertEqual(accepts_registration(dated, "o1", now=NOW), (False, "closed"))
        self.assertEqual(accepts_registration({**dated, "status": "active"}, "o1", now=NOW), (True, "open"))

    def test_the_sweep_passes_a_draft_by(self):
        class Events(FakeDocumentRepository):
            def scan_type(self):
                return [dict(d) for d in self.documents.values()]

        events = Events("event_id")
        events.put(event_doc())
        touched = []

        class Sittings:
            def __getattr__(self, name):
                touched.append(name)
                raise AssertionError(f"a draft's sessions were read: {name}")

        event_reminders.handler({}, type("C", (), {"aws_request_id": "sweep"})(), events_repo=events,
                                leads_repo=FakeDocumentRepository("lead_id"), sittings=Sittings(),
                                now_fn=lambda: NOW, send_fn=lambda *a, **k: None,
                                renew_fn=lambda *a, **k: None, alert_fn=lambda *a, **k: None)
        self.assertEqual(touched, [])


class LedgerTests(unittest.TestCase):
    def ok(self, builder):
        validate_event(event_doc(builder=builder))

    def bad(self, builder):
        with self.assertRaises(DocumentValidationError):
            validate_event(event_doc(builder=builder))

    def test_shape(self):
        self.ok({"step": 4, "goal": "educate", "pending": {"registration": {"seat_limit": 0}},
                 "run": {"run_id": "run_1"},
                 "resources": {"registration_product": {"id": "p_reg", "origin": "created", "done": True},
                               "room_product": {"id": "p_course", "origin": "selected", "done": True},
                               "site_route": {"id": "s_1", "origin": "selected", "done": False, "slug": "/w"}}})
        self.bad("x")
        self.bad({"step": 7})
        self.bad({"goal": "profit"})
        self.bad({"pending": []})
        self.bad({"pending": {"blob": "x" * 30_000}})
        self.bad({"run": {}})
        self.bad({"resources": {"coupon": {"id": "c", "origin": "created"}}})
        self.bad({"resources": {"page": {"id": "", "origin": "created"}}})
        self.bad({"resources": {"page": {"id": "pg", "origin": "borrowed"}}})
        self.bad({"resources": {"page": {"id": "pg", "origin": "created", "name": "copied configuration"}}})
        self.bad({"configuration": {"anything": 1}})


class Events(FakeDocumentRepository):
    def scan_type(self):
        return [dict(d) for d in self.documents.values()]


class Saves(unittest.TestCase):
    def setUp(self):
        self.events = Events("event_id")
        self.leads = FakeDocumentRepository("lead_id")
        self.store = store_over(self.leads, self.events)
        self.docs = {"test": world(), "live": {"products": [], "offers": [], "pages": [], "sites": []}}
        self.recording = THERE

    def save(self, document, now=NOW, mode="test"):
        return handler({"httpMethod": "POST", "body": json.dumps(document), "resource": "/events",
                        "queryStringParameters": {"mode": mode}},
                       type("C", (), {"aws_request_id": "req"})(), events_repo=self.events, leads_repo=self.leads,
                       sittings=self.store, now_fn=lambda: now, notice_fn=lambda *a, **k: None,
                       republish_fn=lambda *a: None, expire_fn=lambda *a, **k: "left",
                       documents_for=lambda tenant, which: self.docs[which],
                       recording_check=lambda url: self.recording(url))

    def stored(self):
        return self.events.get("t1", "ev_w")

    @staticmethod
    def body(response):
        return json.loads(response["body"])


class PublishingTests(Saves):
    """Publishing is two writes: the event is made active (refused unless ready), then the page."""

    def test_a_draft_is_saved_with_nothing_but_a_title(self):
        response = self.save({"schema_version": "1.0.0", "document_type": "event", "tenant_id": "t1",
                              "event_id": "ev_w", "title": "Just a title", "status": "draft",
                              "builder": {"step": 1, "goal": "sell"}})
        self.assertEqual(response["statusCode"], 201)
        self.assertEqual(self.stored()["revision"], 1)

    def test_activation_is_refused_until_the_checklist_passes(self):
        self.assertEqual(self.save(event_doc(video_url=None))["statusCode"], 201)
        refused = self.save({**self.stored(), "status": "active"})
        body = self.body(refused)
        self.assertEqual((refused["statusCode"], body["error"]), (409, "webinar_not_ready"))
        self.assertIn("There is no recording yet.", body["message"])
        self.assertFalse(body["readiness"]["ready"])
        self.assertEqual(self.stored()["status"], "draft")
        self.assertEqual(self.stored()["revision"], 1, "a refused activation writes nothing")

        self.assertEqual(self.save({**self.stored(), "video_url": VIDEO})["statusCode"], 201)
        self.assertEqual(self.save({**self.stored(), "status": "active"})["statusCode"], 201)
        self.assertEqual(self.stored()["status"], "active")

    def test_a_draft_with_an_unfinished_schedule_is_saved_and_cannot_be_made_active(self):
        unfinished = {"kind": "weekly_times", "timezone": "America/New_York", "days": [], "times": ["19:00"]}
        self.assertEqual(self.save(event_doc(schedule=unfinished, builder={"step": 2, "goal": "sell"}))["statusCode"], 201)
        self.assertEqual(self.stored()["schedule"]["days"], [])
        for label, attempt in (("made active", {**self.stored(), "status": "active"}),
                               ("status left out", {k: v for k, v in self.stored().items() if k != "status"})):
            with self.subTest(label):
                refused = self.save(attempt)
                self.assertGreaterEqual(refused["statusCode"], 400)
                self.assertIn("at least one day", self.body(refused)["message"])
                self.assertEqual(self.stored()["status"], "draft")
                self.assertEqual(self.stored()["revision"], 1, "a refused activation writes nothing")
        finished = {**unfinished, "days": [0, 2, 4]}
        self.assertEqual(self.save({**self.stored(), "schedule": finished})["statusCode"], 201)
        self.assertEqual(self.save({**self.stored(), "status": "active"})["statusCode"], 201)

    def test_leaving_the_status_out_does_not_make_a_draft_active_unchecked(self):
        """Absent means active. A save of a stored draft without the field is an activation, and is asked
        the checklist's question like any other."""
        self.assertEqual(self.save(event_doc(video_url=None))["statusCode"], 201)
        refused = self.save({k: v for k, v in self.stored().items() if k != "status"})
        self.assertEqual((refused["statusCode"], self.body(refused)["error"]), (409, "webinar_not_ready"))
        self.assertEqual(self.stored()["status"], "draft")

    def test_activation_is_checked_in_the_mode_being_published(self):
        self.save(event_doc())
        refused = self.save({**self.stored(), "status": "active"}, mode="live")
        self.assertEqual(self.body(refused)["error"], "webinar_not_ready")
        self.assertIn("live mode", self.body(refused)["message"])

    def test_a_webinar_cannot_be_created_already_active_around_the_check(self):
        self.docs["test"] = world(pages=[])
        refused = self.save(event_doc(status="active"))
        self.assertEqual(self.body(refused)["error"], "webinar_not_ready")
        self.assertIsNone(self.stored())

    def test_an_active_webinar_stays_editable_when_it_stops_being_ready(self):
        """The checklist guards the DOOR. A live webinar whose last session has passed can still be
        edited -- that is how its tenant adds the next one."""
        self.save(event_doc())
        self.save({**self.stored(), "status": "active"})
        self.docs["test"] = world(sites=[])
        self.assertEqual(self.save({**self.stored(), "title": "Renamed"})["statusCode"], 201)

    def test_an_event_from_the_events_editor_is_never_asked(self):
        by_hand = {k: v for k, v in event_doc(video_url=None).items() if k != "status"}
        self.docs["test"] = {"products": [], "offers": [], "pages": [], "sites": []}
        self.assertEqual(self.save(by_hand)["statusCode"], 201)
        self.assertEqual(self.save({**self.stored(), "title": "Still by hand"})["statusCode"], 201)

    def test_back_to_draft_is_refused_while_its_page_is_published(self):
        self.save(event_doc())
        self.save({**self.stored(), "status": "active"})
        self.docs["test"]["pages"][0]["status"] = "published"
        refused = self.save({**self.stored(), "status": "draft"})
        self.assertEqual((refused["statusCode"], self.body(refused)["error"]), (409, "webinar_page_published"))
        self.docs["test"]["pages"][0]["status"] = "draft"
        self.assertEqual(self.save({**self.stored(), "status": "draft"})["statusCode"], 201)

    def test_a_page_published_in_the_other_mode_also_holds_it(self):
        self.save(event_doc())
        self.save({**self.stored(), "status": "active"})
        self.docs["live"] = world(pages=[dict(world()["pages"][0], status="published")])
        self.assertEqual(self.body(self.save({**self.stored(), "status": "draft"}))["error"], "webinar_page_published")

    def test_back_to_draft_is_refused_while_people_are_booked(self):
        self.save(event_doc())
        self.save({**self.stored(), "status": "active"})
        start = at("2027-01-04T19:00")
        lead = {"tenant_id": "t1", "lead_id": "lead_1", "event_id": "ev_w", "occurrence_id": session_id(start),
                "fields": {"email": "a@x.co"}, "email_normalized": "a@x.co", "stripe_mode": "test", "status": "new",
                "created_at": NOW, "attend_token": "tok", "page_url": "https://shop.example/w"}
        ws.register(self.store, tenant_id="t1", mode="test", event=self.stored(),
                    occurrence={"occurrence_id": session_id(start), "starts_at": start, "timezone": "America/New_York"},
                    lead=lead, now=NOW)
        refused = self.save({**self.stored(), "status": "draft"})
        self.assertEqual((refused["statusCode"], self.body(refused)["error"]), (409, "webinar_has_registrants"))
        self.assertEqual(self.stored()["status"], "active")

    def _book_one(self):
        start = at("2027-01-04T19:00")
        lead = {"tenant_id": "t1", "lead_id": "lead_1", "event_id": "ev_w", "occurrence_id": session_id(start),
                "fields": {"email": "a@x.co"}, "email_normalized": "a@x.co", "stripe_mode": "test", "status": "new",
                "created_at": NOW, "attend_token": "tok", "page_url": "https://shop.example/w"}
        ws.register(self.store, tenant_id="t1", mode="test", event=self.stored(),
                    occurrence={"occurrence_id": session_id(start), "starts_at": start, "timezone": "America/New_York"},
                    lead=lead, now=NOW)

    def test_people_booked_is_the_first_refusal_even_while_the_page_is_published(self):
        """The dashboard's Unpublish rests on this order (plan §25.21, D7). It offers the event as a draft
        BEFORE it touches the page; "people are booked" must be what it hears then, or it would go on to
        take down a page registrants hold a link to. And the refused save writes nothing."""
        self.save(event_doc())
        self.save({**self.stored(), "status": "active"})
        self.docs["test"]["pages"][0]["status"] = "published"
        self._book_one()
        before = json.dumps(self.stored(), sort_keys=True, default=str)
        refused = self.save({**self.stored(), "status": "draft"})
        self.assertEqual((refused["statusCode"], self.body(refused)["error"]), (409, "webinar_has_registrants"))
        self.assertIn("1 registration on sessions that have not finished", self.body(refused)["message"])
        self.assertEqual(json.dumps(self.stored(), sort_keys=True, default=str), before)
        self.assertEqual(self.docs["test"]["pages"][0]["status"], "published")

    def test_with_nobody_booked_the_published_page_is_what_is_named_and_nothing_is_written(self):
        """The answer that tells the dashboard it may go on: nobody is booked, the page is in the way."""
        self.save(event_doc())
        self.save({**self.stored(), "status": "active"})
        self.docs["test"]["pages"][0]["status"] = "published"
        before = json.dumps(self.stored(), sort_keys=True, default=str)
        refused = self.save({**self.stored(), "status": "draft"})
        self.assertEqual(self.body(refused)["error"], "webinar_page_published")
        self.assertEqual(json.dumps(self.stored(), sort_keys=True, default=str), before)

    def test_a_registration_after_the_page_came_down_still_refuses_the_event(self):
        """The race the dashboard recovers from: asked, clear; page down; somebody registers; refused."""
        self.save(event_doc())
        self.save({**self.stored(), "status": "active"})
        self.docs["test"]["pages"][0]["status"] = "published"
        self.assertEqual(self.body(self.save({**self.stored(), "status": "draft"}))["error"], "webinar_page_published")
        self.docs["test"]["pages"][0]["status"] = "draft"
        self._book_one()
        refused = self.save({**self.stored(), "status": "draft"})
        self.assertEqual(self.body(refused)["error"], "webinar_has_registrants")
        self.assertEqual(self.stored()["status"], "active")

    def test_the_readiness_route_answers_for_the_dashboard_s_mode(self):
        self.save(event_doc())

        def ask(mode):
            response = handler({"httpMethod": "GET", "resource": "/events/{event_id}/readiness",
                                "pathParameters": {"event_id": "ev_w"},
                                "queryStringParameters": {"tenant_id": "t1", "mode": mode}},
                               type("C", (), {"aws_request_id": "req"})(), events_repo=self.events,
                               leads_repo=self.leads, sittings=self.store, now_fn=lambda: NOW,
                               documents_for=lambda tenant, which: self.docs[which], recording_check=THERE)
            return response["statusCode"], json.loads(response["body"])

        status, body = ask("test")
        self.assertEqual(status, 200)
        self.assertTrue(body["ready"])
        self.assertEqual((body["event_status"], body["published"], body["mode"]), ("draft", False, "test"))
        self.assertEqual(body["page"]["page_id"], "pg_1")
        self.assertEqual(body["site"], {"site_id": "s_1", "name": "My website"})
        self.assertFalse(ask("live")[1]["ready"])
        # "Published" is derived from the two documents and stored nowhere.
        self.save({**self.stored(), "status": "active"})
        self.assertFalse(ask("test")[1]["published"], "event active, page still a draft")
        self.docs["test"]["pages"][0]["status"] = "published"
        self.assertTrue(ask("test")[1]["published"])


class TwoTabsTests(Saves):
    def running(self, run_id="run_a", **extra):
        return {**self.stored(), "builder": {"step": 6, "run": {"run_id": run_id}, **extra}}

    def test_a_stale_tab_s_ledger_save_is_refused(self):
        self.save(event_doc(builder={"step": 1}))
        mine = self.stored()
        self.assertEqual(self.save({**mine, "builder": {"step": 2}})["statusCode"], 201)      # the other tab
        refused = self.save({**mine, "builder": {"step": 3}})
        self.assertEqual((refused["statusCode"], self.body(refused)["error"]), (409, "event_changed"))
        self.assertEqual(self.stored()["builder"]["step"], 2)

    def test_two_tabs_cannot_both_run_creation(self):
        self.save(event_doc(builder={"step": 6}))
        both = self.stored()                                                # both tabs read the same copy
        self.assertEqual(self.save({**both, "builder": {"step": 6, "run": {"run_id": "run_a"}}})["statusCode"], 201)
        second = self.save({**both, "builder": {"step": 6, "run": {"run_id": "run_b"}}})
        self.assertEqual(second["statusCode"], 409)
        self.assertEqual(self.stored()["builder"]["run"]["run_id"], "run_a")
        # ...and a second tab that reloaded, so its copy is current, is told a run is in progress.
        reloaded = self.save(self.running("run_b"))
        body = self.body(reloaded)
        self.assertEqual((reloaded["statusCode"], body["error"]), (409, "creation_in_progress"))
        self.assertEqual(body["lease_until"], NOW + webinar_builder.RUN_LEASE_SECONDS)
        # A save with no run at all is another tab too.
        self.assertEqual(self.body(self.save({**self.stored(), "builder": {"step": 2}}))["error"],
                         "creation_in_progress")

    def test_the_lease_is_the_server_s_clock_and_each_step_renews_it(self):
        self.save(event_doc())
        self.save({**self.stored(), "builder": {"run": {"run_id": "run_a", "lease_until": 9_999_999_999}}})
        self.assertEqual(self.stored()["builder"]["run"]["lease_until"], NOW + webinar_builder.RUN_LEASE_SECONDS)
        self.save(self.running("run_a", resources={"page": {"id": "pg_1", "origin": "created", "done": True}}),
                  now=NOW + 60)
        self.assertEqual(self.stored()["builder"]["run"]["lease_until"], NOW + 60 + webinar_builder.RUN_LEASE_SECONDS)

    def test_a_run_whose_tab_was_closed_can_be_taken_over_once_its_lease_has_expired(self):
        self.save(event_doc())
        self.save(self.running("run_a"))
        early = self.save(self.running("run_b"), now=NOW + webinar_builder.RUN_LEASE_SECONDS - 1)
        self.assertEqual(self.body(early)["error"], "creation_in_progress")
        late = self.save(self.running("run_b"), now=NOW + webinar_builder.RUN_LEASE_SECONDS + 1)
        self.assertEqual(late["statusCode"], 201)
        self.assertEqual(self.stored()["builder"]["run"]["run_id"], "run_b")

    def test_finishing_gives_the_run_back(self):
        self.save(event_doc())
        self.save(self.running("run_a"))
        # Leaving the run out is not finishing it: that is what another tab's save looks like.
        self.assertEqual(self.body(self.save({**self.stored(), "builder": {"step": 6}}))["error"],
                         "creation_in_progress")
        # Somebody else's run id cannot finish it either.
        other = {**self.stored(), "builder": {"step": 6, "run": {"run_id": "run_b", "done": True}}}
        self.assertEqual(self.body(self.save(other))["error"], "creation_in_progress")
        mine = {**self.stored(), "builder": {"step": 6, "run": {"run_id": "run_a", "done": True}}}
        self.assertEqual(self.save(mine)["statusCode"], 201)
        self.assertNotIn("run", self.stored()["builder"])
        self.assertIsNone(webinar_builder.active_run(self.stored(), now=NOW))
        self.assertEqual(self.save({**self.stored(), "builder": {"step": 2}})["statusCode"], 201)


class RecordingReadinessTests(unittest.TestCase):
    """A recording that is not there must not pass the checklist (§25.13). On DEV, 2026-12-17, the
    builder's player was given an address 12 seconds before the file existed; nothing on the server
    would have noticed if that had been published."""

    def line(self, state=None, **event):
        asked = []

        def check(url):
            asked.append(url)
            if isinstance(state, Exception):
                raise state
            return state

        result = ready(event_doc(**event), recording_check=check if state is not None else None)
        return result, check_line(result), asked

    def test_a_recording_that_answers_is_ready_and_says_its_length_to_the_second(self):
        result, line, asked = self.line("ok", duration_seconds=3422, duration_minutes=58)
        self.assertTrue(result["ready"])
        self.assertEqual((line["text"], asked), ("Recording ready, 57:02", [VIDEO]))
        self.assertNotIn("warning", line)

    def test_a_recording_that_is_not_there_blocks(self):
        for state, code in (("missing", "recording_missing"), ("not_video", "recording_not_video")):
            with self.subTest(state):
                result, line, _ = self.line(state)
                self.assertFalse(result["ready"])
                self.assertEqual((line["ok"], line["code"], line["step"]), (False, code, 2))
                self.assertNotIn("temporary", line, "a permanent problem is not called a passing one")

    def test_a_check_that_got_no_answer_blocks_and_is_said_to_be_temporary(self):
        for name, state in (("no answer", "unavailable"), ("the check broke", RuntimeError("boom")),
                            ("an answer nobody defined", "fine, probably")):
            with self.subTest(name):
                result, line, _ = self.line(state)
                self.assertFalse(result["ready"])
                self.assertEqual((line["code"], line["temporary"]), ("recording_unverified", True))
                self.assertIn("could not be checked", line["text"])
                self.assertIn("Try again", line["fix"])

    def test_leaving_the_check_out_is_not_a_pass(self):
        result, line, _ = self.line(None)
        self.assertFalse(result["ready"])
        self.assertEqual(line["code"], "recording_unverified")

    def test_a_recording_on_another_site_is_never_fetched_and_passes_with_a_warning(self):
        result, line, asked = self.line("missing", video_url=ELSEWHERE)
        self.assertEqual(asked, [], "the server does not fetch an address a tenant typed")
        self.assertTrue(result["ready"])
        self.assertIn("another site", line["text"])
        self.assertIn("has not checked", line["warning"])

    def test_the_other_recording_lines_are_decided_before_anything_is_asked(self):
        for name, event in (("none", {"video_url": ""}), ("not a video file", {"video_url": VIDEO[:-4] + ".pdf"})):
            with self.subTest(name):
                result, line, asked = self.line("ok", **event)
                self.assertEqual((line["ok"], asked), (False, []))


class RecordingBlocksPublishing(Saves):
    def test_activation_is_refused_while_the_recording_is_not_there_and_goes_through_once_it_is(self):
        self.assertEqual(self.save(event_doc())["statusCode"], 201)
        for state, said in (("missing", "not available at its address"), ("unavailable", "could not be checked")):
            with self.subTest(state):
                self.recording = lambda url, state=state: state
                refused = self.save({**self.stored(), "status": "active"})
                self.assertEqual((refused["statusCode"], self.body(refused)["error"]), (409, "webinar_not_ready"))
                self.assertIn(said, self.body(refused)["message"])
                self.assertEqual(self.stored()["status"], "draft")
        self.recording = THERE
        self.assertEqual(self.save({**self.stored(), "status": "active"})["statusCode"], 201)

    def test_a_draft_is_saved_whatever_the_recording_is_doing(self):
        """The check guards publishing. A draft is saved while its recording is still being processed."""
        self.recording = lambda url: "missing"
        self.assertEqual(self.save(event_doc())["statusCode"], 201)
        self.assertEqual(self.save({**self.stored(), "title": "Renamed"})["statusCode"], 201)

    def test_the_checklist_the_screen_reads_carries_the_same_answer(self):
        self.save(event_doc())
        self.recording = lambda url: "unavailable"
        response = handler({"httpMethod": "GET", "resource": "/events/{event_id}/readiness",
                            "pathParameters": {"event_id": "ev_w"}, "queryStringParameters": {"mode": "test", "tenant_id": "t1"}},
                           type("C", (), {"aws_request_id": "req"})(), events_repo=self.events, leads_repo=self.leads,
                           sittings=self.store, now_fn=lambda: NOW, documents_for=lambda tenant, which: self.docs[which],
                           recording_check=lambda url: self.recording(url))
        body = self.body(response)
        self.assertEqual(response["statusCode"], 200, body)
        self.assertEqual(check_line(body)["temporary"], True)


class PagePublishGateTests(unittest.TestCase):
    """A page cannot be published around the webinar's own publish from the Landing Pages screen."""

    def setUp(self):
        self.pages = FakeDocumentRepository("page_id")
        self.repos = {"offers": FakeDocumentRepository("offer_id"), "products": FakeDocumentRepository("product_id"),
                      "events": FakeDocumentRepository("event_id"), "sites": FakeDocumentRepository("site_id")}
        docs = world()
        for name, id_field in (("offers", "offer_id"), ("products", "product_id"), ("sites", "site_id")):
            for row in docs[name]:
                self.repos[name].put(row)
        self.page = page_doc(status="published")

    def refusal(self, event=None):
        if event is not None:
            self.repos["events"].put(event)
        return pages_handler.webinar_publish_refusal(self.page, self.pages, "test", repositories=self.repos,
                                                     recording_check=getattr(self, "recording", THERE))

    def test_a_draft_webinar_s_page_is_refused(self):
        refusal = self.refusal(event_doc())
        self.assertEqual(refusal["code"], "webinar_is_draft")
        self.assertIn("still a draft", refusal["message"])
        self.assertIn("Build a newsletter", refusal["message"])

    def test_an_active_webinar_that_is_ready_publishes(self):
        self.assertIsNone(self.refusal(event_doc(status="active")))

    def test_a_page_is_not_published_over_a_recording_that_is_not_there(self):
        self.recording = lambda url: "missing"
        refusal = self.refusal(event_doc(status="active"))
        self.assertEqual(refusal["code"], "webinar_not_ready")
        self.assertIn("not available at its address", refusal["message"])

    def test_an_active_webinar_that_is_not_ready_is_refused_with_the_checklist(self):
        refusal = self.refusal(event_doc(status="active", video_url=""))
        self.assertEqual(refusal["code"], "webinar_not_ready")
        self.assertFalse(refusal["extra"]["readiness"]["ready"])

    def test_the_page_being_saved_is_the_page_that_is_judged(self):
        """The stored copy may not exist yet, or may be the draft this save replaces."""
        self.pages.put({**self.page, "status": "archived"})
        self.assertIsNone(self.refusal(event_doc(status="active")))

    def test_a_hand_configured_event_publishes_as_it_always_has(self):
        by_hand = {k: v for k, v in event_doc(video_url="").items() if k != "status"}
        self.assertIsNone(self.refusal(by_hand))

    def test_a_page_with_no_webinar_is_not_asked(self):
        self.repos["offers"].put({"tenant_id": "t1", "offer_id": "o_shop", "status": "active",
                                  "purchase_opportunities": [opportunity("p_shop", "x")]})
        self.repos["products"].put(product("p_shop"))
        self.page["offer_id"] = "o_shop"
        self.assertIsNone(self.refusal(event_doc()))
        self.assertIsNone(pages_handler.webinar_publish_refusal({"tenant_id": "t1", "page_id": "pg_2"},
                                                                self.pages, "test", repositories=self.repos))

    def test_only_becoming_published_is_asked(self):
        self.assertTrue(pages_handler._becomes_published(None, {"status": "published"}))
        self.assertTrue(pages_handler._becomes_published({"status": "draft"}, {"status": "published"}))
        self.assertFalse(pages_handler._becomes_published({"status": "published"}, {"status": "published"}))
        self.assertFalse(pages_handler._becomes_published({"status": "published"}, {"status": "draft"}))

    def test_the_save_itself_is_refused_and_nothing_is_written(self):
        gate = lambda document, repository, mode: {"code": "webinar_is_draft", "message": "still a draft"}   # noqa: E731
        document = {"schema_version": "2026-05-29", "document_type": "page", "tenant_id": "t1", "page_id": "pg_9",
                    "name": "W", "status": "published", "offer_id": "o_reg", "route": {"slug": "w"},
                    "theme": {"template": "universal_bundle", "preset": "clean-slate"},
                    "sections": [{"id": "hero", "type": "hero"}], "revision": 1}
        with mock.patch.object(pages_handler, "require_capability", lambda *a, **k: None):
            response = pages_handler.handler({"httpMethod": "POST", "body": json.dumps(document)}, None,
                                             repository=self.pages, webinar_gate=gate)
        self.assertEqual((response["statusCode"], json.loads(response["body"])["error"]), (409, "webinar_is_draft"))
        self.assertIsNone(self.pages.get("t1", "pg_9"))

    def test_without_its_tables_the_gate_guesses_nothing(self):
        with mock.patch.dict(os.environ, {"OFFERS_TABLE": "", "PRODUCTS_TABLE": "", "EVENTS_TABLE": ""}):
            self.assertIsNone(pages_handler.webinar_publish_refusal(self.page, self.pages, "test"))


if __name__ == "__main__":
    unittest.main()
