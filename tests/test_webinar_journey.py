"""The attendee's whole journey, where one screen hands over to the next (plans/WEBINAR_SALES.md §24).

P1 to P3 built the screens. What P4 found on DEV was in the gaps between them: a registrant left on the
form they had just submitted, a declined offer answered inside a dialog that had already closed, a return
from paying that had forgotten which session was theirs, and mails that did not look like the receipt
from the same business. These hold the hand-overs.
"""
import inspect
import json
import shutil
import subprocess
import unittest

from stripe_link.domain import registration_email as mails
from stripe_link.runtime import html
from stripe_link.runtime import webinar_room as room

NODE = shutil.which("node")
SOURCE = inspect.getsource(html)
EVENT = {"title": "The class", "delivery": "auto", "duration_minutes": 60}
OCC = {"occurrence_id": "occ_1", "starts_at": 1_800_000_000, "timezone": "America/Los_Angeles"}
LINK = "https://shop.example/w?r=lead_1&k=tok&o=occ_1"


class AfterRegisteringTheWayOnIsTheRoom(unittest.TestCase):
    def test_a_recorded_session_takes_the_registrant_to_their_room(self):
        self.assertIn("if (enterRoom && !document.querySelector('[data-pr-offer]')) { enterRoom(); return; }", SOURCE)

    def test_only_a_page_with_a_room_and_a_recording(self):
        """A live (meeting-link) event keeps the behaviour it had."""
        self.assertIn("if (joinCta.querySelector('[data-room]') && joinCta.querySelector('[data-event-player]')) {", SOURCE)

    def test_the_tab_remembers_which_session_is_theirs(self):
        """It used to keep the registrant with no session, so a return from paying on a page with
        several sessions opened whichever came first."""
        self.assertIn("JSON.stringify({ r: body.lead_id, k: body.attend_token, o: payload.occurrence_id })", SOURCE)
        self.assertNotIn("k: body.attend_token, o: '' }", SOURCE)

    def test_the_link_is_the_one_the_mail_carries(self):
        block = SOURCE.split("const toRoom = () => {", 1)[1].split("};", 1)[0]
        for part in ("'?r=' + encodeURIComponent(body.lead_id)", "'&k=' + encodeURIComponent(body.attend_token)",
                     "'&o=' + encodeURIComponent(payload.occurrence_id)"):
            self.assertIn(part, block)

    def test_declining_the_offer_goes_on_to_the_room_too(self):
        block = SOURCE.split("prDecline.addEventListener('click', () => {", 1)[1].split("prOfferEl.hidden = true;", 1)[0]
        self.assertIn("if (held.r && held.k && held.o &&", block)
        self.assertIn("window.location.href = window.location.pathname + '?r='", block)

    def test_the_button_that_opened_the_form_goes_once_they_are_registered(self):
        self.assertIn("if (enterRoom) document.querySelectorAll('[data-lead-open]').forEach((el) => { el.style.display = 'none'; });", SOURCE)

    def test_the_offer_does_not_say_the_seat_is_unconfirmed(self):
        """It is shown under "Your seat is held."; "before you're confirmed" contradicted that."""
        self.assertNotIn("before you're confirmed", SOURCE)
        self.assertIn('"One more thing before you go"', SOURCE)


class TheOfferArrivesWhereTheViewerIsLooking(unittest.TestCase):
    """On DEV the card appeared a screen below the player, on a phone and on a laptop."""
    ROOM = "\n".join(room.ROOM_SCRIPT_LINES)

    def test_the_picture_makes_room_for_it(self):
        self.assertIn("room.classList.toggle('has-offer', show);", self.ROOM)
        self.assertIn("    .sl-room.has-offer .sl-room-screen video{max-height:52vh}", room.ROOM_CSS)

    def _reveal(self):
        return self.ROOM.split("if (show && !roomOfferShown) {", 1)[1].split("        };", 1)[0]

    def test_it_is_brought_into_view_once(self):
        block = self._reveal()
        self.assertIn("roomOfferShown = true; roomBeat();", block)
        self.assertIn("if (card && card.getBoundingClientRect().bottom > window.innerHeight) "
                      "card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });", block)

    def test_full_screen_is_left_that_once_so_the_offer_can_be_seen(self):
        # The author's decision of 2026-12-17 (§24.8). Inside the once-only block: a viewer who goes
        # back to full screen is not pulled out again.
        block = self._reveal()
        self.assertIn("document.exitFullscreen ? document.exitFullscreen()", block)
        self.assertIn("document.webkitExitFullscreen()", block)
        self.assertIn("film.webkitDisplayingFullscreen && film.webkitExitFullscreen", block, "a phone's own video full screen")
        self.assertEqual(self.ROOM.count("exitFullscreen ? document.exitFullscreen()"), 1)
        self.assertNotIn(".pause()", block, "the recording keeps playing")


class ASecondRegistrationIsSentToTheInbox(unittest.TestCase):
    def test_the_page_answers_with_one_neutral_instruction(self):
        self.assertIn("if (body && body.status === 'check_inbox') {", SOURCE)
        block = SOURCE.split("if (body && body.status === 'check_inbox') {", 1)[1].split('"            }",', 1)[0]
        self.assertIn("Check your inbox", block)
        self.assertIn("We\\\\'ve processed your registration request. Check your email for webinar access details.", block)
        self.assertIn("Please check your spam or junk folder if you cannot find the email.", block)
        self.assertIn("leadForm.replaceChildren(inbox);", block)
        self.assertIn("return;", block)

    def test_nothing_in_it_leads_anywhere(self):
        block = SOURCE.split("if (body && body.status === 'check_inbox') {", 1)[1].split('"            }",', 1)[0]
        for gone in ("href", "<a", "inboxEl('a'", "inboxEl('button'", "toRoom", "sessionStorage", "data-pr-offer", "attend_token", "lead_id"):
            self.assertNotIn(gone, block)

    def test_it_comes_before_the_room_and_the_offer(self):
        self.assertLess(SOURCE.index("body.status === 'check_inbox'"), SOURCE.index("let enterRoom = null;"))
        self.assertLess(SOURCE.index("body.status === 'check_inbox'"), SOURCE.index("prOffer.hidden = false;"))


@unittest.skipIf(NODE is None, "node is not installed; cannot run the emitted JavaScript")
class TheConfirmationAfterPayingSaysWhereTheSessionStands(unittest.TestCase):
    RETURN = "\n".join(room.PURCHASE_RETURN_SCRIPT_LINES)

    def _status(self, sessions, wanted, now):
        helpers = self.RETURN.split("      if (purchaseTab) {", 1)[0]
        program = f"{helpers}\nconst list = {json.dumps(sessions)};\nconsole.log(JSON.stringify(slSessionStatus(slPickSession(list, {json.dumps(wanted)}, {now}), {now})));"
        return json.loads(subprocess.run([NODE, "-e", program], capture_output=True, text=True, check=True).stdout)

    MINE = {"id": "occ_1", "start": 1000, "end": 1600, "replay_until": 5000}
    OTHER = {"id": "occ_2", "start": 9000, "end": 9600, "replay_until": 0}

    def test_the_four_states_of_their_own_session(self):
        both = [self.OTHER, self.MINE]
        self.assertEqual(self._status(both, "occ_1", 500), "upcoming")
        self.assertEqual(self._status(both, "occ_1", 1000), "running")
        self.assertEqual(self._status(both, "occ_1", 1600), "replay")
        self.assertEqual(self._status(both, "occ_1", 5000), "over")
        self.assertEqual(self._status([{**self.MINE, "replay_until": 0}], "occ_1", 1700), "over")

    def test_it_is_their_session_not_the_next_one(self):
        self.assertEqual(self._status([self.OTHER, self.MINE], "occ_1", 6000), "over")

    def test_no_session_is_no_status(self):
        self.assertEqual(self._status([], "occ_1", 6000), "")

    def test_each_state_has_its_sentence(self):
        for sentence in ("upcoming: 'Your webinar seat is reserved.'", "running: 'Your webinar is still open.'",
                         "replay: 'Your webinar has ended. You can watch the replay.'",
                         "over: pcPaid ? 'Thank you for your purchase. This webinar session has ended.' : 'This webinar session has ended.'"):
            self.assertIn(sentence, self.RETURN)

    def test_a_session_that_is_over_offers_no_way_back_in(self):
        self.assertIn("if (pcStatus && pcStatus !== 'over') {", self.RETURN)

    def test_a_session_the_page_no_longer_carries_is_not_guessed_at(self):
        self.assertIn("const pcGone = Boolean(pcWanted) && !pcSessions.some((s) => s.id === pcWanted);", self.RETURN)
        self.assertIn("const pcStatus = pcGone ? '' : ", self.RETURN)
        self.assertIn("if (pcHead) pcBox.append(pcEl('h3', 'sl-pc-next', pcHead));", self.RETURN)

    def test_the_recording_runs_on_the_registrants_own_session(self):
        # Two hand-scheduled sessions can overlap; the page's "first one running" must not take the
        # player from a registrant whose own session is running (§24.9).
        self.assertIn("const own = (roomOn() && roomSession && now >= roomSession.start && now < roomSession.end) ? roomSession : live;", SOURCE)
        self.assertIn("player.dataset.startsAt = own.start; player.dataset.endsAt = own.end;", SOURCE)
        self.assertNotIn("player.dataset.startsAt = live.start", SOURCE)

    def test_the_room_reads_sessions_by_the_same_rule(self):
        """The confirmation after paying never guessed at a session its page does not carry (`pcGone`).
        Since §26.20 the room does not either: the shared rule is called only for a link naming none."""
        self.assertIn("if (!wanted) return slPickSession(sessions, '', now);", TheOfferArrivesWhereTheViewerIsLooking.ROOM)
        self.assertIn("const pcGone = Boolean(pcWanted) && !pcSessions.some((s) => s.id === pcWanted);", SOURCE if "pcGone" in SOURCE else "\n".join(__import__("stripe_link.runtime.webinar_room", fromlist=["x"]).PURCHASE_RETURN_SCRIPT_LINES))


@unittest.skipIf(NODE is None, "node is not installed; cannot run the emitted JavaScript")
class TheGateHidesTheSalesPageFromARegistrant(unittest.TestCase):
    def _classes(self, search, kept=None):
        script = html.WATCH_GATE_SCRIPT.strip()[len("<script>"):-len("</script>")]
        program = f"""
const added = [];
const location = {{ search: {json.dumps(search)}, pathname: '/w' }};
const sessionStorage = {{ getItem: (key) => key === 'slRegistrant:/w' ? {json.dumps(json.dumps(kept) if kept else None)} : null }};
const document = {{ documentElement: {{ classList: {{ add: (name) => added.push(name), remove: () => {{}} }} }}, querySelector: () => ({{}}) }};
const setTimeout = () => {{}};
{script}
console.log(JSON.stringify(added));
"""
        return json.loads(subprocess.run([NODE, "-e", program], capture_output=True, text=True, check=True).stdout)

    def test_the_link_from_the_mail(self):
        self.assertEqual(self._classes("?r=lead_1&k=tok&o=occ_1"), ["sl-watch"])

    def test_a_tab_that_already_knows_them(self):
        self.assertEqual(self._classes("", {"r": "lead_1", "k": "tok", "o": "occ_1"}), ["sl-watch"])

    def test_a_stranger_sees_the_page(self):
        self.assertEqual(self._classes(""), [])
        self.assertEqual(self._classes("", {"r": "", "k": ""}), [])

    def test_back_from_paying_is_the_confirmation_not_the_room(self):
        kept = {"r": "lead_1", "k": "tok", "o": "occ_1"}
        self.assertEqual(self._classes("?purchase=done&via=page&session_id=cs_test_1", kept), ["sl-purchase"])
        self.assertEqual(self._classes("?purchase=cancelled&via=page", kept), ["sl-purchase"])


class EveryMailARegistrantGetsLooksLikeTheBusinessSentIt(unittest.TestCase):
    """The receipt for what they bought in the room uses the platform's one email shell. So do these."""

    def _all(self):
        signed = {"brand": "Quill & Co", "reply_to": "hello@quill.example"}
        return {
            "confirmation": mails.registration_confirmation(EVENT, OCC, name="Jane", watch_url=LINK, **signed),
            "reminder": mails.registration_reminder(EVENT, OCC, 60, name="Jane", watch_url=LINK, **signed),
            "cancelled": mails.registration_cancelled(EVENT, OCC, name="Jane", **signed),
            "changed": mails.session_time_changed(EVENT, OCC, name="Jane", **signed),
            "next": mails.next_sitting_announced(EVENT, OCC, name="Jane", **signed),
        }

    def test_each_names_the_business_and_says_a_reply_reaches_it(self):
        for name, message in self._all().items():
            with self.subTest(name):
                self.assertIn("Quill &amp; Co", message["html"])
                self.assertIn("Just reply to this email", message["html"])
                self.assertIn('role="presentation"', message["html"], "the shared table shell")

    def test_the_join_button_is_the_shared_button_and_carries_the_link(self):
        for name in ("confirmation", "reminder"):
            with self.subTest(name):
                body = self._all()[name]["html"]
                self.assertIn("Join the session", body)
                self.assertIn("https://shop.example/w?r=lead_1&amp;k=tok&amp;o=occ_1", body)
                self.assertIn('bgcolor="#4f46e5"', body)

    def test_a_title_cannot_carry_markup_into_any_of_them(self):
        for name, build in (("confirmation", mails.registration_confirmation), ("cancelled", mails.registration_cancelled),
                            ("changed", mails.session_time_changed), ("next", mails.next_sitting_announced)):
            with self.subTest(name):
                self.assertNotIn("<script>", build({**EVENT, "title": "<script>x</script>"}, OCC)["html"])
        self.assertNotIn("<script>", mails.registration_reminder({**EVENT, "title": "<script>x</script>"}, OCC, 60)["html"])

    def test_unsigned_they_still_build(self):
        """Callers that do not know the business (and older ones) get the shell without a name."""
        self.assertIn("registered for The class.", mails.registration_confirmation(EVENT, OCC)["html"])

    def test_no_merchant_word_reaches_a_registrant(self):
        for name, message in self._all().items():
            for word in ("upsell", "downsell", "order bump", "funnel", "postage"):
                self.assertNotIn(word, (message["html"] + message["text"] + message["subject"]).lower(), name)


class TheInProgressDotPulses(unittest.TestCase):
    """Author, 2026-12-19: the white dot in the "In progress" pill above the player pulses, with the brand
    dot's own animation. CSS only; only while the session is in progress; still for reduced motion."""
    CSS = "\n".join(room.ROOM_CSS)
    SHEET = "\n".join(html.UNIVERSAL_BUNDLE_TEMPLATE_STYLES)
    RULE = "    .sl-room-pill.is-live .sl-room-dot{animation:sl-brand-pulse 1.8s ease-in-out infinite}"

    def test_it_is_the_brand_dots_animation_and_not_a_second_one(self):
        self.assertIn(self.RULE, room.ROOM_CSS)
        self.assertIn("    .sl-hero-brand-dot.is-pulsing{animation:sl-brand-pulse 1.8s ease-in-out infinite}",
                      html.UNIVERSAL_BUNDLE_TEMPLATE_STYLES)
        self.assertEqual(self.SHEET.count("@keyframes sl-brand-pulse"), 1, "one pulse on the page")
        self.assertNotIn("@keyframes sl-brand-pulse", self.CSS, "the room borrows it; it does not redefine it")
        self.assertIn(self.RULE, html.UNIVERSAL_BUNDLE_TEMPLATE_STYLES, "the room's styles are in the page's one sheet")

    def test_the_badge_keeps_its_words_colours_and_place(self):
        markup = room.render_webinar_room("The class")
        self.assertIn('          <p class="sl-room-pill is-live"><span class="sl-room-dot"></span>In progress</p>', markup)
        self.assertLess(markup.index("In progress</p>"), markup.index("data-room-live-slot"), "above the player")
        self.assertIn("    .sl-room-pill.is-live{background:var(--sl-accent);color:#fff}", room.ROOM_CSS)
        self.assertIn("    .sl-room-dot{width:1rem;height:1rem;border-radius:50%;background:currentColor;display:inline-block;flex:none}",
                      room.ROOM_CSS)

    def test_only_while_the_session_is_in_progress(self):
        """The pill is in the live panel alone, and that panel is hidden (`display:none`, where nothing
        animates) in every other state. No other pill carries a dot, and the red dot beside the title is
        not this one."""
        markup = room.render_webinar_room("The class")
        self.assertEqual(markup.count("sl-room-pill is-live"), 1)
        self.assertIn('<div class="sl-room-panel" data-room-panel="live" hidden>', markup)
        live = markup[markup.index('data-room-panel="live"'):markup.index('data-room-panel="live"') + 400]
        self.assertIn("sl-room-pill is-live", live)
        self.assertIn("    .sl-room-panel[hidden],.sl-room [hidden]{display:none}", room.ROOM_CSS)
        for line in room.ROOM_CSS:
            if "sl-brand-pulse" in line and "prefers-reduced-motion" not in line:
                self.assertEqual(line, self.RULE)
        self.assertNotIn(".sl-room-now .sl-room-dot{animation", self.CSS)

    def test_reduced_motion_stills_it(self):
        self.assertIn("    @media (prefers-reduced-motion:reduce){.sl-room-spinner{animation:none}"
                      ".sl-room-pill.is-live .sl-room-dot{animation:none}}", room.ROOM_CSS)

    def test_no_script_timer_or_request_is_behind_it(self):
        script = "\n".join(room.ROOM_SCRIPT_LINES)
        for word in ("sl-room-dot", "sl-brand-pulse", "is-pulsing", ".animate("):
            self.assertNotIn(word, script, word)


if __name__ == "__main__":
    unittest.main()
