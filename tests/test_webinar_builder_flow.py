"""The Webinar Builder's dashboard half (plans/WEBINAR_SALES.md §8, the P5 acceptance list of §11).

`dashboard/src/composables/webinarBuilder.js` holds every decision the builder makes: the documents it
writes, the order it writes them in, what a retry repeats, how publishing is ordered, what reopening
reads, what deleting keeps. It is run here in Node, unmodified, against an in-memory stand-in for the
endpoints (tests/webinar_builder_harness.mjs). The offer and page documents it produces are then given
to the server's own validators, so "the same document the native editor produces" is checked, not said.

The server's half -- the ledger's shape, the run lease, readiness, the publish gate -- is
tests/test_webinar_builder_backend.py; Stripe never duplicating is tests/test_product_sync_no_duplicates.py.
"""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import unittest

from handlers.events import handler as events_handler
from stripe_link.domain.documents import validate_event
from stripe_link.domain.webinar_builder import with_run_lease
from stripe_link.domain.documents import validate_offer_document as _validate_offer, validate_page_document
from tests.fakes import FakeDocumentRepository
from tests.registration_fixtures import store_over

ROOT = pathlib.Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
RULES = json.loads((ROOT / "src/stripe_link/composition_rules.json").read_text(encoding="utf-8"))
EVENT = "ev_1"          # the first id a new builder mints

COURSE = {
    "product_id": "p_course", "name": "Newsletter Masterclass", "description": "The whole method.",
    "product_intent": "transaction", "product_type": "digital", "images": ["https://cdn.example.com/a/course/medium.webp"],
    "prices": [
        {"price_id": "pr_std", "context": "standard", "unit_amount": 19900, "currency": "usd"},
        {"price_id": "pr_flash", "context": "flash_sale", "unit_amount": 9900, "currency": "usd"},
        {"price_id": "pr_post", "context": "post_registration", "unit_amount": 4900, "currency": "usd"},
    ],
}
PLAIN = {"product_id": "p_plain", "name": "Workbook", "product_intent": "transaction", "product_type": "digital",
         "prices": [{"price_id": "pr_plain", "context": "standard", "unit_amount": 2900, "currency": "usd"}]}

# What a tenant has answered by the Review step. The days are step 2's answer: a new webinar has none,
# and tests that are about an UNFINISHED webinar (IncrementalDraftTests) start without them.
BASE = {"form.title": "Build a newsletter", "form.video_url": "https://cdn.example.com/v/a.mp4",
        "form.rule.days": [0, 2, 4], "answers.page.site_id": "site_1"}
POST = {"answers.post.enabled": True, "answers.post.product_id": "p_course", "answers.post.origin": "selected"}
ROOM = {"answers.room.enabled": True, "answers.room.product_id": "p_course", "answers.room.origin": "selected",
        "answers.room.minutes": 45, "answers.room.flash_minutes": 10}
CUSTOM_IMAGE = "https://cdn.example.com/a/own/custom_1600x1200_ab12.webp"


def validate_offer_document(offer):
    """As the offers endpoint validates it: a new offer arrives with no name and no slug, and the endpoint
    derives both (handlers/offers.py) before the document is checked."""
    _validate_offer({**offer, "name": offer.get("name") or "Derived by the server",
                     "slug": offer.get("slug") or "derived-by-the-server"})


def run(steps, *, products=(COURSE, PLAIN), not_ready=False):
    payload = {
        "steps": steps, "not_ready": not_ready,
        "products": {row["product_id"]: row for row in products},
        "rules": {"sections": RULES["offer_types"]["lead_event"]["sections"],
                  "sectionDefaults": RULES.get("section_defaults") or {}},
    }
    done = subprocess.run([NODE, str(ROOT / "tests/webinar_builder_harness.mjs")], input=json.dumps(payload),
                          capture_output=True, text=True, check=False, cwd=ROOT)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    crashes = [row["crash"] for row in out["errors"] if row.get("crash")]
    assert not crashes, crashes[0]
    # EVERY event the builder sent, in every test in this file, is a document the server's own validator
    # takes. The stand-in endpoint checks only the revision and the run lease; without this a document
    # the real endpoint refuses passes here (it did: step 1's draft, plan §25.12).
    for number, body in enumerate(out["world"]["saves"], 1):
        try:
            # As handlers/events.py does it: the run mark is stamped (or, on the run's last save, removed)
            # and the result is what is validated.
            validate_event(with_run_lease(None, json.loads(json.dumps(body)), now=1_800_000_000))
        except Exception as exc:  # noqa: BLE001
            raise AssertionError(f"event save {number} (step {body.get('builder', {}).get('step')}, "
                                 f"status {body.get('status')}) is refused by the server: {exc}") from exc
    return out


def replayed(saves, *, now=1_800_000_000):
    """Give the builder's event saves, in order, to the REAL events handler over in-memory tables.
    Returns each answer as (status code, body)."""
    class Events(FakeDocumentRepository):
        def scan_type(self):
            return [dict(d) for d in self.documents.values()]

    events, leads = Events("event_id"), FakeDocumentRepository("lead_id")
    store = store_over(leads, events)
    empty = {"products": [], "offers": [], "pages": [], "sites": []}
    answers = []
    for body in saves:
        response = events_handler(
            {"httpMethod": "POST", "body": json.dumps(body), "resource": "/events", "queryStringParameters": {"mode": "test"}},
            type("C", (), {"aws_request_id": "req"})(), events_repo=events, leads_repo=leads, sittings=store,
            now_fn=lambda: now, notice_fn=lambda *a, **k: None, republish_fn=lambda *a: None,
            expire_fn=lambda *a, **k: "left", documents_for=lambda tenant, which: empty)
        answers.append((response["statusCode"], json.loads(response["body"])))
    return answers


def created(*sets, extra=()):
    changes = {}
    for one in (BASE, *sets):
        changes.update(one)
    return [{"do": "new", "set": changes}, {"do": "create"}, *extra]


def offers(world, intent):
    return [row for row in world["offers"].values() if row["product_intent"] == intent]


@unittest.skipUnless(NODE, "node is not installed")
class CreationTests(unittest.TestCase):
    def test_neither_either_and_both_offers_each_make_a_valid_webinar(self):
        cases = {"neither": (), "after registering": (POST,), "in the room": (ROOM,), "both": (POST, ROOM)}
        for name, sets in cases.items():
            with self.subTest(name):
                out = run(created(*sets))
                self.assertEqual(out["errors"], [])
                world = out["world"]
                (registration,) = offers(world, "lead_gen")
                validate_offer_document(registration)
                stages = [row["stage"] for row in registration["purchase_opportunities"]]
                self.assertEqual(stages, ["landing", "post_registration"] if POST in sets else ["landing"])
                self.assertEqual(len(offers(world, "transaction")), 1 if ROOM in sets else 0)
                event = world["events"][EVENT]
                if ROOM in sets:
                    (room,) = offers(world, "transaction")
                    validate_offer_document(room)
                    self.assertEqual(event["room_offer"], {"offer_id": room["offer_id"], "appears_at_seconds": 2700,
                                                           "flash_minutes": 10})
                    # Only the standard context: the limited-time price is the room's to choose, not a link's.
                    self.assertEqual(room["eligibility"]["allowed_price_contexts"], ["standard"])
                    self.assertEqual([row["price_id"] for row in room["items"]], ["pr_std"])
                else:
                    self.assertNotIn("room_offer", event)
                (page,) = world["pages"].values()
                validate_page_document(page)
                self.assertEqual(page["offer_id"], registration["offer_id"])
                kinds = [row["type"] for row in page["sections"]]
                self.assertEqual("post_registration_offer" in kinds, POST in sets)
                self.assertIn("event_date", kinds)
                self.assertEqual(list(world["routes"].values()), ["/build-a-newsletter"])

    def test_the_registration_product_registers_people_for_this_webinar(self):
        world = run(created())["world"]
        (product,) = [row for row in world["products"].values() if row.get("product_intent") == "lead_gen"]
        self.assertEqual(product["lead_capture"], {"action": "register_event", "event_id": EVENT})
        self.assertEqual(product["name"], "Build a newsletter")

    def test_creation_publishes_nothing(self):
        world = run(created(POST, ROOM))["world"]
        self.assertEqual(world["events"][EVENT]["status"], "draft")
        self.assertEqual([row["status"] for row in world["pages"].values()], ["draft"])

    def test_an_existing_product_is_never_rewritten_and_is_marked_existing(self):
        out = run(created(POST, ROOM, extra=[{"do": "review"}]))
        self.assertEqual(out["world"]["products"]["p_course"], COURSE)
        self.assertNotIn("POST /products p_course", out["world"]["calls"])
        ledger = out["world"]["events"][EVENT]["builder"]["resources"]
        self.assertEqual(ledger["room_product"], {"id": "p_course", "origin": "selected", "done": True})
        self.assertEqual(ledger["registration_product"]["origin"], "created")
        lines = {row["key"]: row["origin"] for row in out["results"]["review"]["lines"]}
        self.assertEqual(lines["room_product"], "Existing")
        self.assertEqual(lines["registration_offer"], "New")

    def test_a_product_made_in_the_product_wizard_is_recorded_as_the_builders(self):
        out = run(created(ROOM, {"answers.room.origin": "created"}))
        self.assertEqual(out["world"]["events"][EVENT]["builder"]["resources"]["room_product"]["origin"], "created")

    def test_the_ids_are_in_the_ledger_before_anything_is_created(self):
        calls = run(created(POST, ROOM))["world"]["calls"]
        first_write = next(i for i, line in enumerate(calls) if line.startswith("POST") and "/events" not in line)
        self.assertEqual(calls[0], "POST /events")
        self.assertLess(0, first_write)

    def test_when_creation_is_finished_the_unfinished_answers_leave_the_ledger(self):
        ledger = run(created(POST, ROOM))["world"]["events"][EVENT]["builder"]
        self.assertNotIn("pending", ledger)
        self.assertNotIn("run", ledger)
        self.assertEqual(set(ledger["resources"]), {"registration_product", "post_registration_product", "room_product",
                                                    "registration_offer", "room_offer", "page", "site_route"})

    def test_a_room_product_with_no_limited_time_price_is_said_in_the_review(self):
        out = run([{"do": "new", "set": {**BASE, **ROOM, "answers.room.product_id": "p_plain"}}, {"do": "review"}])
        row = next(row for row in out["results"]["review"]["rows"] if row["key"] == "room")
        self.assertIn("$29", row["lines"][1])
        self.assertNotIn("for 10 minutes", row["lines"][1])


@unittest.skipUnless(NODE, "node is not installed")
class DraftTests(unittest.TestCase):
    def test_a_draft_saved_on_leaving_each_step_resumes_there(self):
        for step in range(1, 7):
            with self.subTest(step=step):
                out = run([{"do": "new", "set": {**BASE, **POST, "answers.button_label": "Save my seat", "step": step,
                                                 "answers.post.image": "custom", "answers.post.image_url": CUSTOM_IMAGE}},
                           {"do": "save"}, {"do": "open"}])
                self.assertEqual(out["errors"], [])
                state = out["states"]["a"]
                self.assertEqual(state["step"], step)
                self.assertEqual(state["form"]["title"], "Build a newsletter")
                self.assertEqual(state["answers"]["button_label"], "Save my seat")
                self.assertEqual(state["answers"]["post"]["image_url"], CUSTOM_IMAGE)
                self.assertEqual(out["world"]["events"][EVENT]["status"], "draft")
                # A draft is an event and nothing else.
                self.assertEqual(out["world"]["offers"], {})
                self.assertEqual(out["world"]["pages"], {})

    def test_a_step_says_what_it_still_needs(self):
        out = run([{"do": "new", "set": {"answers.post.enabled": True}},
                   {"do": "problem", "step": 1, "as": "title"}, {"do": "problem", "step": 4, "as": "sales"},
                   {"do": "problem", "step": 5, "as": "page"},
                   {"do": "set", "set": {**ROOM, "answers.post.enabled": False, "answers.room.minutes": 55}},
                   {"do": "problem", "step": 4, "as": "clock"}])
        self.assertIn("title", out["results"]["title"])
        self.assertIn("after registration", out["results"]["sales"])
        self.assertIn("Site", out["results"]["page"])
        self.assertIn("must end before the recording", out["results"]["clock"])


TITLE = {"form.title": "Digital Marketing Masterclass"}
SCHEDULE = {"form.rule.days": [1, 3]}
SITE = {"answers.page.site_id": "site_1"}
NEXT = {"do": "next"}


@unittest.skipUnless(NODE, "node is not installed")
class IncrementalDraftTests(unittest.TestCase):
    """A webinar is filled in one step at a time and saved as a draft on the way (§8.2). Each step asks
    for what IT needs and nothing a later step will ask; a draft may be left unfinished on any step.

    The defect this class exists for (§25.12, found in the signed-in walkthrough, 2026-12-17): Continue
    on step 1 answered "Choose at least one day of the week." -- step 2's question, asked by the server
    of a draft that had not reached step 2. Every document sent here is replayed through the real
    events handler, because the stand-in endpoint that the other tests save to had accepted it.
    """

    def accepted(self, out):
        answers = replayed(out["world"]["saves"])
        self.assertEqual([status for status, _body in answers], [201] * len(out["world"]["saves"]),
                         [body.get("message") for status, body in answers if status != 201])
        return answers

    def test_step_one_continues_on_a_title_alone(self):
        out = run([{"do": "new", "set": TITLE}, NEXT])
        self.assertEqual(out["errors"], [])
        self.assertEqual(out["states"]["a"]["step"], 2)
        (sent,) = out["world"]["saves"]
        # Nothing about the schedule was answered, and nothing was made up to get past the server.
        self.assertEqual(sent["schedule"]["days"], [])
        self.assertEqual(sent["status"], "draft")
        (answer,) = self.accepted(out)
        self.assertEqual(answer[1]["event"]["schedule"]["days"], [])

    def test_every_answer_on_step_one_is_kept(self):
        out = run([{"do": "new", "set": {**TITLE, "form.description": "Practical strategies.",
                                         "answers.cover_image": CUSTOM_IMAGE, "goal": "educate"}}, NEXT, {"do": "open"}])
        self.assertEqual(out["errors"], [])
        state = out["states"]["a"]
        self.assertEqual((state["step"], state["goal"], state["form"]["description"], state["answers"]["cover_image"]),
                         (2, "educate", "Practical strategies.", CUSTOM_IMAGE))
        self.accepted(out)

    def test_each_step_asks_only_for_what_it_needs(self):
        """Continue on step N, with every LATER step untouched, is refused for step N's own reason and
        for no other; once that is answered it goes on."""
        needs = [
            (1, {}, "title", TITLE),
            (2, TITLE, "at least one day", SCHEDULE),
            (3, {**TITLE, **SCHEDULE, "answers.button_label": " "}, "button needs a label",
             {"answers.button_label": "Save my seat"}),
            (4, {**TITLE, **SCHEDULE, "answers.post.enabled": True}, "after registration",
             {"answers.post.product_id": "p_course", "answers.post.origin": "selected"}),
            (5, {**TITLE, **SCHEDULE}, "Site", SITE),
        ]
        for step, before, reason, answer in needs:
            with self.subTest(step=step):
                out = run([{"do": "new", "set": {**before, "step": step}}, NEXT,
                           {"do": "snapshot", "as": "refused"}, {"do": "set", "set": answer}, NEXT])
                (refusal,) = out["errors"]
                self.assertEqual((refusal["code"], refusal["step"]), ("step_incomplete", step))
                self.assertIn(reason, refusal["message"])
                self.assertEqual(out["results"]["refused"]["state"]["step"], step, "a refusal moves nowhere")
                self.assertEqual(out["results"]["refused"]["world"]["saves"], [], "and saves nothing")
                self.assertEqual(out["states"]["a"]["step"], step + 1)
                self.accepted(out)

    def test_a_step_with_nothing_missing_is_not_held_up_by_a_later_one(self):
        """Steps 3 and 4 have defaults that are complete answers (a button label; no offers)."""
        for step in (3, 4):
            with self.subTest(step=step):
                out = run([{"do": "new", "set": {**TITLE, **SCHEDULE, "step": step}}, NEXT])
                self.assertEqual(out["errors"], [])
                self.assertEqual(out["states"]["a"]["step"], step + 1)
                self.accepted(out)

    def test_step_two_asks_for_the_schedule_whichever_kind_it_is(self):
        cases = {
            "weekly, no days": ({}, "at least one day"),
            "weekly, no times": ({**SCHEDULE, "form.rule.times": []}, "start times"),
            "weekly, finished": (SCHEDULE, ""),
            "every few hours": ({"form.schedule_kind": "every_n_hours"}, ""),
            "every few hours, no last start": ({"form.schedule_kind": "every_n_hours", "form.rule.last": ""}, "first and last"),
            "dates I pick, none picked": ({"form.schedule_kind": "manual"}, "session date"),
            "dates I pick": ({"form.schedule_kind": "manual", "form.occurrences": [
                {"occurrence_id": "occ_1", "starts_at": 1_900_000_000, "timezone": "America/Los_Angeles"}]}, ""),
            "no length": ({**SCHEDULE, "form.duration_minutes": ""}, "how many minutes"),
        }
        for name, (answers, reason) in cases.items():
            with self.subTest(name):
                out = run([{"do": "new", "set": {**TITLE, **answers, "step": 2}}, NEXT])
                if reason:
                    self.assertIn(reason, out["errors"][0]["message"])
                    self.assertEqual(out["states"]["a"]["step"], 2)
                else:
                    self.assertEqual(out["errors"], [])
                    self.assertEqual(out["states"]["a"]["step"], 3)
                    self.accepted(out)

    def test_save_and_close_keeps_an_unfinished_webinar_on_every_step(self):
        """Nothing but a title, on whichever step: saved, a draft, and reopened where it was left."""
        for step in range(1, 6):
            with self.subTest(step=step):
                out = run([{"do": "new", "set": {**TITLE, "step": step}}, {"do": "close"}, {"do": "open"}])
                self.assertEqual(out["errors"], [])
                self.assertEqual(out["states"]["a"]["step"], step)
                self.assertEqual(out["world"]["events"][EVENT]["status"], "draft")
                self.assertEqual((out["world"]["offers"], out["world"]["pages"]), ({}, {}))
                self.accepted(out)

    def test_save_and_close_keeps_half_an_answer(self):
        """What a step would refuse to CONTINUE on is still kept: an offer switched on with nothing chosen,
        a schedule with times and no days, a room offer timed past the end."""
        half = {**TITLE, "step": 4, "form.rule.times": ["09:00", "18:00"], "answers.post.enabled": True,
                **ROOM, "answers.room.minutes": 75}
        out = run([{"do": "new", "set": half}, {"do": "close"}, {"do": "open"}])
        self.assertEqual(out["errors"], [])
        state = out["states"]["a"]
        self.assertEqual(state["form"]["rule"]["times"], ["09:00", "18:00"])
        self.assertEqual(state["form"]["rule"]["days"], [])
        self.assertTrue(state["answers"]["post"]["enabled"])
        self.assertEqual(state["answers"]["room"]["minutes"], 75)
        self.assertNotIn("room_offer", out["world"]["events"][EVENT], "nothing half-answered reaches the event itself")
        self.accepted(out)

    def test_save_and_close_with_no_title_says_so_and_sends_nothing(self):
        out = run([{"do": "new", "set": {"form.description": "Typed before the title."}}, {"do": "close"}])
        (refusal,) = out["errors"]
        self.assertEqual(refusal["code"], "step_incomplete")
        self.assertIn("title", refusal["message"])
        self.assertEqual(out["world"]["saves"], [])

    def test_a_webinar_built_one_step_at_a_time_with_a_reload_between_each(self):
        """Create, save, reopen, go on: all six steps, then creation. The reload drops everything the tab
        held, so each step starts from the stored draft alone."""
        again = {"do": "open"}
        out = run([
            {"do": "new", "set": {**TITLE, "form.description": "Practical strategies."}}, NEXT, again,
            {"do": "set", "set": {**SCHEDULE, "form.video_url": "https://cdn.example.com/v/a.mp4"}}, NEXT, again,
            {"do": "set", "set": {"answers.button_label": "Save my seat", "form.seat_limit": 50}}, NEXT, again,
            {"do": "set", "set": POST}, {"do": "close"}, again, NEXT, again,
            {"do": "set", "set": SITE}, NEXT, again,
            {"do": "gap"}, {"do": "snapshot", "as": "before"},
            {"do": "create"}, again,
        ])
        self.assertEqual(out["errors"], [])
        self.assertIsNone(out["results"]["gap"])
        before = out["results"]["before"]["state"]
        self.assertEqual(before["step"], 6)
        self.assertEqual((before["form"]["description"], before["form"]["rule"]["days"], before["form"]["seat_limit"],
                          before["answers"]["button_label"], before["answers"]["post"]["product_id"],
                          before["answers"]["page"]["site_id"]),
                         ("Practical strategies.", [1, 3], 50, "Save my seat", "p_course", "site_1"))
        self.assertEqual([body["builder"]["step"] for body in out["world"]["saves"]][:6], [2, 3, 4, 4, 5, 6])
        self.assertTrue(out["states"]["a"]["created"])
        event = out["world"]["events"][EVENT]
        self.assertEqual((event["status"], event["schedule"]["days"]), ("draft", [1, 3]))
        self.assertEqual(len(out["world"]["pages"]), 1)
        self.accepted(out)

    def test_creation_is_not_started_while_a_step_still_needs_something(self):
        """A draft can reach Review with a step unanswered: edited in Advanced Setup, or stored on a later
        step than the one it lacks. The builder goes back to that step and creates nothing."""
        out = run([{"do": "new", "set": {**TITLE, **SITE, "step": 6}}, {"do": "gap"}])
        self.assertEqual(out["results"]["gap"], {"step": 2, "problem": "Choose at least one day of the week."})
        out = run([{"do": "new", "set": {**TITLE, **SCHEDULE, **SITE, "step": 6}}, {"do": "gap"}])
        self.assertIsNone(out["results"]["gap"])


RECORDING = "https://images.juniorbay.com/events/0cKzpOu6ELY/original.mp4"


@unittest.skipUnless(NODE, "node is not installed")
class RecordingLengthTests(unittest.TestCase):
    """The recording's own length, through the builder (§25.13): 57:01.55 is 3422 seconds and 58 minutes,
    saved on the draft, and everything the builder checks against the length uses the seconds."""

    def accepted(self, out):
        answers = replayed(out["world"]["saves"])
        self.assertEqual([status for status, _ in answers], [201] * len(answers),
                         [body.get("message") for status, body in answers if status != 201])
        return [body["event"] for _, body in answers]

    def test_the_detected_length_is_saved_on_the_draft(self):
        out = run([{"do": "new", "set": {**TITLE, **SCHEDULE, "step": 2}},
                   {"do": "recording", "url": RECORDING, "seconds": 3421.553991}, NEXT, {"do": "open"}])
        self.assertEqual(out["errors"], [])
        (stored,) = self.accepted(out)
        self.assertEqual((stored["duration_seconds"], stored["duration_minutes"], stored["duration_detected_from"]),
                         (3422, 58, RECORDING))
        form = out["states"]["a"]["form"]
        self.assertEqual((form["duration_seconds"], form["duration_minutes"]), (3422, 58), "and is there on reopening")

    def test_replacing_or_removing_the_recording_never_leaves_the_old_length(self):
        other = RECORDING.replace("0cKzpOu6ELY", "another")
        for name, change, expected in (
                ("replaced, new length read", {"url": other, "seconds": 1800.2}, (1801, 31, other)),
                ("replaced, length not read yet", {"url": other}, (None, 58, None)),
                ("removed", {"url": ""}, (None, 58, None))):
            with self.subTest(name):
                out = run([{"do": "new", "set": {**TITLE, **SCHEDULE, "step": 2}},
                           {"do": "recording", "url": RECORDING, "seconds": 3422}, {"do": "close"},
                           {"do": "recording", **change}, {"do": "close"}])
                self.assertEqual(out["errors"], [])
                stored = self.accepted(out)[-1]
                self.assertEqual((stored.get("duration_seconds"), stored["duration_minutes"],
                                  stored.get("duration_detected_from")), expected)

    def test_step_two_needs_a_length_however_it_was_given(self):
        typed = run([{"do": "new", "set": {**TITLE, **SCHEDULE, "step": 2, "form.duration_minutes": ""}}, NEXT])
        self.assertIn("how many minutes", typed["errors"][0]["message"])
        detected = run([{"do": "new", "set": {**TITLE, **SCHEDULE, "step": 2, "form.duration_minutes": ""}},
                        {"do": "recording", "url": RECORDING, "seconds": 3422}, NEXT])
        self.assertEqual(detected["errors"], [])

    def test_the_room_offer_must_fit_the_exact_length(self):
        """57:30 is inside the 58th minute and after the end of a 57:02 recording."""
        def problem(minutes, seconds):
            out = run([{"do": "new", "set": {**TITLE, **ROOM, "answers.room.flash_minutes": 0,
                                             "answers.room.minutes": minutes, "answers.room.seconds": seconds}},
                       {"do": "recording", "url": RECORDING, "seconds": 3422}, {"do": "problem", "step": 4}])
            return out["results"]["problem"]

        self.assertEqual(problem(57, 1), "")
        self.assertIn("57:02 long", problem(57, 2))
        self.assertIn("57:02 long", problem(57, 30))

    def test_the_review_says_the_length_to_the_second(self):
        out = run([{"do": "new", "set": {**BASE}}, {"do": "recording", "url": RECORDING, "seconds": 3422}, {"do": "review"}])
        (webinar,) = [row for row in out["results"]["review"]["rows"] if row["key"] == "webinar"]
        self.assertIn("00:57:02", webinar["lines"][1])

    def test_a_webinar_created_with_a_detected_length_keeps_it_on_the_event(self):
        out = run([{"do": "new", "set": {**BASE, **ROOM}}, {"do": "recording", "url": RECORDING, "seconds": 3422},
                   {"do": "create"}])
        self.assertEqual(out["errors"], [])
        event = out["world"]["events"][EVENT]
        self.assertEqual((event["duration_seconds"], event["duration_minutes"]), (3422, 58))
        self.assertEqual(event["room_offer"]["appears_at_seconds"], 2700)


@unittest.skipUnless(NODE, "node is not installed")
class ExternalRecordingTests(unittest.TestCase):
    """A recording on another site is not fetched by the server (§25.13). The builder tries it in the
    browser before it offers Publish, and holds Publish back on a known failure. Nothing is stored."""
    READY = {"ready": True}

    def hold(self, url, browser, readiness=None):
        out = run([{"do": "new", "set": {**TITLE, "form.video_url": url}},
                   {"do": "hold", "browser": browser, "readiness": self.READY if readiness is None else readiness}])
        return out["results"]["hold"]

    def test_one_that_loaded_in_the_browser_may_be_published(self):
        self.assertEqual(self.hold("https://videos.example/a.mp4", "ok"), {"external": True, "hold": ""})

    def test_one_that_failed_to_load_may_not(self):
        held = self.hold("https://videos.example/a.mp4", "failed")
        self.assertIn("did not load in this browser", held["hold"])

    def test_one_that_has_not_been_tried_yet_waits_for_the_answer(self):
        for browser in ("", "checking"):
            self.assertIn("Checking", self.hold("https://videos.example/a.mp4", browser)["hold"])

    def test_a_recording_on_our_cdn_is_the_servers_to_check_and_is_never_held_here(self):
        for browser in ("", "failed"):
            self.assertEqual(self.hold(RECORDING, browser), {"external": False, "hold": ""})

    def test_nothing_is_said_while_the_servers_own_checklist_is_failing(self):
        self.assertEqual(self.hold("https://videos.example/a.mp4", "failed", readiness={"ready": False})["hold"], "")


FAILURES = {
    "registration_product": "POST /products local_",
    "registration_offer": "POST /offers",
    "room_offer": "POST /offers",
    "page": "POST /pages",
    "site_route": "POST /sites/",
}


@unittest.skipUnless(NODE, "node is not installed")
class RetryTests(unittest.TestCase):
    def one_of_each(self, world):
        self.assertEqual(len(offers(world, "lead_gen")), 1)
        self.assertEqual(len(offers(world, "transaction")), 1)
        self.assertEqual(len(world["pages"]), 1)
        self.assertEqual(len(world["routes"]), 1)
        self.assertEqual(len([row for row in world["products"].values() if row.get("product_intent") == "lead_gen"]), 1)

    def test_a_failure_at_each_step_resumes_from_that_step_and_duplicates_nothing(self):
        for step, match in FAILURES.items():
            for lost_answer in (False, True):
                with self.subTest(step=step, lost_answer=lost_answer):
                    # The second /offers write is the room offer's: the first is let through.
                    fault = {"match": match, "times": 1, "after": lost_answer, "skip": 1 if step == "room_offer" else 0}
                    out = run([{"do": "new", "set": {**BASE, **POST, **ROOM}}, {"do": "fault", "faults": [fault]},
                               {"do": "create"}, {"do": "snapshot", "as": "after_failure"},
                               {"do": "open"}, {"do": "create"}])
                    (error,) = out["errors"]
                    self.assertEqual(error["failed"]["step"], step)
                    before = out["results"]["after_failure"]["world"]
                    ledger = before["events"][EVENT]["builder"]
                    self.assertFalse(ledger["resources"][step]["done"])
                    self.assertNotIn("run", ledger)                      # the run was given back
                    self.assertEqual(before["events"][EVENT]["status"], "draft")
                    world = out["world"]
                    self.one_of_each(world)
                    self.assertTrue(all(row["done"] for row in world["events"][EVENT]["builder"]["resources"].values()))
                    # What was done before the failure is not done again.
                    retried = world["calls"][len(before["calls"]):]
                    order = list(FAILURES)
                    for earlier in order[:order.index(step)]:
                        if earlier == "registration_offer" and step == "room_offer":
                            continue
                        self.assertFalse([line for line in retried if line.startswith(FAILURES[earlier])],
                                         f"{earlier} repeated after {step} failed")

    def test_a_retry_in_the_same_tab_carries_on_too(self):
        out = run([{"do": "new", "set": {**BASE, **ROOM}}, {"do": "fault", "faults": [{"match": "POST /pages", "times": 1}]},
                   {"do": "create"}, {"do": "create"}])
        self.assertEqual(len(out["errors"]), 1)
        self.one_of_each({**out["world"], "offers": out["world"]["offers"]})

    def test_a_product_deleted_before_creation_stops_the_run_and_is_not_replaced(self):
        out = run([{"do": "new", "set": {**BASE, **ROOM}}, {"do": "world", "delete": ["products.p_course"]}, {"do": "create"}])
        (error,) = out["errors"]
        self.assertEqual((error["code"], error["step"]), ("product_gone", "room_product"))
        self.assertIn("no longer exists", error["message"])
        self.assertEqual(out["world"]["offers"], {})
        self.assertNotIn("p_course", out["world"]["products"])

    def test_a_product_with_no_after_registration_price_is_refused_by_name(self):
        out = run(created(POST, {"answers.post.product_id": "p_plain"}))
        (error,) = out["errors"]
        self.assertEqual(error["code"], "no_post_registration_price")
        self.assertIn("Workbook", error["message"])


@unittest.skipUnless(NODE, "node is not installed")
class TwoTabsTests(unittest.TestCase):
    def test_a_second_tab_cannot_run_creation_while_the_first_holds_it(self):
        held = {"run_id": "run_other_tab", "lease_until": 10 ** 9}
        out = run([{"do": "new", "set": BASE}, {"do": "save"},
                   {"do": "world", "set": {f"events.{EVENT}.builder.run": held}},
                   {"do": "create"}])
        (error,) = out["errors"]
        self.assertEqual(error["code"], "creation_in_progress")
        self.assertEqual(out["world"]["offers"], {})
        self.assertEqual([line for line in out["world"]["calls"] if "/products" in line], [])

    def test_it_can_take_over_once_the_lease_has_run_out(self):
        out = run([{"do": "new", "set": BASE}, {"do": "save"},
                   {"do": "world", "set": {f"events.{EVENT}.builder.run": {"run_id": "run_other_tab", "lease_until": 1010}}},
                   {"do": "clock", "seconds": 600}, {"do": "create"}])
        self.assertEqual(out["errors"], [])
        self.assertEqual(len(out["world"]["pages"]), 1)

    def test_a_stale_tabs_save_is_refused(self):
        out = run([{"do": "new", "set": BASE}, {"do": "save"}, {"do": "open", "tab": "b"},
                   {"do": "set", "set": {"form.title": "Changed in the first tab"}}, {"do": "save"},
                   {"do": "set", "tab": "b", "set": {"form.title": "Changed in the second"}}, {"do": "save", "tab": "b"}])
        (error,) = out["errors"]
        self.assertEqual((error["tab"], error["code"]), ("b", "event_changed"))
        self.assertEqual(out["world"]["events"][EVENT]["title"], "Changed in the first tab")

    def test_a_stale_tab_cannot_start_creation(self):
        out = run([{"do": "new", "set": BASE}, {"do": "save"}, {"do": "open", "tab": "b"},
                   {"do": "save"}, {"do": "create", "tab": "b"}])
        self.assertEqual(out["errors"][0]["code"], "event_changed")
        self.assertEqual(out["world"]["offers"], {})


@unittest.skipUnless(NODE, "node is not installed")
class PublishingTests(unittest.TestCase):
    def test_publishing_activates_the_event_and_then_publishes_the_page(self):
        out = run(created(ROOM, extra=[{"do": "snapshot", "as": "made"}, {"do": "publish"}]))
        self.assertEqual(out["errors"], [])
        calls = out["world"]["calls"][len(out["results"]["made"]["world"]["calls"]):]
        writes = [line for line in calls if line.startswith("POST")]
        self.assertEqual(writes, ["POST /events", "POST /pages"])
        self.assertEqual(out["world"]["events"][EVENT]["status"], "active")
        self.assertEqual([row["status"] for row in out["world"]["pages"].values()], ["published"])

    def test_when_the_page_fails_after_activation_nothing_public_is_broken_and_publish_finishes_it(self):
        out = run(created(extra=[{"do": "fault", "faults": [{"match": "POST /pages", "times": 1}]},
                                 {"do": "publish"}, {"do": "snapshot", "as": "half"}, {"do": "publish"}]))
        (error,) = out["errors"]
        self.assertEqual(error["step"], "page")
        half = out["results"]["half"]["world"]
        # Active with no published page: nothing public points at it.
        self.assertEqual(half["events"][EVENT]["status"], "active")
        self.assertEqual([row["status"] for row in half["pages"].values()], ["draft"])
        second = out["world"]["calls"][len(half["calls"]):]
        self.assertEqual([line for line in second if line.startswith("POST")], ["POST /pages"])
        self.assertEqual([row["status"] for row in out["world"]["pages"].values()], ["published"])

    def test_when_activation_is_refused_the_page_is_not_touched(self):
        out = run(created(extra=[{"do": "snapshot", "as": "made"}, {"do": "publish"}]), not_ready=True)
        (error,) = out["errors"]
        self.assertEqual((error["code"], error["step"]), ("webinar_not_ready", "activate"))
        calls = out["world"]["calls"][len(out["results"]["made"]["world"]["calls"]):]
        self.assertEqual(calls, ["POST /events"])
        self.assertEqual(out["world"]["events"][EVENT]["status"], "draft")
        self.assertEqual([row["status"] for row in out["world"]["pages"].values()], ["draft"])

    # -- Unpublishing (plan §25.21, D7): a refusal leaves the page and the webinar as they were -----------
    LIVE = [{"do": "publish"}, {"do": "snapshot", "as": "live"}]

    def _unpublish(self, *before, after=()):
        out = run(created(extra=[*self.LIVE, *before, {"do": "unpublish"}, *after]))
        live = out["results"]["live"]["world"]
        writes = [line for line in out["world"]["calls"][len(live["calls"]):] if not line.startswith("GET")]
        return out, live, writes

    def test_unpublishing_asks_the_server_first_then_takes_the_page_down_then_the_event(self):
        """Nobody booked. The first save is the question (refused, "its page is still published", which
        is the answer that nobody is booked); then the page; then the event."""
        out, _live, writes = self._unpublish()
        self.assertEqual(out["errors"], [])
        self.assertEqual(writes, ["POST /events", "POST /pages", "POST /events"])
        self.assertEqual(out["world"]["events"][EVENT]["status"], "draft")
        self.assertEqual([row["status"] for row in out["world"]["pages"].values()], ["draft"])

    def test_with_people_booked_unpublish_is_refused_and_nothing_at_all_is_changed(self):
        """The defect: the page went down first and the refusal came second, so the registration page
        and every registrant's room link were offline behind an error message."""
        out, live, writes = self._unpublish({"do": "world", "set": {"booked": 2}})
        (error,) = out["errors"]
        self.assertEqual(error["code"], "webinar_has_registrants")
        self.assertIn("2 registrations on sessions that have not finished", error["message"])
        self.assertEqual(writes, ["POST /events"], "the page was never asked to change")
        self.assertEqual(out["world"]["pages"], live["pages"])
        self.assertEqual(out["world"]["events"], live["events"])
        self.assertEqual([row["status"] for row in out["world"]["pages"].values()], ["published"])
        self.assertEqual(out["world"]["events"][EVENT]["status"], "active")

    def test_a_registration_that_arrives_in_between_puts_the_page_back(self):
        """Asked: nobody booked. Then somebody registers before the event is made a draft. The second
        save is refused, and the page that had just come down is published again."""
        out, live, writes = self._unpublish({"do": "world", "set": {"arrive_after": 1}})
        (error,) = out["errors"]
        self.assertEqual((error["code"], error["step"]), ("webinar_has_registrants", "event"))
        self.assertIn("The page is published again; the webinar was not unpublished.", error["message"])
        self.assertEqual(writes, ["POST /events", "POST /pages", "POST /events", "POST /pages"])
        self.assertEqual([row["status"] for row in out["world"]["pages"].values()], ["published"])
        self.assertEqual(out["world"]["events"][EVENT]["status"], "active")
        self.assertEqual(out["world"]["events"][EVENT]["revision"], live["events"][EVENT]["revision"])
        (page,) = out["world"]["pages"].values()
        (before,) = live["pages"].values()
        self.assertEqual({**page, "updated_at": 0}, {**before, "updated_at": 0}, "the same page, back as it was")

    def test_when_the_page_will_not_come_down_nothing_is_changed(self):
        out, live, writes = self._unpublish({"do": "fault", "faults": [{"match": "POST /pages", "times": 1}]})
        self.assertEqual(len(out["errors"]), 1)
        self.assertEqual(writes, ["POST /events", "POST /pages"])
        self.assertEqual(out["world"]["pages"], live["pages"])
        self.assertEqual(out["world"]["events"][EVENT]["status"], "active")

    def test_when_the_event_save_fails_after_the_page_came_down_the_page_is_put_back(self):
        out, _live, writes = self._unpublish(
            {"do": "fault", "faults": [{"match": "POST /events", "times": 1, "skip": 1}]})
        (error,) = out["errors"]
        self.assertEqual(error["step"], "event")
        self.assertEqual(writes, ["POST /events", "POST /pages", "POST /events", "POST /pages"])
        self.assertEqual([row["status"] for row in out["world"]["pages"].values()], ["published"])
        self.assertEqual(out["world"]["events"][EVENT]["status"], "active")

    def test_an_answer_that_was_only_lost_is_not_undone(self):
        """The event DID become a draft and the reply timed out. Putting the page back would republish a
        page over a draft webinar; the stored event is read and the unpublish stands."""
        out, _live, writes = self._unpublish(
            {"do": "fault", "faults": [{"match": "POST /events", "times": 1, "skip": 1, "after": True}]})
        self.assertEqual(out["errors"], [])
        self.assertEqual(writes, ["POST /events", "POST /pages", "POST /events"])
        self.assertEqual(out["world"]["events"][EVENT]["status"], "draft")
        self.assertEqual([row["status"] for row in out["world"]["pages"].values()], ["draft"])
        self.assertEqual(out["states"]["a"]["event"]["status"], "draft")

    def test_if_the_page_cannot_be_put_back_the_tenant_is_told_exactly_where_things_stand(self):
        out, _live, _writes = self._unpublish(
            {"do": "world", "set": {"arrive_after": 1}},
            {"do": "fault", "faults": [{"match": "POST /pages", "times": 1, "skip": 1}]})
        (error,) = out["errors"]
        self.assertEqual(error["step"], "page_restore")
        self.assertIn("The webinar is still active: press Publish to put its page back.", error["message"])
        self.assertEqual(out["world"]["events"][EVENT]["status"], "active")
        self.assertEqual([row["status"] for row in out["world"]["pages"].values()], ["draft"])

    def test_publish_finishes_what_a_failed_restore_left(self):
        out, _live, _writes = self._unpublish(
            {"do": "world", "set": {"arrive_after": 1}},
            {"do": "fault", "faults": [{"match": "POST /pages", "times": 1, "skip": 1}]},
            after=[{"do": "publish"}])
        self.assertEqual(len(out["errors"]), 1)
        self.assertEqual([row["status"] for row in out["world"]["pages"].values()], ["published"])
        self.assertEqual(out["world"]["events"][EVENT]["status"], "active")

    def test_a_half_published_webinar_unpublishes_in_one_save(self):
        """Active with its page already down (a publish that stopped half-way): there is no page to
        protect, so the event is simply made a draft."""
        out = run(created(extra=[{"do": "fault", "faults": [{"match": "POST /pages", "times": 1}]}, {"do": "publish"},
                                 {"do": "snapshot", "as": "half"}, {"do": "unpublish"}]))
        half = out["results"]["half"]["world"]
        writes = [line for line in out["world"]["calls"][len(half["calls"]):] if not line.startswith("GET")]
        self.assertEqual(writes, ["POST /events"])
        self.assertEqual(out["world"]["events"][EVENT]["status"], "draft")

    def test_reopening_a_published_webinar_does_not_make_it_a_draft_again(self):
        out = run(created(ROOM, extra=[{"do": "publish"}, {"do": "open", "inspect": True}, {"do": "apply"}]))
        self.assertEqual(out["errors"], [])
        self.assertEqual(out["world"]["events"][EVENT]["status"], "active")
        self.assertEqual([row["status"] for row in out["world"]["pages"].values()], ["published"])

    def test_a_change_that_must_reach_a_published_page_is_refused_before_anything_is_written(self):
        """A published page cannot be modified (the platform's rule for every page). Found on DEV: the
        offer took the new button and the page, refused, kept the old one."""
        for change in ({"answers.button_label": "Join us"}, POST):
            with self.subTest(change=sorted(change)[0]):
                out = run(created(extra=[{"do": "publish"}, {"do": "open", "inspect": True}, {"do": "set", "set": change},
                                         {"do": "snapshot", "as": "before"}, {"do": "apply"},
                                         {"do": "unpublish"}, {"do": "apply"}, {"do": "publish"}]))
                (error,) = out["errors"]
                self.assertEqual(error["code"], "page_published")
                self.assertIn("Unpublish the webinar", error["message"])
                # Unpublish, save, publish: the way on that the message names.
                (page,) = out["world"]["pages"].values()
                self.assertEqual(page["status"], "published")
                if "answers.button_label" in change:
                    self.assertEqual(next(row for row in page["sections"] if row["type"] == "checkout_cta")["label"], "Join us")
                else:
                    self.assertIn("post_registration_offer", [row["type"] for row in page["sections"]])
                self.assertEqual(out["world"]["events"][EVENT]["status"], "active")

    def test_the_refusal_wrote_nothing(self):
        out = run(created(extra=[{"do": "publish"}, {"do": "open", "inspect": True},
                                 {"do": "set", "set": {"answers.button_label": "Join us"}},
                                 {"do": "snapshot", "as": "before"}, {"do": "apply"}]))
        before = out["results"]["before"]["world"]
        self.assertEqual([line for line in out["world"]["calls"][len(before["calls"]):] if not line.startswith("GET")], [])
        self.assertEqual(out["world"]["offers"], before["offers"])

    def test_a_published_webinars_other_changes_are_saved_without_unpublishing(self):
        """A change that does not have to reach the page. (The description used to be changed here too:
        the page stores a copy of it, so that is now a change the page must take -- §26.64.)"""
        out = run(created(ROOM, extra=[{"do": "publish"}, {"do": "open", "inspect": True},
                                       {"do": "set", "set": {"answers.room.minutes": 30}},
                                       {"do": "apply"}]))
        self.assertEqual(out["errors"], [])
        self.assertEqual(out["world"]["events"][EVENT]["room_offer"]["appears_at_seconds"], 1800)
        self.assertEqual([row["status"] for row in out["world"]["pages"].values()], ["published"])

    def test_publishing_a_webinar_that_was_only_just_reopened_keeps_its_room_offer(self):
        """Found on DEV: a state opened from the event, and saved before its documents were read, knew of
        no offers -- and the save that activates the event dropped `room_offer` from it."""
        for action in ("publish", "save"):
            with self.subTest(action):
                out = run(created(POST, ROOM, extra=[{"do": "snapshot", "as": "made"}, {"do": "open"}, {"do": action}]))
                self.assertEqual(out["errors"], [])
                event = out["world"]["events"][EVENT]
                self.assertEqual(event["room_offer"], out["results"]["made"]["world"]["events"][EVENT]["room_offer"])
                self.assertEqual(set(event["builder"]["resources"]),
                                 set(out["results"]["made"]["world"]["events"][EVENT]["builder"]["resources"]))

    def test_changes_are_not_saved_over_documents_that_were_never_read(self):
        out = run(created(POST, {"answers.post.image": "custom", "answers.post.image_url": CUSTOM_IMAGE,
                                 "answers.button_label": "Count me in"},
                          extra=[{"do": "snapshot", "as": "made"}, {"do": "open"}, {"do": "apply"}]))
        (error,) = out["errors"]
        self.assertEqual(error["code"], "not_read")
        self.assertEqual(out["world"]["offers"], out["results"]["made"]["world"]["offers"])


@unittest.skipUnless(NODE, "node is not installed")
class ReopeningTests(unittest.TestCase):
    def test_what_a_native_editor_changed_is_what_the_builder_shows(self):
        made = run(created(POST, ROOM))["world"]
        offer_id = made["events"][EVENT]["builder"]["resources"]["registration_offer"]["id"]
        registration_id = made["events"][EVENT]["builder"]["resources"]["registration_product"]["id"]
        out = run(created(POST, ROOM, extra=[
            {"do": "world", "set": {
                "products.p_course.name": "Masterclass, second edition",
                f"products.{registration_id}.images": ["https://cdn.example.com/a/new/cover.webp"],
                f"offers.{offer_id}.presentation.post_registration": {"image": "custom", "image_url": CUSTOM_IMAGE},
                f"pages.{made['events'][EVENT]['builder']['resources']['page']['id']}.sections.3.label": "Count me in",
                f"events.{EVENT}.room_offer.appears_at_seconds": 125}},
            {"do": "open", "inspect": True}, {"do": "review"}]))
        seen = out["results"]["inspect"]
        self.assertEqual(seen["problems"], [])
        answers = seen["answers"]
        self.assertEqual(answers["cover_image"], "https://cdn.example.com/a/new/cover.webp")
        self.assertEqual(answers["button_label"], "Count me in")
        self.assertEqual((answers["post"]["image"], answers["post"]["image_url"]), ("custom", CUSTOM_IMAGE))
        self.assertEqual((answers["room"]["minutes"], answers["room"]["seconds"]), (2, 5))
        rows = {row["key"]: row["lines"] for row in out["results"]["review"]["rows"]}
        self.assertIn("Masterclass, second edition", rows["room"][0])

    def test_a_deleted_product_is_reported_and_not_replaced(self):
        out = run(created(POST, ROOM, extra=[{"do": "world", "delete": ["products.p_course"]},
                                             {"do": "snapshot", "as": "before"}, {"do": "open", "inspect": True}]))
        problems = {row["key"]: row["text"] for row in out["results"]["inspect"]["problems"]}
        self.assertIn("deleted or archived", problems["room_product"])
        self.assertIn("deleted or archived", problems["post_registration_product"])
        # Reading is all that happened.
        writes = [line for line in out["world"]["calls"][len(out["results"]["before"]["world"]["calls"]):]
                  if not line.startswith("GET")]
        self.assertEqual(writes, [])

    def test_an_offer_that_no_longer_holds_the_product_and_a_repointed_page_are_named(self):
        made = run(created(ROOM))["world"]["events"][EVENT]["builder"]["resources"]
        out = run(created(ROOM, extra=[
            {"do": "world", "set": {f"offers.{made['room_offer']['id']}.purchase_opportunities": [],
                                    f"offers.{made['room_offer']['id']}.items": [],
                                    f"pages.{made['page']['id']}.offer_id": "offer_elsewhere"}},
            {"do": "open", "inspect": True}]))
        problems = {row["key"]: row["text"] for row in out["results"]["inspect"]["problems"]}
        self.assertIn("no longer on the offer", problems["room_offer"])
        self.assertIn("different offer", problems["page"])

    def test_saving_changes_keeps_what_the_native_editors_set(self):
        made = run(created(POST))["world"]["events"][EVENT]["builder"]["resources"]
        offer_id, page_id = made["registration_offer"]["id"], made["page"]["id"]
        out = run(created(POST, extra=[
            {"do": "world", "set": {f"offers.{offer_id}.name": "Named by the server", f"offers.{offer_id}.slug": "kept-slug",
                                    f"pages.{page_id}.name": "Renamed in the page editor",
                                    f"pages.{page_id}.theme": {"preset": "midnight-luxe"}}},
            {"do": "world", "set": {f"pages.{page_id}.sections.2.headline": "Written in the page editor"}},
            {"do": "open", "inspect": True}, {"do": "set", "set": {"answers.button_label": "Join us"}}, {"do": "apply"}]))
        self.assertEqual(out["errors"], [])
        offer = out["world"]["offers"][offer_id]
        self.assertEqual((offer["name"], offer["slug"]), ("Named by the server", "kept-slug"))
        self.assertEqual(offer["presentation"]["cta"]["label"], "Join us")
        validate_offer_document(offer)
        page = out["world"]["pages"][page_id]
        # The button a visitor reads is the page's own element: it follows. Nothing else on the page moves.
        self.assertEqual(next(row for row in page["sections"] if row["type"] == "checkout_cta")["label"], "Join us")
        self.assertEqual(page["name"], "Renamed in the page editor")
        self.assertEqual(page["theme"], {"preset": "midnight-luxe"})
        self.assertEqual(page["sections"][2]["headline"], "Written in the page editor")
        self.assertEqual(page["status"], "draft")
        validate_page_document(page)
        self.assertEqual(len(out["world"]["offers"]), 1)

    def test_a_save_of_changes_that_fails_half_way_has_unmade_nothing(self):
        """Found on DEV: the failed save had cleared a `done` mark, and the webinar reopened as one that
        had never been created -- with no answers, because a created webinar keeps none in its ledger."""
        for match in ("POST /products local_", "POST /offers", "POST /pages"):
            with self.subTest(failing=match):
                out = run(created(POST, ROOM, extra=[
                    {"do": "snapshot", "as": "made"}, {"do": "open", "inspect": True},
                    {"do": "set", "set": {"answers.button_label": "Join us", "form.title": "Renamed"}},
                    {"do": "fault", "faults": [{"match": match, "times": 1}]}, {"do": "apply"},
                    {"do": "open", "inspect": True, "as": "reopened"}, {"do": "snapshot", "as": "after_failure"},
                    {"do": "set", "set": {"answers.button_label": "Join us"}}, {"do": "apply"}]))
                (error,) = out["errors"]
                self.assertEqual(error["at"], "apply")
                failed = out["results"]["after_failure"]
                self.assertTrue(failed["state"]["created"])
                ledger = failed["world"]["events"][EVENT]["builder"]
                self.assertTrue(all(row["done"] for row in ledger["resources"].values()), ledger["resources"])
                self.assertNotIn("run", ledger)
                self.assertEqual(out["results"]["reopened"]["problems"], [])
                self.assertTrue(out["results"]["reopened"]["answers"]["room"]["enabled"])
                self.assertEqual(failed["world"]["events"][EVENT]["room_offer"],
                                 out["results"]["made"]["world"]["events"][EVENT]["room_offer"])
                # And the same save, made again, goes through.
                world = out["world"]
                self.assertEqual(len(world["offers"]), 2)
                self.assertEqual(len(world["pages"]), 1)
                (page,) = world["pages"].values()
                self.assertEqual(next(row for row in page["sections"] if row["type"] == "checkout_cta")["label"], "Join us")

    def test_saving_with_nothing_changed_does_not_write_the_page(self):
        out = run(created(POST, ROOM, extra=[{"do": "open", "inspect": True}, {"do": "snapshot", "as": "before"}, {"do": "apply"}]))
        self.assertEqual(out["errors"], [])
        after = out["world"]["calls"][len(out["results"]["before"]["world"]["calls"]):]
        self.assertNotIn("POST /pages", after)
        self.assertEqual(out["world"]["pages"], out["results"]["before"]["world"]["pages"])

    def test_an_offer_added_after_creation_gets_its_element_on_the_page_and_one_removed_loses_it(self):
        kinds = lambda world: [row["type"] for row in next(iter(world["pages"].values()))["sections"]]  # noqa: E731
        added = run(created(extra=[{"do": "open", "inspect": True},
                                   {"do": "set", "set": {**POST, "answers.post.claim_label": "Add the workbook"}}, {"do": "apply"}]))
        self.assertEqual(added["errors"], [])
        self.assertEqual(kinds(added["world"])[-2:], ["post_registration_offer", "legal_footer"])
        (page,) = added["world"]["pages"].values()
        validate_page_document(page)
        self.assertEqual(next(row for row in page["sections"] if row["type"] == "post_registration_offer")["claim_label"],
                         "Add the workbook")
        (offer,) = offers(added["world"], "lead_gen")
        self.assertEqual([row["stage"] for row in offer["purchase_opportunities"]], ["landing", "post_registration"])
        removed = run(created(POST, extra=[{"do": "open", "inspect": True},
                                           {"do": "set", "set": {"answers.post.enabled": False}}, {"do": "apply"}]))
        self.assertEqual(removed["errors"], [])
        self.assertNotIn("post_registration_offer", kinds(removed["world"]))
        (offer,) = offers(removed["world"], "lead_gen")
        self.assertEqual([row["stage"] for row in offer["purchase_opportunities"]], ["landing"])
        self.assertNotIn("post_registration", offer["presentation"])

    def test_the_button_shown_is_the_pages_own(self):
        made = run(created())["world"]["events"][EVENT]["builder"]["resources"]
        out = run(created(extra=[{"do": "world", "set": {f"pages.{made['page']['id']}.sections.3.label": "Changed in the page editor"}},
                                 {"do": "snapshot", "as": "w"}, {"do": "open", "inspect": True}]))
        page = out["results"]["w"]["world"]["pages"][made["page"]["id"]]
        self.assertEqual(page["sections"][3]["type"], "checkout_cta")
        self.assertEqual(out["results"]["inspect"]["answers"]["button_label"], "Changed in the page editor")


COVER = "https://cdn.example.com/a/cover1/custom_1600x1200_aaaa.webp"
RECROP = "https://cdn.example.com/a/cover1/custom_1600x900_bbbb.webp"
OTHER_COVER = "https://cdn.example.com/a/cover2/custom_1600x900_cccc.webp"
TENANTS_OWN = "https://cdn.example.com/a/own/large.webp"
WITH_COVER = {"answers.cover_image": COVER, "form.description": "How to start one.", "form.rule.timezone": "America/Denver"}
REOPEN = {"do": "open", "inspect": True}


def section(page, kind):
    return next((row for row in page["sections"] if row["type"] == kind), None)


def writes_since(out, mark):
    return [line for line in out["world"]["calls"][len(out["results"][mark]["world"]["calls"]):] if not line.startswith("GET")]


@unittest.skipUnless(NODE, "node is not installed")
class ThePageFollowsTheBuilderTests(unittest.TestCase):
    """plans/WEBINAR_SALES.md §26.63: a page copies four things from the builder when it is created (the
    hero's picture, seo.image, its name and browser title, its description). A save of changes brings each
    into line where it is still the builder's own copy, and leaves alone whatever the tenant made their
    own in the Landing Page editor. (The date band's zone is not copied at all: the class below.)"""

    @classmethod
    def setUpClass(cls):
        made = run(created(WITH_COVER))["world"]
        cls.ids = made["events"][EVENT]["builder"]["resources"]
        cls.page_id, cls.offer_id = cls.ids["page"]["id"], cls.ids["registration_offer"]["id"]
        cls.product_id = cls.ids["registration_product"]["id"]
        cls.made_page = made["pages"][cls.page_id]

    def saved(self, change, *, before=(), sets=(WITH_COVER,), after=()):
        """Create, [the tenant's own edits], reopen, change, save."""
        return run(created(*sets, extra=[*before, REOPEN, {"do": "set", "set": change},
                                         {"do": "snapshot", "as": "before"}, {"do": "apply"}, *after]))

    def page(self, out):
        return out["world"]["pages"][self.page_id]

    # ---- creation is what it was -------------------------------------------------------------------------

    def test_creation_still_copies_the_four_fields_and_still_writes_the_offer_before_the_page(self):
        out = run(created(WITH_COVER))
        page = self.page(out)
        self.assertEqual(section(page, "hero_media"), {"id": "hero-media", "type": "hero_media", "images": [COVER]})
        self.assertEqual((page["name"], page["seo"]["title"]), ("Build a newsletter Landing Page",) * 2)
        self.assertEqual((page["seo"]["description"], page["seo"]["image"]), ("How to start one.", COVER))
        posts = [line for line in out["world"]["calls"] if line.startswith(("POST /offers", "POST /pages"))]
        self.assertEqual(posts, ["POST /offers", "POST /pages"])
        self.assertEqual([row["type"] for row in page["sections"]],
                         ["brand_label", "hero_media", "hero", "event_date", "checkout_cta", "legal_footer"])

    # ---- the cover ---------------------------------------------------------------------------------------

    def test_a_changed_or_recropped_cover_reaches_the_product_the_offer_the_hero_and_the_shared_image(self):
        for cover in (OTHER_COVER, RECROP):
            with self.subTest(cover=cover):
                out = self.saved({"answers.cover_image": cover})
                self.assertEqual(out["errors"], [])
                page = self.page(out)
                self.assertEqual(section(page, "hero_media")["images"], [cover])
                self.assertEqual(page["seo"]["image"], cover)
                self.assertEqual(out["world"]["products"][self.product_id]["images"], [cover])
                self.assertEqual(out["world"]["offers"][self.offer_id]["presentation"]["hero_image_url"], cover)
                self.assertEqual(page["status"], "draft")
                validate_page_document(page)
                # Nothing else on the page moved.
                rest = lambda doc: {**doc, "seo": {**doc["seo"], "image": ""}, "updated_at": 0,   # noqa: E731
                                    "sections": [row for row in doc["sections"] if row["type"] != "hero_media"]}
                self.assertEqual(rest(page), rest(self.made_page))

    def test_only_the_picture_is_written_the_elements_other_properties_stay(self):
        out = self.saved({"answers.cover_image": OTHER_COVER}, before=[{"do": "world", "set": {
            f"pages.{self.page_id}.sections.1.layout": "wide", f"pages.{self.page_id}.sections.1.video_url": "https://v.example/x"}}])
        self.assertEqual(section(self.page(out), "hero_media"),
                         {"id": "hero-media", "type": "hero_media", "images": [OTHER_COVER], "layout": "wide",
                          "video_url": "https://v.example/x"})

    def test_a_removed_cover_takes_the_builders_element_away_and_keeps_one_that_carries_more(self):
        bare = self.saved({"answers.cover_image": ""})
        self.assertEqual(bare["errors"], [])
        self.assertIsNone(section(self.page(bare), "hero_media"))
        self.assertNotIn("image", self.page(bare)["seo"])
        validate_page_document(self.page(bare))
        styled = self.saved({"answers.cover_image": ""},
                            before=[{"do": "world", "set": {f"pages.{self.page_id}.sections.1.layout": "wide"}}])
        self.assertEqual(section(self.page(styled), "hero_media"), {"id": "hero-media", "type": "hero_media", "layout": "wide"})

    def test_a_cover_added_to_a_webinar_made_without_one_gets_the_element_where_creation_puts_it(self):
        out = self.saved({"answers.cover_image": COVER}, sets=({"form.description": "How to start one."},))
        self.assertEqual(out["errors"], [])
        page = self.page(out)
        self.assertEqual([row["type"] for row in page["sections"]], [row["type"] for row in self.made_page["sections"]])
        self.assertEqual(section(page, "hero_media"), section(self.made_page, "hero_media"))
        self.assertEqual(page["seo"]["image"], COVER)
        validate_page_document(page)

    def test_a_hero_the_tenant_made_their_own_is_left_alone(self):
        for images in ([TENANTS_OWN], [COVER, TENANTS_OWN], [TENANTS_OWN, COVER]):
            with self.subTest(images=images):
                out = self.saved({"answers.cover_image": OTHER_COVER}, before=[{"do": "world", "set": {
                    f"pages.{self.page_id}.sections.1.images": images}}])
                self.assertEqual(out["errors"], [])
                self.assertEqual(section(self.page(out), "hero_media")["images"], images)
                # The product and the offer still take the new cover: they are the builder's.
                self.assertEqual(out["world"]["products"][self.product_id]["images"], [OTHER_COVER])

    def test_when_every_copied_field_is_the_tenants_own_the_page_is_not_written_at_all(self):
        own = {f"pages.{self.page_id}.sections.1.images": [TENANTS_OWN], f"pages.{self.page_id}.seo.image": TENANTS_OWN,
               f"pages.{self.page_id}.name": "My page", f"pages.{self.page_id}.seo.title": "Join my class",
               f"pages.{self.page_id}.seo.description": "Written in the page editor.",
               f"pages.{self.page_id}.sections.3.timezone": "Europe/London"}
        out = self.saved({"answers.cover_image": OTHER_COVER, "form.title": "Renamed", "form.description": "New words",
                          "form.rule.timezone": "America/New_York"}, before=[{"do": "world", "set": own}])
        self.assertEqual(out["errors"], [])
        self.assertNotIn("POST /pages", writes_since(out, "before"))
        self.assertEqual(self.page(out), out["results"]["before"]["world"]["pages"][self.page_id])
        self.assertEqual(self.page(out)["sections"][3]["timezone"], "Europe/London")
        self.assertEqual(out["world"]["events"][EVENT]["schedule"]["timezone"], "America/New_York")

    def test_a_hero_element_the_tenant_removed_is_not_put_back(self):
        sections = [row for row in self.made_page["sections"] if row["type"] != "hero_media"]
        out = self.saved({"answers.cover_image": OTHER_COVER},
                         before=[{"do": "world", "set": {f"pages.{self.page_id}.sections": sections}}])
        self.assertEqual(out["errors"], [])
        self.assertIsNone(section(self.page(out), "hero_media"))
        self.assertEqual(self.page(out)["seo"]["image"], OTHER_COVER)      # the shared image is still the builder's

    # ---- title, description, time zone -------------------------------------------------------------------

    def test_a_new_title_and_description_reach_the_name_the_browser_title_and_the_description(self):
        out = self.saved({"form.title": "Grow a newsletter", "form.description": "New words"})
        self.assertEqual(out["errors"], [])
        page = self.page(out)
        self.assertEqual((page["name"], page["seo"]["title"]), ("Grow a newsletter Landing Page",) * 2)
        self.assertEqual(page["seo"]["description"], "New words")
        offer = out["world"]["offers"][self.offer_id]
        self.assertEqual((offer["presentation"]["headline"], offer["presentation"]["subheadline"]), ("Grow a newsletter", "New words"))
        validate_page_document(page)

    def test_a_description_taken_away_leaves_the_page_with_none(self):
        out = self.saved({"form.description": ""})
        self.assertEqual(out["errors"], [])
        self.assertNotIn("description", self.page(out)["seo"])

    def test_a_title_or_description_written_in_the_page_editor_is_kept(self):
        own = {f"pages.{self.page_id}.name": "My page", f"pages.{self.page_id}.seo.title": "Join my class",
               f"pages.{self.page_id}.seo.description": "Written in the page editor."}
        out = self.saved({"form.title": "Grow a newsletter", "form.description": "New words"},
                         before=[{"do": "world", "set": own}])
        self.assertEqual(out["errors"], [])
        page = self.page(out)
        self.assertEqual((page["name"], page["seo"]["title"], page["seo"]["description"]),
                         ("My page", "Join my class", "Written in the page editor."))
        # Each field on its own: one made the tenant's does not make its neighbour theirs.
        one = self.saved({"form.title": "Grow a newsletter"},
                         before=[{"do": "world", "set": {f"pages.{self.page_id}.seo.title": "Join my class"}}])
        self.assertEqual((self.page(one)["name"], self.page(one)["seo"]["title"]), ("Grow a newsletter Landing Page", "Join my class"))

    # ---- saves that stop, saves that repeat, and someone else editing ------------------------------------

    EVERYTHING = {"answers.cover_image": OTHER_COVER, "form.title": "Grow a newsletter", "form.description": "New words"}

    def in_line(self, out):
        page = self.page(out)
        self.assertEqual(section(page, "hero_media")["images"], [OTHER_COVER])
        self.assertEqual(page["seo"]["image"], OTHER_COVER)
        self.assertEqual((page["name"], page["seo"]["title"]), ("Grow a newsletter Landing Page",) * 2)
        self.assertEqual(page["seo"]["description"], "New words")
        self.assertEqual(out["world"]["products"][self.product_id]["images"], [OTHER_COVER])
        offer = out["world"]["offers"][self.offer_id]["presentation"]
        self.assertEqual((offer["hero_image_url"], offer["headline"], offer["subheadline"]),
                         (OTHER_COVER, "Grow a newsletter", "New words"))

    def test_a_save_of_changes_writes_the_page_before_the_offer(self):
        out = self.saved(self.EVERYTHING)
        posts = [line for line in writes_since(out, "before") if line.startswith(("POST /offers", "POST /pages"))]
        self.assertEqual(posts, ["POST /pages", "POST /offers"])
        self.in_line(out)

    def test_a_save_that_stopped_anywhere_is_finished_by_trying_again_in_the_same_tab(self):
        for failing in ("POST /products local_", "POST /pages", "POST /offers"):
            with self.subTest(failing=failing):
                out = run(created(WITH_COVER, extra=[REOPEN, {"do": "set", "set": self.EVERYTHING},
                                                     {"do": "fault", "faults": [{"match": failing, "times": 1}]},
                                                     {"do": "apply"}, {"do": "apply"}]))
                self.assertEqual([row["at"] for row in out["errors"]], ["apply"])
                self.in_line(out)

    def test_a_save_that_stopped_is_finished_after_the_wizard_was_closed_and_reopened(self):
        """The case equality alone gets wrong: the product already holds the NEW cover, so a page still
        showing the OLD one looks like somebody else's picture. The stored offer, rewritten last, still
        holds the old one -- which is how the page is known to be the builder's stale copy."""
        for failing in ("POST /products local_", "POST /pages", "POST /offers"):
            with self.subTest(failing=failing):
                out = run(created(WITH_COVER, extra=[
                    REOPEN, {"do": "set", "set": self.EVERYTHING},
                    {"do": "fault", "faults": [{"match": failing, "times": 1}]}, {"do": "apply"},
                    {"do": "snapshot", "as": "stopped"}, {**REOPEN, "as": "reopened"},
                    # What the reopened wizard shows is what is stored; the tenant chooses the cover again
                    # only where the product never took it.
                    {"do": "set", "set": {"answers.cover_image": OTHER_COVER}}, {"do": "apply"}]))
                self.assertEqual([row["at"] for row in out["errors"]], ["apply"])
                self.assertEqual(out["results"]["reopened"]["problems"], [])
                self.in_line(out)
                self.assertEqual((len(out["world"]["products"]), len(out["world"]["offers"]), len(out["world"]["pages"]),
                                  len(out["world"]["routes"])), (3, 1, 1, 1))

    def test_a_title_saved_by_continue_in_a_tab_that_was_then_closed_still_reaches_the_page(self):
        out = run(created(WITH_COVER, extra=[REOPEN, {"do": "set", "set": {"form.title": "Grow a newsletter"}},
                                             {"do": "save"}, REOPEN, {"do": "apply"}]))
        self.assertEqual(out["errors"], [])
        self.assertEqual(self.page(out)["name"], "Grow a newsletter Landing Page")

    def test_what_the_page_editor_saved_while_the_wizard_was_open_is_kept(self):
        edits = {f"pages.{self.page_id}.theme": {"preset": "midnight-luxe"},
                 f"pages.{self.page_id}.sections.2.headline": "Written in the page editor",
                 f"pages.{self.page_id}.seo.description": "Written in the page editor."}
        out = run(created(WITH_COVER, extra=[REOPEN, {"do": "world", "set": edits},
                                             {"do": "set", "set": self.EVERYTHING}, {"do": "apply"}]))
        self.assertEqual(out["errors"], [])
        page = self.page(out)
        self.assertEqual((page["theme"], page["sections"][2]["headline"], page["seo"]["description"]),
                         ({"preset": "midnight-luxe"}, "Written in the page editor", "Written in the page editor."))
        self.assertEqual(section(page, "hero_media")["images"], [OTHER_COVER])         # and the builder's own still follow
        hero = run(created(WITH_COVER, extra=[REOPEN, {"do": "world", "set": {f"pages.{self.page_id}.sections.1.images": [TENANTS_OWN]}},
                                              {"do": "set", "set": self.EVERYTHING}, {"do": "apply"}]))
        self.assertEqual(section(self.page(hero), "hero_media")["images"], [TENANTS_OWN])

    def test_saving_again_writes_the_page_once_and_then_not_at_all(self):
        out = self.saved(self.EVERYTHING, after=[{"do": "snapshot", "as": "once"}, {"do": "apply"},
                                                 {"do": "snapshot", "as": "twice"}, REOPEN, {"do": "apply"}])
        self.assertEqual(out["errors"], [])
        self.assertEqual(writes_since(out, "before").count("POST /pages"), 1)
        self.assertNotIn("POST /pages", writes_since(out, "once"))
        self.assertEqual(self.page(out), out["results"]["once"]["world"]["pages"][self.page_id])
        self.assertEqual((len(out["world"]["products"]), len(out["world"]["offers"]), len(out["world"]["pages"]),
                          len(out["world"]["routes"])), (3, 1, 1, 1))

    def test_a_second_change_in_the_same_tab_follows_too(self):
        out = self.saved({"answers.cover_image": OTHER_COVER, "form.title": "Second"},
                         after=[{"do": "set", "set": {"answers.cover_image": RECROP, "form.title": "Third"}}, {"do": "apply"}])
        self.assertEqual(out["errors"], [])
        self.assertEqual(section(self.page(out), "hero_media")["images"], [RECROP])
        self.assertEqual(self.page(out)["name"], "Third Landing Page")

    def test_after_a_save_only_what_the_page_was_brought_into_line_with_counts_as_the_builders(self):
        """What this tab held BEFORE its last save is no longer the builder's: a tenant who then writes
        those very words into the page editor has made them their own."""
        back = {"do": "world", "set": {f"pages.{self.page_id}.name": "Build a newsletter Landing Page"}}
        out = self.saved({"form.title": "Second"}, after=[back, {"do": "set", "set": {"form.title": "Third"}}, {"do": "apply"}])
        self.assertEqual(out["errors"], [])
        page = self.page(out)
        self.assertEqual((page["name"], page["seo"]["title"]), ("Build a newsletter Landing Page", "Third Landing Page"))

    # ---- what the save does not touch --------------------------------------------------------------------

    def test_the_schedule_the_recording_the_ledger_and_every_other_record_are_as_they_were(self):
        out = run(created(WITH_COVER, POST, ROOM, extra=[REOPEN, {"do": "snapshot", "as": "before"},
                                                         {"do": "set", "set": {"answers.cover_image": OTHER_COVER}}, {"do": "apply"}]))
        self.assertEqual(out["errors"], [])
        was, now = out["results"]["before"]["world"], out["world"]
        keep = lambda event: {k: v for k, v in event.items() if k not in ("revision", "updated_at")}   # noqa: E731
        self.assertEqual(keep(now["events"][EVENT]), keep(was["events"][EVENT]))
        self.assertEqual(now["products"]["p_course"], was["products"]["p_course"])
        self.assertEqual(now["routes"], was["routes"])
        self.assertEqual({k: sorted(v) for k, v in now.items() if k in ("products", "offers", "pages", "events")},
                         {k: sorted(v) for k, v in was.items() if k in ("products", "offers", "pages", "events")})
        # Only the builder's own four kinds of document are ever written: no registration, session or order.
        kinds = {line.split(" ")[1].split("/")[1] for line in writes_since(out, "before")}
        self.assertLessEqual(kinds, {"events", "products", "offers", "pages", "sites"})

    def test_a_published_page_refuses_each_copied_field_before_anything_is_written(self):
        for change in ({"answers.cover_image": OTHER_COVER}, {"form.title": "Grow a newsletter"},
                       {"form.description": "New words"}):
            with self.subTest(change=sorted(change)[0]):
                out = run(created(WITH_COVER, extra=[{"do": "publish"}, REOPEN, {"do": "set", "set": change},
                                                     {"do": "snapshot", "as": "before"}, {"do": "apply"}]))
                (error,) = out["errors"]
                self.assertEqual(error["code"], "page_published")
                self.assertEqual(writes_since(out, "before"), [])
                before = out["results"]["before"]["world"]
                self.assertEqual((out["world"]["pages"], out["world"]["offers"], out["world"]["products"]),
                                 (before["pages"], before["offers"], before["products"]))


DENVER, NEW_YORK = "America/Denver", "America/New_York"
# The tenant is on step 2 (Recording & schedule) and picks another zone.
MOVE = {"do": "set", "set": {"step": 2, "form.rule.timezone": NEW_YORK}}


@unittest.skipUnless(NODE, "node is not installed")
class TheDateBandKeepsNoZoneOfItsOwnTests(unittest.TestCase):
    """plans/WEBINAR_SALES.md §26.65. A date band that announces the event's session and stores no zone is
    rendered in the session's zone, and an event save re-renders its published pages. A stored COPY of the
    schedule's zone only goes stale. So the builder stores none, and takes its own copy off a page that
    has one -- before the event save that moves the zone, so no half-way outcome announces the wrong one.

    A page made before this holds the copy; `COPY` puts it there as that page has it."""

    @classmethod
    def setUpClass(cls):
        made = run(created(WITH_COVER))["world"]
        cls.page_id = made["events"][EVENT]["builder"]["resources"]["page"]["id"]
        cls.COPY = {"do": "world", "set": {f"pages.{cls.page_id}.sections.3.timezone": DENVER}}
        cls.made_band = section(made["pages"][cls.page_id], "event_date")

    def band(self, out, mark=None):
        world = out["results"][mark]["world"] if mark else out["world"]
        (page,) = world["pages"].values()
        return section(page, "event_date")

    @staticmethod
    def copy_on(*sets):
        """The same, for a webinar whose ids differ because it sells something."""
        page_id = run(created(*sets))["world"]["events"][EVENT]["builder"]["resources"]["page"]["id"]
        return {"do": "world", "set": {f"pages.{page_id}.sections.3.timezone": DENVER}}

    def zone(self, out, mark=None):
        world = out["results"][mark]["world"] if mark else out["world"]
        return world["events"][EVENT]["schedule"]["timezone"]

    def announced(self, band, sessions):
        """What the page prints, by the real renderer: the band as stored, over sessions [(start, zone)]."""
        import re
        from stripe_link.runtime import html
        html._RENDER_EVENTS.clear()
        html._RENDER_EVENTS.update({"ev": {"event_id": "ev", "status": "active", "occurrences": [
            {"occurrence_id": f"o{n}", "starts_at": start, "timezone": zone} for n, (start, zone) in enumerate(sessions, 1)]}})
        self.addCleanup(html._RENDER_EVENTS.clear)
        return re.search(r">([^<]+)</time>", html.render_event_date(band, {})).group(1)

    # ---- a new page --------------------------------------------------------------------------------------

    def test_a_new_webinars_band_stores_no_zone_and_is_otherwise_what_it_was(self):
        self.assertEqual(self.made_band, {"id": "event-date", "type": "event_date", "source": "event", "date": 0,
                                          "show_time": True, "presentation": "band"})
        validate_page_document(run(created(WITH_COVER))["world"]["pages"][self.page_id])

    # ---- the zone moves: every way of saving, and every way of leaving -----------------------------------

    def test_the_copy_comes_off_at_the_save_that_moves_the_zone_whichever_button_made_it(self):
        # Continue is not here any more: on a webinar that exists it saves nothing (§26.82).
        for name, press in (("Save changes", {"do": "saveall"}), ("Save & close", {"do": "close"}), ("the event's own save", {"do": "save"})):
            with self.subTest(name):
                out = run(created(WITH_COVER, extra=[self.COPY, REOPEN, MOVE,
                                                     {"do": "snapshot", "as": "before"}, press]))
                self.assertEqual(out["errors"], [])
                self.assertNotIn("timezone", self.band(out))
                self.assertEqual(self.zone(out), NEW_YORK)
                # The page first, then the event: the order every half-way outcome depends on.
                self.assertEqual([line for line in writes_since(out, "before")][:2], ["POST /pages", "POST /events"])

    def test_closing_the_wizard_after_continue_leaves_nothing_stale_and_nothing_to_remember(self):
        """The limitation of §26.64, gone: the tab is closed straight after Continue, and the page is
        already right. Reopening and saving -- here or in another browser -- has nothing left to do."""
        for tab in ("a", "b"):
            with self.subTest(reopened_in=tab):
                out = run(created(WITH_COVER, extra=[self.COPY, REOPEN, MOVE, {"do": "saveall"},
                                                     {"do": "snapshot", "as": "closed"}, {**REOPEN, "tab": tab},
                                                     {"do": "apply", "tab": tab}]))
                self.assertEqual(out["errors"], [])
                self.assertNotIn("timezone", self.band(out, "closed"))
                self.assertEqual(self.zone(out, "closed"), NEW_YORK)
                self.assertNotIn("POST /pages", writes_since(out, "closed"))
                when = 1_800_000_000
                self.assertIn("EST", self.announced(self.band(out), [(when, self.zone(out))]))

    def test_save_and_close_then_another_browser_finishes_and_publishes_later(self):
        out = run(created(WITH_COVER, extra=[self.COPY, REOPEN, MOVE, {"do": "close"}, {**REOPEN, "tab": "b"},
                                             {"do": "apply", "tab": "b"}, {"do": "publish", "tab": "b"}]))
        self.assertEqual(out["errors"], [])
        self.assertNotIn("timezone", self.band(out))
        self.assertEqual((self.zone(out), out["world"]["pages"][self.page_id]["status"]), (NEW_YORK, "published"))

    def test_when_the_page_cannot_be_written_the_event_is_not_saved(self):
        out = run(created(WITH_COVER, extra=[self.COPY, REOPEN, MOVE, {"do": "snapshot", "as": "before"},
                                             {"do": "fault", "faults": [{"match": "POST /pages", "times": 1}]}, {"do": "saveall"},
                                             {"do": "snapshot", "as": "stopped"}, {"do": "saveall"}]))
        (error,) = out["errors"]
        self.assertEqual((error["at"], error["step"]), ("saveall", "page"))
        self.assertIn("the new time zone was not saved", error["message"])
        stopped, before = out["results"]["stopped"]["world"], out["results"]["before"]["world"]
        self.assertEqual((stopped["events"], stopped["pages"]), (before["events"], before["pages"]))
        self.assertNotIn("POST /events", writes_since(out, "before")[:1])
        # ...and trying again goes through.
        self.assertNotIn("timezone", self.band(out))
        self.assertEqual(self.zone(out), NEW_YORK)

    def test_when_the_event_save_is_refused_after_the_page_was_written_the_band_still_announces_what_is_stored(self):
        out = run(created(WITH_COVER, extra=[self.COPY, REOPEN, MOVE,
                                             {"do": "fault", "faults": [{"match": "POST /events", "times": 1}]}, {"do": "saveall"},
                                             {"do": "snapshot", "as": "refused"}, {"do": "saveall"}]))
        self.assertEqual([row["at"] for row in out["errors"]], ["saveall"])
        self.assertNotIn("timezone", self.band(out, "refused"))
        self.assertEqual(self.zone(out, "refused"), DENVER)                    # the schedule did not move
        when = 1_800_000_000
        self.assertIn("MST", self.announced(self.band(out, "refused"), [(when, self.zone(out, "refused"))]))
        # The retry saves the event; the page has nothing more to take.
        self.assertEqual(self.zone(out), NEW_YORK)
        self.assertNotIn("POST /pages", writes_since(out, "refused"))
        self.assertIn("EST", self.announced(self.band(out), [(when, self.zone(out))]))

    def test_a_stale_tabs_refused_save_leaves_a_band_that_is_still_right(self):
        """The event save refused for a real reason (another tab saved first): the copy is already off."""
        out = run(created(WITH_COVER, extra=[self.COPY, REOPEN, {**REOPEN, "tab": "b"},
                                             {"do": "set", "tab": "b", "set": {"form.late_join_minutes": 9}}, {"do": "save", "tab": "b"},
                                             MOVE, {"do": "saveall"}]))
        (error,) = out["errors"]
        self.assertEqual(error["code"], "event_changed")
        self.assertNotIn("timezone", self.band(out))
        self.assertEqual(self.zone(out), DENVER)
        self.assertIn("MST", self.announced(self.band(out), [(1_800_000_000, DENVER)]))

    # ---- pages that already hold a copy, with no change of zone ------------------------------------------

    def test_a_draft_page_loses_the_copy_at_its_next_save_of_changes_once(self):
        out = run(created(WITH_COVER, extra=[self.COPY, REOPEN, {"do": "snapshot", "as": "before"}, {"do": "apply"},
                                             {"do": "snapshot", "as": "once"}, {"do": "apply"}, REOPEN, {"do": "apply"}]))
        self.assertEqual(out["errors"], [])
        self.assertEqual(self.band(out), self.made_band)
        self.assertEqual(writes_since(out, "before").count("POST /pages"), 1)
        self.assertNotIn("POST /pages", writes_since(out, "once"))
        validate_page_document(out["world"]["pages"][self.page_id])

    def test_only_the_zone_goes_everything_else_on_the_band_stays(self):
        dressed = {f"pages.{self.page_id}.sections.3.{key}": value for key, value in
                   {"timezone": DENVER, "presentation": "card", "show_time": False, "label": "FREE LIVE TRAINING:", "icon": "📅"}.items()}
        for press in ({"do": "apply"}, {"do": "saveall"}):
            with self.subTest(press["do"]):
                out = run(created(WITH_COVER, extra=[{"do": "world", "set": dressed}, REOPEN, MOVE, press]))
                self.assertEqual(out["errors"], [])
                self.assertEqual(self.band(out), {"id": "event-date", "type": "event_date", "source": "event", "date": 0,
                                                  "presentation": "card", "show_time": False, "label": "FREE LIVE TRAINING:", "icon": "📅"})

    def test_a_zone_the_tenant_chose_and_a_band_about_something_else_are_kept(self):
        for name, edit in (("another zone", {"sections.3.timezone": "Europe/London"}),
                           ("a custom date", {"sections.3.timezone": DENVER, "sections.3.source": "custom"}),
                           ("a sale's expiry", {"sections.3.timezone": DENVER, "sections.3.source": "sale"})):
            for press in ({"do": "apply"}, {"do": "saveall"}):
                with self.subTest(name, press=press["do"]):
                    own = {"do": "world", "set": {f"pages.{self.page_id}.{key}": value for key, value in edit.items()}}
                    out = run(created(WITH_COVER, extra=[own, {"do": "snapshot", "as": "before"}, REOPEN, MOVE, press]))
                    self.assertEqual(out["errors"], [])
                    self.assertEqual(self.band(out), self.band(out, "before"))
                    self.assertNotIn("POST /pages", writes_since(out, "before"))
                    self.assertEqual(self.zone(out), NEW_YORK)

    # ---- a published page --------------------------------------------------------------------------------

    def test_a_published_page_that_holds_the_copy_refuses_a_new_zone_before_anything_is_written(self):
        out = run(created(WITH_COVER, extra=[self.COPY, {"do": "publish"}, REOPEN, MOVE,
                                             {"do": "snapshot", "as": "before"}, {"do": "saveall"}]))
        (error,) = out["errors"]
        self.assertEqual(error["code"], "page_published")
        self.assertIn("Unpublish the webinar", error["message"])
        self.assertEqual(writes_since(out, "before"), [])
        self.assertEqual((self.zone(out), self.band(out)["timezone"]), (DENVER, DENVER))

    def test_a_published_page_that_holds_the_copy_is_never_refused_for_the_housekeeping_alone(self):
        out = run(created(WITH_COVER, ROOM, extra=[self.copy_on(WITH_COVER, ROOM), {"do": "publish"}, REOPEN,
                                                   {"do": "set", "set": {"answers.room.minutes": 30}},
                                                   {"do": "snapshot", "as": "before"}, {"do": "apply"}]))
        self.assertEqual(out["errors"], [])
        self.assertEqual(out["world"]["events"][EVENT]["room_offer"]["appears_at_seconds"], 1800)
        self.assertNotIn("POST /pages", writes_since(out, "before"))
        self.assertEqual(self.band(out)["timezone"], DENVER)                   # left for when it is next unpublished
        self.assertEqual([row["status"] for row in out["world"]["pages"].values()], ["published"])

    def test_a_published_page_with_no_copy_takes_a_new_zone_with_no_page_write_at_all(self):
        out = run(created(WITH_COVER, extra=[{"do": "publish"}, REOPEN, MOVE, {"do": "snapshot", "as": "before"},
                                             {"do": "saveall"}, {"do": "apply"}]))
        self.assertEqual(out["errors"], [])
        self.assertEqual(self.zone(out), NEW_YORK)
        self.assertNotIn("POST /pages", writes_since(out, "before"))
        self.assertEqual(out["world"]["pages"][self.page_id], out["results"]["before"]["world"]["pages"][self.page_id])

    # ---- what a visitor reads (the real renderer over the band the builder left) --------------------------

    def test_the_stale_copy_was_the_defect_and_the_band_without_it_announces_the_new_zone(self):
        when = 1_800_000_000
        moved = [(when, NEW_YORK), (when + 7_200, NEW_YORK)]
        self.assertIn("MST", self.announced({**self.made_band, "timezone": DENVER}, moved))      # what §26.64 could leave
        self.assertIn("EST", self.announced(self.made_band, moved))

    def test_a_schedule_moved_in_advanced_setup_is_followed_with_no_help_from_the_wizard(self):
        out = run(created(WITH_COVER, extra=[self.COPY, REOPEN, {"do": "apply"},
                                             {"do": "world", "set": {f"events.{EVENT}.schedule.timezone": "America/Chicago"}},
                                             {"do": "snapshot", "as": "moved"}, REOPEN, {"do": "apply"}]))
        self.assertEqual(out["errors"], [])
        self.assertNotIn("timezone", self.band(out, "moved"))
        self.assertNotIn("POST /pages", writes_since(out, "moved"))
        self.assertEqual(self.zone(out), "America/Chicago")                     # and the wizard did not put it back
        self.assertIn("CST", self.announced(self.band(out), [(1_800_000_000, self.zone(out))]))

    def test_a_session_booked_in_the_old_zone_keeps_it_and_a_new_session_has_the_new_one(self):
        """The sessions are the server's (a booked one keeps the zone it was booked in: domain/events.py,
        domain/event_changes.py). What is checked here is the page: with no zone of its own the band prints
        the next session in THAT session's zone, and the form lists each session in its own."""
        import re
        from stripe_link.runtime.html import format_event_date, render_occurrence_picker
        booked, added = 1_800_000_000, 1_800_000_000 + 86_400
        sessions = [(booked, DENVER), (added, NEW_YORK)]
        self.assertEqual(self.announced(self.made_band, sessions), format_event_date(booked, DENVER, with_time=True))
        picker = render_occurrence_picker([{"occurrence_id": f"o{n}", "starts_at": start, "timezone": zone}
                                           for n, (start, zone) in enumerate(sessions, 1)])
        listed = re.findall(r'value="(o\d)"[^>]*/> <span>([^<]+)</span>', picker)
        self.assertEqual(dict(listed), {"o1": format_event_date(booked, DENVER, with_time=True),
                                        "o2": format_event_date(added, NEW_YORK, with_time=True)})
        # Once the booked session has passed, the next one is the new one, in the new zone.
        self.assertEqual(self.announced(self.made_band, [(added, NEW_YORK)]), format_event_date(added, NEW_YORK, with_time=True))

    def test_choosing_between_sessions_in_different_zones_keeps_the_moment_right(self):
        """KNOWN, and the renderer's (not changed here): a band prints every session in ONE zone, the zone
        of the session it opened on. Choosing the other session shows the same moment the form holds, in
        that first zone's words. The moment is never wrong; the zone's name differs from the form's line."""
        import html as markup
        import re
        from stripe_link.runtime import html
        from stripe_link.runtime.html import format_event_date
        booked, added = 1_800_000_000, 1_800_000_000 + 86_400
        html._RENDER_EVENTS.clear()
        html._RENDER_EVENTS.update({"ev": {"event_id": "ev", "status": "active", "occurrences": [
            {"occurrence_id": "o1", "starts_at": booked, "timezone": DENVER},
            {"occurrence_id": "o2", "starts_at": added, "timezone": NEW_YORK}]}})
        self.addCleanup(html._RENDER_EVENTS.clear)
        rendered = html.render_event_date(self.made_band, {})
        labels = json.loads(markup.unescape(re.search(r'data-event-date-labels="([^"]*)"', rendered).group(1)))
        self.assertEqual(labels, {"o2": format_event_date(added, DENVER, with_time=True)})
        # The same instant as the form's own line for that session, said in the other zone.
        self.assertIn(f'datetime="', rendered)
        self.assertNotEqual(labels["o2"], format_event_date(added, NEW_YORK, with_time=True))

    # ---- nothing else is touched -------------------------------------------------------------------------

    def test_taking_the_copy_off_changes_the_page_and_the_event_and_nothing_else(self):
        """The save is the whole save now (§26.82), so the offers are sent again; what they hold is the same."""
        out = run(created(WITH_COVER, POST, ROOM, extra=[self.copy_on(WITH_COVER, POST, ROOM), REOPEN,
                                                         {"do": "snapshot", "as": "before"}, MOVE, {"do": "saveall"}]))
        self.assertEqual(out["errors"], [])
        was, now = out["results"]["before"]["world"], out["world"]
        same = lambda rows: {key: {k: v for k, v in row.items() if k != "updated_at"} for key, row in rows.items()}   # noqa: E731
        self.assertEqual((now["products"], same(now["offers"]), now["routes"]), (was["products"], same(was["offers"]), was["routes"]))
        strip = lambda event: {k: v for k, v in event.items() if k not in ("revision", "updated_at", "schedule", "builder")}   # noqa: E731
        self.assertEqual(strip(now["events"][EVENT]), strip(was["events"][EVENT]))
        self.assertEqual({k: v for k, v in now["events"][EVENT]["schedule"].items() if k != "timezone"},
                         {k: v for k, v in was["events"][EVENT]["schedule"].items() if k != "timezone"})
        self.assertEqual(now["events"][EVENT]["builder"]["resources"], was["events"][EVENT]["builder"]["resources"])
        def page(world):
            (only,) = world["pages"].values()
            return {**only, "updated_at": 0, "sections": [row for row in only["sections"] if row["type"] != "event_date"]}
        self.assertEqual(page(now), page(was))


@unittest.skipUnless(NODE, "node is not installed")
class AfterRegistrationImageTests(unittest.TestCase):
    """The setting is the Registration Offer's own (`presentation.post_registration`), written explicitly."""

    def stored(self, **answers):
        out = run(created(POST, {f"answers.post.{key}": value for key, value in answers.items()},
                          extra=[{"do": "open", "inspect": True}]))
        self.assertEqual(out["errors"], [])
        (offer,) = offers(out["world"], "lead_gen")
        validate_offer_document(offer)
        return offer, out["results"]["inspect"]["answers"]["post"]

    def test_a_new_webinar_starts_text_only(self):
        offer, read_back = self.stored()
        self.assertEqual(offer["presentation"]["post_registration"], {"image": "none"})
        self.assertEqual(read_back["image"], "none")

    def test_the_products_image_is_followed_not_copied(self):
        offer, read_back = self.stored(image="product")
        self.assertEqual(offer["presentation"]["post_registration"], {"image": "product"})
        self.assertEqual((read_back["image"], read_back["image_url"]), ("product", ""))

    def test_an_uploaded_image_is_the_offers_own(self):
        offer, read_back = self.stored(image="custom", image_url=CUSTOM_IMAGE,
                                       image_dims={"https://cdn.example.com/a/own/custom_1600x1200_ab12": [1600, 1200]})
        self.assertEqual(offer["presentation"]["post_registration"], {"image": "custom", "image_url": CUSTOM_IMAGE})
        self.assertEqual((read_back["image"], read_back["image_url"]), ("custom", CUSTOM_IMAGE))

    def test_the_setting_never_touches_the_offers_hero_image(self):
        plain, _ = self.stored()
        custom, _ = self.stored(image="custom", image_url=CUSTOM_IMAGE)
        self.assertEqual(plain["presentation"].get("hero_image_url"), custom["presentation"].get("hero_image_url"))

    def test_with_no_after_registration_offer_there_is_no_setting(self):
        (offer,) = offers(run(created())["world"], "lead_gen")
        self.assertNotIn("post_registration", offer["presentation"])


@unittest.skipUnless(NODE, "node is not installed")
class DeletionTests(unittest.TestCase):
    def test_deleting_the_webinar_keeps_every_shared_resource(self):
        out = run(created(POST, ROOM, extra=[{"do": "delete"}]))
        result = out["results"]["delete"]
        removed = {row["key"] for row in result["plan"]["remove"]}
        kept = {row["key"] for row in result["plan"]["keep"]}
        self.assertEqual(removed, {"page", "registration_offer", "room_offer", "registration_product"})
        self.assertEqual(kept, {"post_registration_product", "room_product"})
        world = out["world"]
        self.assertEqual(world["events"], {})
        self.assertEqual(world["pages"], {})
        self.assertEqual(world["offers"], {})
        self.assertEqual(world["routes"], {})
        # A product the tenant already had is untouched; the one the builder made is archived, not deleted.
        self.assertEqual(world["products"]["p_course"], COURSE)
        (registration,) = [row for row in world["products"].values() if row.get("product_intent") == "lead_gen"]
        self.assertEqual(registration["status"], "archived")

    def test_what_the_builder_made_is_kept_once_something_else_uses_it(self):
        made = run(created(ROOM, {"answers.room.origin": "created"}))["world"]["events"][EVENT]["builder"]["resources"]
        elsewhere = {"offer_id": "offer_other", "status": "active",
                     "purchase_opportunities": [{"product_id": "p_course"}, {"product_id": made["registration_product"]["id"]}]}
        other_page = {"page_id": "page_other", "status": "draft", "offer_id": made["room_offer"]["id"]}
        out = run(created(ROOM, {"answers.room.origin": "created"}, extra=[
            {"do": "world", "set": {"offers.offer_other": elsewhere, "pages.page_other": other_page}}, {"do": "delete"}]))
        plan = out["results"]["delete"]["plan"]
        self.assertEqual({row["key"] for row in plan["remove"]}, {"page", "registration_offer"})
        self.assertEqual({row["key"]: row["why"] for row in plan["keep"]},
                         {"room_offer": "Another page is built on it.", "room_product": "Another offer contains it.",
                          "registration_product": "Another offer contains it."})
        world = out["world"]
        self.assertIn(made["room_offer"]["id"], world["offers"])
        self.assertNotIn("status", world["products"]["p_course"])

    def test_a_draft_that_never_created_anything_deletes_only_the_event(self):
        out = run([{"do": "new", "set": {**BASE, **ROOM}}, {"do": "save"}, {"do": "delete"}])
        self.assertEqual(out["results"]["delete"]["plan"], {"remove": [], "keep": []})
        self.assertEqual(out["world"]["calls"][-1], f"DELETE /events/{EVENT}")
        self.assertEqual(out["world"]["products"]["p_course"], COURSE)


if __name__ == "__main__":
    unittest.main()


class LengthChangeOnABookedWebinar(unittest.TestCase):
    """§25.13 R4: a new recording length on a webinar people are booked on is asked about IN the builder,
    with the question the server wrote, exactly as Advanced Setup asks it. Yes sends the same save again
    with the answer; no saves nothing. The server's own refusal is what is being answered: its tests are
    in test_event_changes.py."""

    OTHER = RECORDING.replace("0cKzpOu6ELY", "longer")
    START = [{"do": "new", "set": {**TITLE, **SCHEDULE, "step": 2}},
             {"do": "recording", "url": RECORDING, "seconds": 3421.553991}, NEXT,
             {"do": "set", "set": {"step": 2}}]

    def change(self, answers):
        return run([*self.START, {"do": "world", "set": {"booked": 3, "answers": answers}},
                    {"do": "recording", "url": self.OTHER, "seconds": 4000}, NEXT])

    def test_yes_saves_the_new_length_with_the_answer(self):
        out = self.change([True])
        self.assertEqual(out["errors"], [])
        world = out["world"]
        self.assertEqual(len(world["questions"]), 1)
        self.assertIn("3 people are booked", world["questions"][0], "the server's own words, not the builder's")
        self.assertEqual(world["confirms"], ["", "", "duration"], "asked first, and the answer is never sent unasked")
        (stored,) = world["events"].values()
        self.assertEqual((stored["duration_seconds"], stored["video_url"]), (4000, self.OTHER))
        self.assertEqual(out["states"]["a"]["step"], 3)

    def test_no_saves_nothing_and_stays_on_the_step(self):
        out = self.change([False])
        self.assertEqual([(e["code"], e["message"]) for e in out["errors"]], [("not_confirmed", "Nothing was saved.")])
        world = out["world"]
        self.assertEqual(world["confirms"], ["", ""])
        (stored,) = world["events"].values()
        self.assertEqual((stored["duration_seconds"], stored["video_url"]), (3422, RECORDING))
        self.assertEqual(out["states"]["a"]["step"], 2, "Continue did not move on")

    # -- The author's Test 6 (2026-12-20): the application's dialog, and the wizard stays where it is ---
    def test_the_wizard_is_still_on_step_2_while_the_question_is_open(self):
        """The defect: Continue moved to step 3 and THEN asked, so the next step showed behind the dialog
        before the change had been approved."""
        for answers in ([True], [False]):
            with self.subTest(answers=answers):
                (asked,) = self.change(answers)["world"]["asked"]
                self.assertEqual(asked["step"], 2)
                self.assertEqual(asked["stored_seconds"], 3422, "and nothing has been saved yet")

    def test_the_dialog_shows_both_lengths_both_counts_and_what_happens(self):
        (asked,) = self.change([False])["world"]["asked"]
        dialog = asked["dialog"]
        self.assertEqual(dialog["title"], "Change the recording length?")
        self.assertEqual(dialog["facts"], [
            {"label": "Current length", "value": "00:57:02"},
            {"label": "New length", "value": "01:06:40"},
            {"label": "Booked sessions affected", "value": "1"},
            {"label": "Registrants affected", "value": "3"},
        ])
        self.assertEqual(dialog["notice"], "Each registrant will be sent a calendar update.")
        self.assertEqual((dialog["cancelLabel"], dialog["confirmLabel"]), ("Cancel", "Confirm change"))

    def test_cancel_saves_nothing_sends_no_answer_and_does_not_advance(self):
        out = self.change([False])
        world = out["world"]
        self.assertNotIn("duration", world["confirms"], "the confirmation that sends calendar updates was never sent")
        self.assertEqual(world["asked"][0]["saves_so_far"], len(world["saves"]), "no save was accepted after the question")
        (stored,) = world["events"].values()
        self.assertEqual((stored["duration_seconds"], stored["video_url"], stored["builder"]["step"]), (3422, RECORDING, 3))
        self.assertEqual(out["states"]["a"]["step"], 2)

    def test_confirm_saves_first_and_only_then_moves_to_step_3(self):
        out = self.change([True])
        (stored,) = out["world"]["events"].values()
        self.assertEqual((stored["duration_seconds"], stored["builder"]["step"]), (4000, 3))
        self.assertEqual(out["states"]["a"]["step"], 3)
        self.assertEqual(out["world"]["confirms"].count("duration"), 1, "the confirmed save is sent once")

    def test_a_save_that_fails_after_confirm_leaves_the_wizard_on_step_2_with_the_error(self):
        out = run([*self.START, {"do": "world", "set": {"booked": 3, "answers": [True]}},
                   {"do": "recording", "url": self.OTHER, "seconds": 4000},
                   {"do": "fault", "faults": [{"match": "POST /events", "times": 1, "skip": 1, "message": "The request failed."}]},
                   NEXT])
        (error,) = out["errors"]
        self.assertEqual((error["step"], error["message"]), ("event", "The request failed."))
        self.assertEqual(out["states"]["a"]["step"], 2)
        (stored,) = out["world"]["events"].values()
        self.assertEqual(stored["duration_seconds"], 3422)
        self.assertEqual(len(out["world"]["asked"]), 1)

    def test_any_refused_continue_leaves_the_step_where_it_was(self):
        """Not only the length question: the step moves after the save has succeeded, whatever refused."""
        out = run([{"do": "new", "set": {**TITLE, **SCHEDULE, "step": 2}},
                   {"do": "recording", "url": RECORDING, "seconds": 3421.553991},
                   {"do": "fault", "faults": [{"match": "POST /events", "times": 1}]}, NEXT])
        self.assertEqual(len(out["errors"]), 1)
        self.assertEqual(out["states"]["a"]["step"], 2)
        self.assertEqual(out["world"]["events"], {})

    def test_the_saved_draft_is_on_the_next_step_while_the_screen_waits_for_it(self):
        """The document says step 3 (what reopening reads); the screen says 3 only once that is stored."""
        source = (ROOT / "dashboard/src/composables/webinarBuilder.js").read_text(encoding="utf-8")
        body = source[source.index("export async function advance(state, deps) {"):source.index("// SAVE & CLOSE")]
        # A webinar that exists only moves (§26.82); the rest is the draft being created.
        moved, draft = body.split("// THE STEP MOVES ONLY AFTER THE SAVE HAS SUCCEEDED")
        self.assertNotIn("saveDraft", moved)
        self.assertLess(draft.index("await saveDraft(state, deps, { step: state.step + 1 });"), draft.index("state.step += 1;"))
        self.assertEqual(draft.count("state.step"), 2)      # read for the save, then set
        self.assertNotIn("state.step -= 1", body)

    def test_a_save_that_changes_no_length_asks_nothing(self):
        out = run([*self.START, {"do": "world", "set": {"booked": 3}}, NEXT])
        self.assertEqual((out["errors"], out["world"]["questions"]), ([], []))

    def test_save_and_close_asks_too(self):
        out = run([*self.START, {"do": "world", "set": {"booked": 3, "answers": [True]}},
                   {"do": "recording", "url": self.OTHER, "seconds": 4000}, {"do": "close"}])
        self.assertEqual(out["errors"], [])
        self.assertEqual(out["world"]["confirms"][-1], "duration")


COURSE_TWO = {**COURSE, "product_id": "p_course2", "name": "Newsletter Bootcamp"}
POST_PICTURE = "https://cdn.example.com/a/after/custom_1600x900_dddd.webp"
# One change on each of the five steps that take answers; the sixth is the Review. Each is `touch`ed in, as
# a tenant types it, with Continue between -- which is exactly the walk that used to save the event alone.
STEP_CHANGES = [
    {"form.title": "Grow a newsletter", "form.description": "From nought to a thousand readers.",
     "answers.cover_image": OTHER_COVER},
    {"form.rule.days": [1, 3], "form.late_join_minutes": 9},
    {"answers.button_label": "Save my seat", "answers.post.image": "custom", "answers.post.image_url": POST_PICTURE,
     "answers.post.claim_label": "Yes, add it", "answers.post.product_id": "p_course2"},
    {"answers.room.minutes": 30, "answers.room.product_id": "p_course2"},
    {},                                               # the landing page step: shown, never changed here
]


def walk(changes=STEP_CHANGES, *, upto=6):
    """Edit on the overview's first step, then each step's change and Continue, ending on step `upto`."""
    steps = [{"do": "enter", "step": 1}]
    for number, change in enumerate(changes, 1):
        if change:
            steps.append({"do": "touch", "set": change})
        if number < upto:
            steps.append({"do": "next", "as": f"continue{number}"})
    return steps


def documents(world):
    """Everything stored, less what only says WHEN: the clock ticks at every call, and the two ways of
    saving make a different number of reads."""
    def plain(value):
        if isinstance(value, dict):
            return {k: plain(v) for k, v in value.items() if k not in ("updated_at", "created_at", "revision")}
        return [plain(v) for v in value] if isinstance(value, list) else value
    return {kind: plain(world[kind]) for kind in ("events", "products", "offers", "pages", "routes")}


@unittest.skipUnless(NODE, "node is not installed")
class OneSaveForAWebinarThatExistsTests(unittest.TestCase):
    """plans/WEBINAR_SALES.md §26.81-§26.82 (author, 2026-12-21). On a webinar that exists, Continue and Back
    only move. "Save & close", "Back to overview -> Save and return" and the Review step's "Save changes"
    are one save, of everything. The X asks before anything unsaved is lost. Discard puts back every step.

    What it replaced: Continue saved the EVENT at every step and nothing else, so a new cover image was
    stored nowhere and "Save & close" closed on it (the walkthrough of 9:02 PM)."""

    PRODUCTS = (COURSE, PLAIN, COURSE_TWO)

    def edited(self, *after, before=()):
        return run(created(WITH_COVER, POST, ROOM, extra=[*before, REOPEN, {"do": "snapshot", "as": "stored"}, *after]),
                   products=self.PRODUCTS)

    def ids(self, out):
        return out["world"]["events"][EVENT]["builder"]["resources"]

    def assert_everything_stored(self, out):
        world, ids = out["world"], self.ids(out)
        event = world["events"][EVENT]
        product = world["products"][ids["registration_product"]["id"]]
        offer = world["offers"][ids["registration_offer"]["id"]]
        room = world["offers"][ids["room_offer"]["id"]]
        page = world["pages"][ids["page"]["id"]]
        # Step 1: the title, the description and the cover, in every document that holds a copy.
        self.assertEqual((event["title"], event["description"]), ("Grow a newsletter", "From nought to a thousand readers."))
        self.assertEqual(product["images"], [OTHER_COVER])
        self.assertEqual(section(page, "hero_media")["images"], [OTHER_COVER])
        self.assertEqual((page["seo"]["image"], page["seo"]["description"]), (OTHER_COVER, "From nought to a thousand readers."))
        self.assertEqual(page["name"], "Grow a newsletter Landing Page")
        # Step 2: the schedule.
        self.assertEqual((event["schedule"]["days"], event["late_join_minutes"]), ([1, 3], 9))
        # Step 3: the button, the picture and button after registering, and the product offered there.
        self.assertEqual(section(page, "checkout_cta")["label"], "Save my seat")
        self.assertEqual(offer["presentation"]["post_registration"], {"image": "custom", "image_url": POST_PICTURE})
        self.assertEqual(section(page, "post_registration_offer")["claim_label"], "Yes, add it")
        self.assertEqual(ids["post_registration_product"]["id"], "p_course2")
        self.assertIn("p_course2", json.dumps(offer))
        self.assertNotIn('"p_course"', json.dumps(offer))
        # Step 4: the offer in the room.
        self.assertEqual(event["room_offer"]["appears_at_seconds"], 1800)
        self.assertEqual(ids["room_product"]["id"], "p_course2")
        self.assertIn("p_course2", json.dumps(room))
        # Step 5: the page is where it was.
        was = out["results"]["stored"]["world"]
        self.assertEqual(world["routes"], was["routes"])
        self.assertEqual((page["route"], page["theme"]), (was["pages"][page["page_id"]]["route"], was["pages"][page["page_id"]]["theme"]))
        for row in world["offers"].values():
            validate_offer_document(row)
        validate_page_document(page)

    def assert_nothing_stored(self, out, since="stored"):
        self.assertEqual(writes_since(out, since), [])
        was = out["results"][since]["world"]
        self.assertEqual({k: out["world"][k] for k in ("events", "products", "offers", "pages", "routes")},
                         {k: was[k] for k in ("events", "products", "offers", "pages", "routes")})

    def assert_no_duplicates(self, out):
        was, now = out["results"]["stored"]["world"], out["world"]
        for kind in ("events", "products", "offers", "pages", "routes"):
            self.assertEqual(sorted(now[kind]), sorted(was[kind]), kind)

    # ---- Continue and Back only move ---------------------------------------------------------------------

    def test_continue_and_back_send_nothing_at_all_on_any_step(self):
        out = self.edited(*walk(), {"do": "back"}, {"do": "back"}, {"do": "next", "as": "again"})
        self.assertEqual(out["errors"], [])
        for number in range(1, 6):
            with self.subTest(step=number):
                self.assertEqual(out["results"][f"continue{number}"], {"calls": [], "step": number + 1})
        self.assertEqual(out["results"]["again"], {"calls": [], "step": 5})
        self.assert_nothing_stored(out)

    def test_continue_still_says_what_its_step_needs(self):
        out = self.edited({"do": "enter", "step": 1}, {"do": "touch", "set": {"form.title": ""}}, {"do": "next"})
        (error,) = out["errors"]
        self.assertEqual((error["code"], error["step"], out["states"]["a"]["step"]), ("step_incomplete", 1, 1))
        self.assert_nothing_stored(out)

    def test_what_was_typed_on_earlier_steps_is_still_there_on_the_last(self):
        out = self.edited(*walk(), {"do": "snapshot", "as": "review"})
        state = out["results"]["review"]["state"]
        self.assertEqual(state["step"], 6)
        self.assertEqual((state["form"]["title"], state["answers"]["cover_image"]), ("Grow a newsletter", OTHER_COVER))
        self.assertEqual((state["answers"]["button_label"], state["answers"]["room"]["minutes"]), ("Save my seat", 30))

    # ---- Continue, then the X ----------------------------------------------------------------------------

    def test_continue_then_the_x_asks_and_each_answer_does_what_it_says(self):
        for answer, how in ((True, "saved"), ("other", "discarded"), (False, "kept")):
            with self.subTest(answer=answer):
                out = self.edited(*walk(upto=3), {"do": "x", "answer": answer})
                self.assertEqual(out["errors"], [])
                done = out["results"]["x"]
                self.assertEqual((done["how"], done["left"]), (how, how != "kept"))
                (asked,) = done["asked"]
                self.assertEqual((asked["confirmLabel"], asked["otherLabel"], asked["cancelLabel"]),
                                 ("Save and close", "Discard changes", "Keep editing"))
                if how == "saved":
                    world, ids = out["world"], self.ids(out)
                    self.assertEqual(world["events"][EVENT]["title"], "Grow a newsletter")
                    self.assertEqual(world["products"][ids["registration_product"]["id"]]["images"], [OTHER_COVER])
                    self.assertEqual(section(world["pages"][ids["page"]["id"]], "checkout_cta")["label"], "Save my seat")
                else:
                    self.assert_nothing_stored(out)
                    self.assertEqual(done["dirty"], how == "kept")
                    self.assertEqual(done["title"], "Build a newsletter" if how == "discarded" else "Grow a newsletter")

    def test_the_x_asks_nothing_and_writes_nothing_when_nothing_changed(self):
        for name, steps in (("only walked", walk([{}] * 5)),
                            ("clicked about", [*walk([{}] * 5, upto=3), {"do": "touch", "set": {}}]),
                            ("typed and put back", [{"do": "enter", "step": 1}, {"do": "touch", "set": {"form.title": "X"}},
                                                    {"do": "next"}, {"do": "touch", "set": {"form.title": "Build a newsletter"}}])):
            for door in ("x", "saveclose", "overview"):
                with self.subTest(name, door=door):
                    out = self.edited(*steps, {"do": door, "answer": True})
                    self.assertEqual(out["errors"], [])
                    done = out["results"][door]
                    self.assertEqual((done["how"], done["left"], done["asked"], done["writes"]), ("clean", True, [], []))
                    self.assert_nothing_stored(out)

    # ---- every step, then each of the three saves --------------------------------------------------------

    def test_changes_on_every_step_then_save_and_close_stores_all_of_them(self):
        out = self.edited(*walk(upto=4), {"do": "saveclose"})
        self.assertEqual(out["errors"], [])
        done = out["results"]["saveclose"]
        self.assertEqual((done["how"], done["left"], done["asked"], done["dirty"]), ("saved", True, [], False))
        self.assert_everything_stored(out)
        self.assert_no_duplicates(out)

    def test_the_three_saves_store_the_same_thing(self):
        stored = {}
        for name, press in (("Save & close", {"do": "saveclose"}), ("Save and return", {"do": "overview", "answer": True}),
                            ("the X, Save and close", {"do": "x", "answer": True}), ("Review, Save changes", {"do": "saveall"})):
            for upto in (2, 6):
                with self.subTest(name, pressed_on_step=upto):
                    out = self.edited(*walk(upto=upto), press)
                    self.assertEqual(out["errors"], [])
                    self.assert_everything_stored(out)
                    self.assert_no_duplicates(out)
                    stored[(name, upto)] = documents(out["world"])
        (first, *others) = stored.values()
        for key, other in zip(list(stored)[1:], others):
            self.assertEqual(other, first, key)

    def test_the_review_step_is_the_same_function_as_the_other_two(self):
        screen = (ROOT / "dashboard/src/components/events/WebinarBuilder.vue").read_text(encoding="utf-8")
        logic = (ROOT / "dashboard/src/composables/webinarBuilder.js").read_text(encoding="utf-8")
        self.assertIn("await (state.created ? saveEverything(state, deps) : runCreation(state, deps));", screen)
        self.assertNotIn("applyChanges", screen)                       # the screen has no other way to save one
        leaving = logic[logic.index("async function leaveSteps("):logic.index("// \"Back to overview\"")]
        self.assertEqual((leaving.count("await saveEverything(state, deps);"), leaving.count("saveDraft")), (1, 0))
        for_later = logic[logic.index("export async function saveForLater("):][:400]
        self.assertIn("if (state.created) {\n    await saveEverything(state, deps);", for_later)
        page_step = (ROOT / "dashboard/src/components/events/builder/StepPage.vue").read_text(encoding="utf-8")
        # Walking past the landing page step of a webinar that exists writes no answer (it would read as a change).
        self.assertIn("if (!state.created && !state.answers.page.preset) state.answers.page.preset = DEFAULT_PRESET;", page_step)

    # ---- discard -----------------------------------------------------------------------------------------

    def test_discard_puts_back_every_step_and_stores_nothing(self):
        for door in ("overview", "x"):
            with self.subTest(door=door):
                out = self.edited({"do": "snapshot", "as": "opened"}, *walk(upto=5), {"do": door, "answer": "other"})
                self.assertEqual(out["errors"], [])
                done, opened = out["results"][door], out["results"]["opened"]["state"]
                self.assertEqual((done["how"], done["left"], done["dirty"]), ("discarded", True, False))
                self.assertEqual(done["answers"], opened["answers"])
                self.assertEqual(done["form"], opened["form"])
                self.assert_nothing_stored(out)

    def test_discard_deletes_no_picture_and_calls_nothing(self):
        """An upload is its own operation and is finished before the wizard hears of it; discarding the
        answer that pointed at it sends nothing -- no delete, no call of any kind."""
        out = self.edited(*walk(upto=3), {"do": "snapshot", "as": "typed"}, {"do": "x", "answer": "other"})
        self.assertEqual(out["world"]["calls"], out["results"]["typed"]["world"]["calls"])

    # ---- a save that fails -------------------------------------------------------------------------------

    def test_a_failed_save_is_not_a_close_and_keeps_what_was_typed(self):
        for match in ("POST /events", "POST /products", "POST /pages", "POST /offers"):
            for door in ("saveclose", "overview", "x"):
                with self.subTest(failing=match, door=door):
                    out = self.edited(*walk(upto=4), {"do": "fault", "faults": [{"match": match, "times": 1}]},
                                   {"do": door, "answer": True}, {"do": "snapshot", "as": "failed"},
                                   {"do": door, "answer": True})
                    (error,) = out["errors"]
                    self.assertEqual(error["at"], door)
                    failed = out["results"]["failed"]["state"]
                    self.assertEqual(failed["step"], 4, "still on the step it was pressed on")
                    self.assertEqual((failed["form"]["title"], failed["answers"]["cover_image"]), ("Grow a newsletter", OTHER_COVER))
                    self.assertEqual((failed["answers"]["button_label"], failed["answers"]["room"]["minutes"]), ("Save my seat", 30))
                    # Trying again finishes it, and makes nothing twice.
                    done = out["results"][door]
                    self.assertEqual((done["how"], done["left"]), ("saved", True))
                    self.assert_everything_stored(out)
                    self.assert_no_duplicates(out)

    def test_a_step_that_still_needs_something_refuses_the_save_before_anything_is_sent(self):
        for door in ("saveclose", "overview", "x"):
            with self.subTest(door=door):
                out = self.edited(*walk(upto=4), {"do": "touch", "set": {"form.rule.days": []}}, {"do": door, "answer": True})
                (error,) = out["errors"]
                self.assertEqual((error["code"], error["step"]), ("step_incomplete", 2))
                self.assertEqual(out["results"][door]["left"], False)
                self.assert_nothing_stored(out)

    def test_the_review_steps_save_changes_has_the_same_rule(self):
        """It had none on a webinar that exists: Review saved whatever the steps held (§26.82)."""
        out = self.edited(*walk(), {"do": "touch", "set": {"form.rule.days": []}}, {"do": "saveall"})
        (error,) = out["errors"]
        self.assertEqual((error["at"], error["code"], error["step"]), ("saveall", "step_incomplete", 2))
        self.assertEqual(out["states"]["a"]["step"], 6, "the screen opens the step; the save itself moves nothing")
        self.assert_nothing_stored(out)

    # ---- a published page --------------------------------------------------------------------------------

    def test_a_published_page_refuses_the_whole_save_and_nothing_is_half_written(self):
        """The title needs the published page changed, which is refused. The other steps' changes, which
        the page would have allowed, are not stored either: one save, all or nothing before it starts."""
        for door in ("saveclose", "overview", "x"):
            with self.subTest(door=door):
                out = run(created(WITH_COVER, POST, ROOM, extra=[{"do": "publish"}, REOPEN, {"do": "snapshot", "as": "stored"},
                                                                 *walk(upto=4), {"do": door, "answer": True}]),
                          products=self.PRODUCTS)
                (error,) = out["errors"]
                self.assertEqual(error["code"], "page_published")
                self.assertIn("Unpublish the webinar", error["message"])
                done = out["results"][door]
                self.assertEqual((done["left"], done["step"], done["title"], done["dirty"]), (False, 4, "Grow a newsletter", True))
                self.assert_nothing_stored(out)
                self.assertEqual([row["status"] for row in out["world"]["pages"].values()], ["published"])

    def test_continue_is_no_way_round_a_published_page(self):
        """It used to be: Continue stored the new title on the event while the published page kept the old."""
        out = run(created(WITH_COVER, extra=[{"do": "publish"}, REOPEN, {"do": "snapshot", "as": "stored"},
                                             {"do": "enter", "step": 1}, {"do": "touch", "set": {"form.title": "Grow a newsletter"}},
                                             {"do": "next"}, {"do": "next"}, {"do": "x", "answer": "other"}]))
        self.assertEqual(out["errors"], [])
        self.assert_nothing_stored(out)
        self.assertEqual(out["world"]["events"][EVENT]["title"], "Build a newsletter")

    def test_a_published_webinar_still_saves_what_its_page_does_not_hold(self):
        out = run(created(WITH_COVER, POST, ROOM, extra=[{"do": "publish"}, REOPEN, {"do": "snapshot", "as": "stored"},
                                                         {"do": "enter", "step": 4}, {"do": "touch", "set": {"answers.room.minutes": 30}},
                                                         {"do": "next"}, {"do": "saveclose"}]),
                  products=self.PRODUCTS)
        self.assertEqual(out["errors"], [])
        self.assertEqual(out["world"]["events"][EVENT]["room_offer"]["appears_at_seconds"], 1800)
        self.assertNotIn("POST /pages", writes_since(out, "stored"))

    # ---- a step's link to another editor (a product's prices, the Landing Page editor) --------------------

    def test_another_editor_opens_at_once_and_nothing_is_written_when_nothing_changed(self):
        for name, steps in (("only walked", walk([{}] * 5, upto=5)),
                            ("typed and put back", [{"do": "enter", "step": 1}, {"do": "touch", "set": {"form.title": "X"}},
                                                    {"do": "touch", "set": {"form.title": "Build a newsletter"}}])):
            with self.subTest(name):
                out = self.edited(*steps, {"do": "editor", "answer": True})
                self.assertEqual(out["errors"], [])
                done = out["results"]["editor"]
                self.assertEqual((done["how"], done["left"], done["asked"], done["writes"]), ("clean", True, [], []))
                self.assert_nothing_stored(out)

    def test_with_something_unsaved_the_tenant_is_told_it_will_be_saved_first(self):
        out = self.edited(*walk(upto=5), {"do": "editor", "answer": True})
        self.assertEqual(out["errors"], [])
        done = out["results"]["editor"]
        (asked,) = done["asked"]
        self.assertEqual(asked, {"title": "Save your changes first?",
                                 "message": "You changed this webinar's settings and have not saved them. "
                                            "They will be saved before the other editor opens.",
                                 "confirmLabel": "Save and open", "cancelLabel": "Keep editing"})
        self.assertNotIn("otherLabel", asked, "no 'discard and go': the other editor would open on what was not changed")
        self.assertEqual((done["how"], done["left"], done["dirty"]), ("saved", True, False))
        self.assert_everything_stored(out)
        self.assert_no_duplicates(out)

    def test_keep_editing_stays_and_sends_nothing(self):
        out = self.edited(*walk(upto=5), {"do": "editor", "answer": False})
        done = out["results"]["editor"]
        self.assertEqual((done["how"], done["left"], done["dirty"], done["title"]), ("kept", False, True, "Grow a newsletter"))
        self.assert_nothing_stored(out)

    def test_a_save_that_fails_or_is_refused_does_not_open_the_other_editor(self):
        failing = self.edited(*walk(upto=5), {"do": "fault", "faults": [{"match": "POST /offers", "times": 1}]},
                              {"do": "editor", "answer": True})
        self.assertEqual([row["at"] for row in failing["errors"]], ["editor"])
        self.assertEqual((failing["results"]["editor"]["left"], failing["results"]["editor"]["step"]), (False, 5))
        published = run(created(WITH_COVER, POST, ROOM, extra=[{"do": "publish"}, REOPEN, {"do": "snapshot", "as": "stored"},
                                                               *walk(upto=5), {"do": "editor", "answer": True}]),
                        products=self.PRODUCTS)
        (error,) = published["errors"]
        self.assertEqual((error["code"], published["results"]["editor"]["left"]), ("page_published", False))
        self.assert_nothing_stored(published)
        incomplete = self.edited(*walk(upto=5), {"do": "touch", "set": {"form.rule.days": []}}, {"do": "editor", "answer": True})
        self.assertEqual((incomplete["errors"][0]["code"], incomplete["results"]["editor"]["left"]), ("step_incomplete", False))
        self.assert_nothing_stored(incomplete)

    def test_a_webinar_still_being_created_saves_its_draft_before_another_editor_as_it_always_did(self):
        out = run([{"do": "new", "set": TITLE}, NEXT, {"do": "set", "set": SCHEDULE}, {"do": "editor", "answer": True}])
        self.assertEqual(out["errors"], [])
        done = out["results"]["editor"]
        self.assertEqual((done["how"], done["left"], done["asked"], done["writes"]), ("draft", True, [], ["POST /events"]))
        (stored,) = out["world"]["events"].values()
        self.assertEqual(stored["schedule"]["days"], [1, 3])

    def test_the_screen_goes_to_the_other_editor_only_through_that_door(self):
        screen = (ROOT / "dashboard/src/components/events/WebinarBuilder.vue").read_text(encoding="utf-8")
        start = screen.index("async function leaveFor(screen, params) {")
        body = screen[start:screen.index("\n}\n", start)]
        self.assertIn("if (!managing.value && !(await leaveSteps(leaveForEditor))) return;", body)
        self.assertLess(body.index("leaveSteps(leaveForEditor)"), body.index("navigateTo?.(screen, params);"))
        self.assertNotIn("saveAndCloseSteps", body)

    # ---- another browser ---------------------------------------------------------------------------------

    def test_a_fresh_browser_reads_back_everything_that_was_saved(self):
        out = self.edited(*walk(upto=4), {"do": "saveclose"}, {**REOPEN, "tab": "b"}, {"do": "enter", "tab": "b", "step": 1},
                       {"do": "x", "tab": "b", "as": "fresh"})
        self.assertEqual(out["errors"], [])
        fresh = out["states"]["b"]
        self.assertEqual((fresh["form"]["title"], fresh["form"]["description"]), ("Grow a newsletter", "From nought to a thousand readers."))
        self.assertEqual((fresh["form"]["rule"]["days"], fresh["form"]["late_join_minutes"]), ([1, 3], 9))
        answers = fresh["answers"]
        self.assertEqual((answers["cover_image"], answers["button_label"]), (OTHER_COVER, "Save my seat"))
        self.assertEqual((answers["post"]["image"], answers["post"]["image_url"], answers["post"]["claim_label"], answers["post"]["product_id"]),
                         ("custom", POST_PICTURE, "Yes, add it", "p_course2"))
        self.assertEqual((answers["room"]["minutes"], answers["room"]["product_id"]), (30, "p_course2"))
        # ...and that browser has nothing unsaved, so its X closes without a question or a write.
        self.assertEqual((out["results"]["fresh"]["how"], out["results"]["fresh"]["asked"]), ("clean", []))

    def test_a_fresh_browser_sees_none_of_what_was_only_typed(self):
        out = self.edited({"do": "snapshot", "as": "opened"}, *walk(upto=5), {**REOPEN, "tab": "b"})
        opened, fresh = out["results"]["opened"]["state"], out["states"]["b"]
        self.assertEqual((fresh["form"], fresh["answers"]), (opened["form"], opened["answers"]))

    def test_saving_twice_and_from_two_doors_makes_nothing_twice(self):
        out = self.edited(*walk(upto=3), {"do": "saveclose"}, {"do": "saveall"}, {"do": "enter", "step": 2},
                       {"do": "touch", "set": {"form.late_join_minutes": 12}}, {"do": "overview", "answer": True},
                       {**REOPEN, "tab": "b"}, {"do": "saveall", "tab": "b"})
        self.assertEqual(out["errors"], [])
        self.assert_no_duplicates(out)
        self.assertEqual(out["world"]["events"][EVENT]["late_join_minutes"], 12)

    # ---- a webinar still being created is what it was ----------------------------------------------------

    def test_an_unfinished_webinar_still_saves_its_draft_at_every_continue(self):
        out = run([{"do": "new", "set": {**TITLE, "form.description": "Practical strategies.", "answers.cover_image": CUSTOM_IMAGE}},
                   {"do": "next", "as": "one"},
                   {"do": "set", "set": {**SCHEDULE, "form.video_url": "https://cdn.example.com/v/a.mp4"}}, {"do": "next", "as": "two"},
                   {"do": "set", "set": {"answers.button_label": "Save my seat", **POST}},
                   {"do": "saveclose"}, {"do": "open", "tab": "b"}])
        self.assertEqual(out["errors"], [])
        for mark in ("one", "two"):
            self.assertEqual([line for line in out["results"][mark]["calls"] if not line.startswith("GET")], ["POST /events"])
        done = out["results"]["saveclose"]
        self.assertEqual((done["how"], done["left"], done["asked"], done["writes"]), ("draft", True, [], ["POST /events"]))
        resumed = out["states"]["b"]
        self.assertEqual((resumed["created"], resumed["step"]), (False, 3))
        self.assertEqual((resumed["form"]["title"], resumed["answers"]["cover_image"], resumed["answers"]["button_label"]),
                         ("Digital Marketing Masterclass", CUSTOM_IMAGE, "Save my seat"))
        self.assertEqual((resumed["answers"]["post"]["enabled"], resumed["answers"]["post"]["product_id"]), (True, "p_course"))
        self.assertEqual((out["world"]["products"].keys() - {"p_course", "p_plain"}, out["world"]["offers"], out["world"]["pages"]),
                         (set(), {}, {}))

    def test_an_unfinished_webinars_x_closes_as_it_always_did(self):
        out = run([{"do": "new", "set": TITLE}, NEXT, {"do": "set", "set": SCHEDULE}, {"do": "snapshot", "as": "typed"},
                   {"do": "x", "answer": True}])
        self.assertEqual(out["errors"], [])
        done = out["results"]["x"]
        self.assertEqual((done["how"], done["left"], done["asked"], done["writes"]), ("clean", True, [], []))

    def test_the_whole_save_is_refused_on_a_webinar_that_is_not_made_yet(self):
        out = run([{"do": "new", "set": TITLE}, {"do": "saveall"}])
        (error,) = out["errors"]
        self.assertEqual(error["code"], "not_created")
        self.assertEqual(out["world"]["events"], {})


class DaysInWords(unittest.TestCase):
    """§25.14: the review reads a schedule's days Sunday first; the stored days are unchanged."""

    def test_sunday_leads_in_the_summary_and_the_document_keeps_its_identifiers(self):
        out = run([{"do": "new", "set": {**TITLE, **SCHEDULE, "form.rule.days": [0, 6, 2], "step": 2}}, NEXT,
                   {"do": "review"}])
        self.assertEqual(out["errors"], [])
        (stored,) = out["world"]["events"].values()
        self.assertEqual(stored["schedule"]["days"], [0, 2, 6])
        words = json.dumps(out["results"]["review"]["rows"])
        self.assertIn("Sun, Mon, Wed at", words)

