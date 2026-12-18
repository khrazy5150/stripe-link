"""The date a registration page announces is the session its form holds (plans/WEBINAR_SALES.md §25.16).

The Date element printed the first open session at publish and never changed. A visitor who chose the
10:00 session read "8:00" in the page's loudest type above a form holding a seat at 10:00 (author's DEV
walkthrough, 2026-12-17). Their registration was for 10:00 -- the request always read the checked radio --
so the page was wrong about what it was doing, not the server.

Three things have to hold:

* the announcement is written from the SAME session list the form is built from, by the checked radio;
* it is written in the words the form uses, so the two cannot disagree about date, time or zone;
* a page with nothing to choose, or with no event at all, is rendered byte for byte as before.
"""
import inspect
import json
import re
import shutil
import subprocess
import time
import unittest

from stripe_link.runtime import html
from stripe_link.runtime.html import (EVENT_DATE_FOLLOW_SCRIPT_LINES, format_event_date, render_event_date,
                                      render_occurrence_picker)

NODE = shutil.which("node")
SOURCE = inspect.getsource(html)
NOW = int(time.time())
ZONE = "America/Denver"
FIRST, SECOND, THIRD = NOW + 86_400, NOW + 86_400 + 7_200, NOW + 86_400 + 14_400


def occ(occurrence_id, starts, zone=ZONE, **extra):
    return {"occurrence_id": occurrence_id, "starts_at": starts, "timezone": zone, **extra}


EVENT = {"event_id": "ev_1", "title": "Masterclass", "status": "active",
         "occurrences": [occ("o1", FIRST), occ("o2", SECOND), occ("o3", THIRD)]}


class WithAnEvent(unittest.TestCase):
    event = EVENT

    def setUp(self):
        html._RENDER_EVENTS.clear()
        html._RENDER_EVENTS.update({self.event["event_id"]: self.event})
        self.addCleanup(html._RENDER_EVENTS.clear)

    def banner(self, **section):
        return render_event_date({"source": "event", **section}, {})


class TheElementIsMarkedToFollow(WithAnEvent):
    def test_it_still_prints_the_first_open_session_for_a_visitor_with_no_script(self):
        markup = self.banner()
        self.assertIn(f">{format_event_date(FIRST, ZONE, with_time=True)}</time>", markup)

    def test_what_it_prints_is_the_forms_default(self):
        """The same rows, the same formatter: the checked radio and the banner start out identical."""
        picker = render_occurrence_picker(self.event["occurrences"])
        chosen = re.search(r'value="o1" checked /> <span>([^<]+)</span>', picker).group(1)
        self.assertIn(f">{chosen}</time>", self.banner())

    def test_it_is_marked_and_says_whether_it_shows_the_time(self):
        self.assertIn(' data-event-date-follow data-event-date-time="1">', self.banner())
        self.assertIn(' data-event-date-follow data-event-date-time="0">', self.banner(show_time=False))

    def test_the_usual_page_carries_no_list_of_its_own(self):
        """The words are already in the page, in the sessions the form reads."""
        self.assertNotIn("data-event-date-labels", self.banner())
        self.assertNotIn("data-event-date-labels", self.banner(timezone=ZONE))

    def test_a_zone_that_reads_the_same_carries_none_either(self):
        # Phoenix and Denver say the same thing in winter and different things in summer: the list is
        # built from what would be PRINTED, not from the zone's name.
        same = [row for row in ("America/Phoenix", "America/Edmonton")
                if format_event_date(FIRST, row, with_time=True) == format_event_date(FIRST, ZONE, with_time=True)
                and format_event_date(THIRD, row, with_time=True) == format_event_date(THIRD, ZONE, with_time=True)]
        self.assertTrue(same)
        self.assertNotIn("data-event-date-labels", self.banner(timezone=same[0]))

    def test_an_element_told_to_use_another_zone_carries_every_session_in_it(self):
        markup = self.banner(timezone="America/New_York")
        raw = re.search(r'data-event-date-labels="([^"]+)"', markup).group(1)
        labels = json.loads(raw.replace("&quot;", '"'))
        self.assertEqual(labels, {
            "o1": format_event_date(FIRST, "America/New_York", with_time=True),
            "o2": format_event_date(SECOND, "America/New_York", with_time=True),
            "o3": format_event_date(THIRD, "America/New_York", with_time=True),
        })

    def test_a_cancelled_session_is_not_listed(self):
        self.event = {**EVENT, "occurrences": [occ("o1", FIRST), occ("o2", SECOND, status="cancelled")]}
        html._RENDER_EVENTS.update({"ev_1": self.event})
        self.assertNotIn("o2", self.banner(timezone="America/New_York"))


class OtherDatesAreLeftAlone(WithAnEvent):
    """A sale's deadline is not a session, and neither is a date the tenant typed."""

    def test_a_custom_date_is_not_marked(self):
        markup = render_event_date({"source": "custom", "date": FIRST, "timezone": ZONE}, {})
        self.assertIn(">" + format_event_date(FIRST, ZONE, with_time=True) + "</time>", markup)
        self.assertNotIn("data-event-date-follow", markup)

    def test_a_sale_date_is_not_marked(self):
        for source in ("auto", "sale", "flash_sale"):
            markup = render_event_date({"source": source, "timezone": ZONE},
                                       {"sale": {"ends_at": FIRST}, "flash_sale": {"ends_at": SECOND}})
            self.assertTrue(markup)
            self.assertNotIn("data-event-date", markup)

    def test_a_page_with_no_event_renders_no_element_as_before(self):
        html._RENDER_EVENTS.clear()
        self.assertEqual(self.banner(), "")


def announce(banners, sessions, chosen):
    """Run the emitted function against stand-in <time> elements; return its answer and the elements."""
    program = "\n".join(EVENT_DATE_FOLLOW_SCRIPT_LINES) + f"""
const banners = {json.dumps(banners)}.map((b) => ({{
  dataset: b.dataset, textContent: b.text, attrs: {{}}, writes: 0,
  setAttribute(k, v) {{ this.attrs[k] = v; }} }}));
banners.forEach((b) => {{ let text = b.textContent;
  Object.defineProperty(b, 'textContent', {{ get: () => text, set: (v) => {{ text = v; b.writes += 1; }} }}); }});
const answer = announceSession(banners, {json.dumps(sessions)}, {json.dumps(chosen)});
console.log(JSON.stringify({{ answer, banners: banners.map((b) => ({{ text: b.textContent, datetime: b.attrs.datetime || '', writes: b.writes }})) }}));
"""
    return json.loads(subprocess.run([NODE, "-e", program], capture_output=True, text=True, check=True).stdout)


def page_sessions(rows):
    """The list the page carries, built by the renderer's own function for each row."""
    return [{"id": row["occurrence_id"], "start": row["starts_at"], **html._room_session_facts({}, row)}
            for row in rows]


@unittest.skipIf(NODE is None, "node is not installed; cannot run the emitted JavaScript")
class ChoosingASessionRewritesTheAnnouncement(unittest.TestCase):
    ROWS = EVENT["occurrences"]
    SESSIONS = page_sessions(ROWS)
    START = format_event_date(FIRST, ZONE, with_time=True)

    def one(self, chosen, dataset=None, sessions=None):
        banner = {"dataset": dataset or {"eventDateTime": "1"}, "text": self.START}
        return announce([banner], sessions or self.SESSIONS, chosen)

    def test_each_choice_reads_exactly_as_its_radio_does(self):
        """One source of words: what the picker prints for a row is what the banner says for it."""
        picker = render_occurrence_picker(self.ROWS)
        for row in self.ROWS:
            radio = re.search(rf'value="{row["occurrence_id"]}"(?: checked)? /> <span>([^<]+)</span>', picker).group(1)
            self.assertEqual(self.one(row["occurrence_id"])["banners"][0]["text"], radio)

    def test_the_second_session_is_not_the_first(self):
        result = self.one("o2")
        self.assertTrue(result["answer"])
        self.assertEqual(result["banners"][0]["text"], format_event_date(SECOND, ZONE, with_time=True))
        self.assertNotEqual(result["banners"][0]["text"], self.START)

    def test_the_machine_readable_moment_moves_with_it(self):
        stamp = self.one("o3")["banners"][0]["datetime"]
        self.assertEqual(stamp, time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(THIRD)))

    def test_the_default_is_left_as_printed(self):
        """Nothing is rewritten on load: the text is already right, and rewriting it would be a flicker."""
        result = self.one("o1")
        self.assertEqual(result["banners"][0]["text"], self.START)
        self.assertEqual(result["banners"][0]["writes"], 0)

    def test_an_element_that_hides_the_time_shows_the_date_alone(self):
        result = self.one("o2", dataset={"eventDateTime": "0"})
        self.assertEqual(result["banners"][0]["text"], format_event_date(SECOND, ZONE, with_time=False))

    def test_an_element_in_its_own_zone_uses_its_own_words(self):
        eastern = format_event_date(SECOND, "America/New_York", with_time=True)
        result = self.one("o2", dataset={"eventDateTime": "1", "eventDateLabels": json.dumps({"o2": eastern})})
        self.assertEqual(result["banners"][0]["text"], eastern)

    def test_a_damaged_list_falls_back_to_the_sessions_own_words(self):
        result = self.one("o2", dataset={"eventDateTime": "1", "eventDateLabels": "{not json"})
        self.assertEqual(result["banners"][0]["text"], format_event_date(SECOND, ZONE, with_time=True))

    def test_a_session_the_page_does_not_carry_changes_nothing(self):
        result = self.one("ghost")
        self.assertFalse(result["answer"])
        self.assertEqual(result["banners"][0], {"text": self.START, "datetime": "", "writes": 0})

    def test_every_date_element_on_the_page_follows(self):
        """`event_date` may be placed twice (announce and reassure): both say the same thing."""
        both = [{"dataset": {"eventDateTime": "1"}, "text": self.START},
                {"dataset": {"eventDateTime": "0"}, "text": format_event_date(FIRST, ZONE, with_time=False)}]
        result = announce(both, self.SESSIONS, "o3")
        self.assertEqual([b["text"] for b in result["banners"]],
                         [format_event_date(THIRD, ZONE, with_time=True),
                          format_event_date(THIRD, ZONE, with_time=False)])

    def test_a_recurring_events_rebuilt_options_use_the_same_words(self):
        """The script builds a recurring event's radios as `date + ' at ' + time`: the banner's sentence."""
        self.assertIn("next.forEach((s) => pickerEl.append(option(s.id, s.date + ' at ' + s.time, s.start, s.left)));", SOURCE)
        self.assertIn("session.date + ' at ' + session.time", "\n".join(EVENT_DATE_FOLLOW_SCRIPT_LINES))


class ThePageScriptIsWiredToTheChoice(unittest.TestCase):
    """The wiring, pinned. The behaviour itself is run in a browser (plan §25.16)."""

    def test_the_checked_radio_is_the_one_source(self):
        chosen = "'.sl-occurrence:not([hidden]) input[name=\\\"occurrence_id\\\"]:checked'"
        self.assertIn(f"const picked = eventCta.querySelector({chosen});", SOURCE)
        self.assertIn("if (picked) announceSession(dateBanners, sessions, picked.value);", SOURCE)
        # ...and the request reads the same thing, as it always did.
        self.assertIn("const occurrence = leadForm.querySelector('[name=\\\"occurrence_id\\\"]:checked')", SOURCE)
        self.assertIn("payload.occurrence_id = occurrence.value;", SOURCE)

    def test_a_choice_is_followed_at_once(self):
        self.assertIn("eventCta.addEventListener('change', (event) => {", SOURCE)
        self.assertIn("if (event.target && event.target.name === 'occurrence_id') followChosenSession();", SOURCE)

    def test_a_choice_the_page_makes_is_followed_too(self):
        """A session that starts or is refused is unticked and another takes its place, inside
        `applyEventState`; the announcement is brought into line after that, not before."""
        body = SOURCE.split('"        const applyEventState = () => {"', 1)[1].split('"        applyEventState();"', 1)[0]
        moved = body.index("choices[0].checked = true;")
        self.assertLess(moved, body.index("followChosenSession();"))
        self.assertLess(body.index("if (gone && input) input.checked = false;"), moved)
        self.assertLess(body.index("row.querySelector('input').checked = true;"), body.index("followChosenSession();"))

    def test_a_page_with_one_session_is_not_touched(self):
        """One session is a hidden field, not a radio: there is nothing checked to follow."""
        self.assertIn('type="hidden"', render_occurrence_picker([occ("o1", FIRST)]))
        self.assertNotIn("sl-occurrence", render_occurrence_picker([occ("o1", FIRST)]))


if __name__ == "__main__":
    unittest.main()
