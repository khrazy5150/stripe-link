"""The session player stays in step with the session (plans/WEBINAR_SALES.md §26.35 the finding and the
proposal, §26.36 what was built).

The finding, reproduced in Chrome on 2026-12-20: a stall does not pause a video, so after buffering the
player carried on from where it stalled. Ninety slow seconds left a viewer 28.5 s behind for the rest of
the session, and the clock ended the session 28.3 s before they reached the end.

What is held here: the player is compared with the SESSION clock once a second and brought back to it;
nothing happens inside the tolerance, while stalled, while paused, while a seek is under way, before the
start or after the end; a correction waits for the connection to carry the recording, unless the viewer
is past the ceiling; corrections keep a distance that grows when one is followed by a stall, so a slow
connection is not driven into a loop; coming back to the tab is checked at once; and none of it loosens
the forward-seek guard, touches the replay, moves the offer or the end, or credits watching that did
not happen.

The script is the one the renderer emits, run in Node by tests/webinar_playback_harness.mjs against a
stand-in video element and a clock the test moves.
"""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import unittest

from stripe_link.domain.leads import record_attendance
from stripe_link.runtime import webinar_room
from stripe_link.runtime.html import render_page_interactions_script

ROOT = pathlib.Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
HTML = (ROOT / "src/stripe_link/runtime/html.py").read_text(encoding="utf-8")
ROOM = (ROOT / "src/stripe_link/runtime/webinar_room.py").read_text(encoding="utf-8")

_PAGE = render_page_interactions_script({"sections": [{"type": "checkout_cta", "id": "c1"}]}, "")
SCRIPT = _PAGE[_PAGE.index("const autoPlayer = document.querySelector('[data-event-player]');"):
               _PAGE.index("const prOfferEl")]

TOLERANCE = webinar_room.PLAYBACK_DRIFT_TOLERANCE_SECONDS
STEADY = webinar_room.PLAYBACK_STEADY_SECONDS
CEILING = webinar_room.PLAYBACK_DRIFT_CEILING_SECONDS
GAP = webinar_room.PLAYBACK_CORRECTION_GAP_SECONDS
GAP_MAX = webinar_room.PLAYBACK_CORRECTION_GAP_MAX_SECONDS
RELAPSE = webinar_room.PLAYBACK_RELAPSE_SECONDS
RESET = webinar_room.PLAYBACK_IN_STEP_RESET_SECONDS


def play(steps, *, late=60, length=1800, skew=0):
    done = subprocess.run([NODE, str(ROOT / "tests/webinar_playback_harness.mjs")],
                          input=json.dumps({"script": SCRIPT, "steps": steps, "late": late, "length": length,
                                            "skew": skew}),
                          capture_output=True, text=True, check=False, cwd=ROOT)
    assert done.returncode == 0, done.stderr[-2000:]
    out = json.loads(done.stdout)
    # The first position set is the seat on load. Everything after it is a correction.
    # (Before the start there is nothing to seat on: the session position is 0 and so is the player.)
    out["seat"], out["corrections"] = (out["sets"][0] if out["sets"] else None), out["sets"][1:]
    return out


def stall(seconds):
    return ["stall", ["tick", seconds], "resume"]


@unittest.skipUnless(NODE, "node is not installed")
class TheLimitsAreNamedOnceTests(unittest.TestCase):
    def test_the_values_the_author_approved(self):
        self.assertEqual((TOLERANCE, STEADY, CEILING, GAP, GAP_MAX, RELAPSE, RESET), (4, 10, 30, 15, 120, 10, 60))

    def test_the_script_is_written_from_the_constants(self):
        self.assertIn(f"const syncTolerance = {TOLERANCE}, syncCeiling = {CEILING};", SCRIPT)
        self.assertIn(f"const syncSteady = {STEADY} * 1000, syncRelapse = {RELAPSE} * 1000;", SCRIPT)
        self.assertIn(f"const syncGapMin = {GAP} * 1000, syncGapMax = {GAP_MAX} * 1000;", SCRIPT)
        self.assertIn(f"const syncReset = {RESET} * 1000;", SCRIPT)
        for name in ("PLAYBACK_DRIFT_TOLERANCE_SECONDS", "PLAYBACK_STEADY_SECONDS", "PLAYBACK_DRIFT_CEILING_SECONDS",
                     "PLAYBACK_CORRECTION_GAP_SECONDS", "PLAYBACK_CORRECTION_GAP_MAX_SECONDS",
                     "PLAYBACK_RELAPSE_SECONDS", "PLAYBACK_IN_STEP_RESET_SECONDS"):
            self.assertEqual(ROOM.count(f"\n{name} = "), 1, name)
            self.assertIn("{int(" + name + ")}", HTML, name)

    def test_there_is_no_tenant_setting(self):
        for place in ("dashboard/src/composables/webinarBuilder.js", "dashboard/src/composables/eventForm.js",
                      "src/stripe_link/domain/events.py"):
            text = (ROOT / place).read_text(encoding="utf-8").lower()
            for word in ("playback_drift", "playback_correction", "synctolerance", "keepinstep"):
                self.assertNotIn(word, text, f"{word} in {place}")


@unittest.skipUnless(NODE, "node is not installed")
class TheSessionClockIsTheAuthorityTests(unittest.TestCase):
    def test_a_late_arrival_is_seated_at_the_session_position(self):
        out = play([["tick", 5]], late=600)
        self.assertEqual(out["seat"]["to"], 600)
        self.assertEqual(out["corrections"], [])
        self.assertEqual(out["behind"], 0)

    def test_the_position_is_the_servers_clock_not_this_devices(self):
        # A device whose clock is 90 s slow has been told so by the server (`roomSkew`). The seat and the
        # correction both land where the SERVER says the session is.
        out = play([["tick", 5], *stall(20), ["tick", STEADY + 2]], late=600, skew=90)
        self.assertEqual(out["seat"]["to"], 600)
        self.assertEqual(len(out["corrections"]), 1)
        self.assertEqual(out["behind"], 0)
        self.assertIn("const edge = liveEdge();", SCRIPT)
        self.assertIn("autoPlayer.currentTime = edge;", SCRIPT)

    def test_a_healthy_player_is_never_touched(self):
        self.assertEqual(play([["tick", 600]])["corrections"], [])


@unittest.skipUnless(NODE, "node is not installed")
class AfterBufferingTests(unittest.TestCase):
    def test_a_stall_inside_the_tolerance_changes_nothing(self):
        out = play([["tick", 10], *stall(TOLERANCE), ["tick", 120]])
        self.assertEqual(out["corrections"], [])
        self.assertEqual(out["behind"], TOLERANCE)

    def test_a_longer_stall_is_made_up_once_the_recording_has_run_steadily(self):
        out = play([["tick", 10], *stall(12), ["tick", STEADY - 1]])
        self.assertEqual(out["corrections"], [], "not before the quiet period is over")
        self.assertEqual(out["behind"], 12)
        out = play([["tick", 10], *stall(12), ["tick", STEADY + 1]])
        self.assertEqual(len(out["corrections"]), 1)
        self.assertEqual(out["corrections"][0]["at"], 10 + 12 + STEADY)
        self.assertEqual(out["corrections"][0]["to"] - out["corrections"][0]["from"], 12)
        self.assertEqual(out["behind"], 0)

    def test_the_quiet_period_runs_from_when_the_picture_came_back(self):
        self.assertIn("autoPlayer.addEventListener('playing', () => { syncStalledAt = Date.now(); });", SCRIPT)

    def test_nothing_is_done_while_it_is_stalled(self):
        out = play([["tick", 10], "stall", ["tick", 25]])
        self.assertEqual(out["corrections"], [])
        self.assertIn("if (autoPlayer.readyState < 3) return;", SCRIPT)

    def test_it_stays_in_step_afterwards(self):
        out = play([["tick", 10], *stall(12), ["tick", 300]])
        self.assertEqual(len(out["corrections"]), 1)
        self.assertEqual(out["behind"], 0)

    def test_past_the_ceiling_it_does_not_wait_for_a_quiet_period(self):
        out = play([["tick", 10], *stall(CEILING + 5), ["tick", 2]])
        self.assertEqual(len(out["corrections"]), 1)
        self.assertEqual(out["corrections"][0]["at"], 10 + CEILING + 5 + 1)
        self.assertEqual(out["behind"], 0)

    def test_just_under_the_ceiling_it_waits(self):
        out = play([["tick", 10], *stall(CEILING), ["tick", 2]])
        self.assertEqual(out["corrections"], [])


@unittest.skipUnless(NODE, "node is not installed")
class NoLoopOnASlowConnectionTests(unittest.TestCase):
    """A connection that cannot carry the recording: it stalls again soon after every correction."""

    def slow(self, rounds):
        # Each round: fall 8 s behind in two stalls a few seconds apart, then play on.
        steps = [["tick", 10]]
        for _ in range(rounds):
            steps += [*stall(4), ["tick", 3], *stall(4), ["tick", 3]]
        return play(steps + [["tick", 1]], length=7200)

    def test_two_corrections_are_never_closer_than_the_gap(self):
        out = self.slow(40)
        times = [row["at"] for row in out["corrections"]]
        self.assertGreater(len(times), 1)
        for earlier, later in zip(times, times[1:]):
            self.assertGreaterEqual(later - earlier, GAP)

    def test_the_gap_doubles_when_a_correction_is_followed_by_a_stall_and_stops_at_the_cap(self):
        steps = [["tick", 10]]
        # Far behind, corrected at once (ceiling), then a stall right after each correction.
        for _ in range(8):
            steps += [*stall(CEILING + 2), ["tick", 1], *stall(2), ["tick", 400]]
        out = play(steps, length=36000)
        times = [row["at"] for row in out["corrections"]]
        self.assertEqual(len(times), 8)
        self.assertIn("syncGap = Math.min(syncGap * 2, syncGapMax);", SCRIPT)

    def test_many_stalls_after_one_correction_are_charged_once(self):
        # The first prototype doubled on every stall: three stutters after one seek pushed the next
        # correction two minutes away, and a viewer whose connection had recovered stayed late.
        after = [*stall(CEILING + 2), ["tick", 1], "stutter", "stutter", "stutter", "stutter", ["tick", 2],
                 *stall(CEILING + 2), ["tick", 2 * GAP + 2]]
        out = play([["tick", 10], *after])
        self.assertEqual(len(out["corrections"]), 2)
        gap = out["corrections"][1]["at"] - out["corrections"][0]["at"]
        self.assertLessEqual(gap, CEILING + 2 + 2 * GAP + 3)
        self.assertGreaterEqual(gap, 2 * GAP)
        self.assertIn("if (!syncCharged && at - syncedAt < syncRelapse)", SCRIPT)

    def test_a_correction_that_holds_does_not_lengthen_the_gap(self):
        out = play([["tick", 10], *stall(CEILING + 2), ["tick", RELAPSE + 5], *stall(CEILING + 2), ["tick", 3]])
        times = [row["at"] for row in out["corrections"]]
        self.assertEqual(len(times), 2)
        self.assertLess(times[1] - times[0], 2 * GAP + CEILING + 5)

    def test_a_minute_in_step_returns_the_gap_to_its_shortest(self):
        self.assertIn("if (at - syncDriftAt >= syncReset) syncGap = syncGapMin;", SCRIPT)
        relapse = [*stall(CEILING + 2), ["tick", 1], *stall(2), ["tick", GAP * 2 + STEADY + 5]]
        out = play([["tick", 10], *relapse, ["tick", RESET + 5], *stall(CEILING + 2), ["tick", 2],
                    *stall(CEILING + 2), ["tick", GAP + 2]])
        times = [row["at"] for row in out["corrections"]]
        # After the reset, the last two corrections are the SHORTEST gap apart (plus the stall between).
        self.assertLessEqual(times[-1] - times[-2], CEILING + 2 + GAP + 3)

    def test_no_correction_is_started_while_a_seek_is_under_way(self):
        self.assertIn("if (!onAir() || autoPlayer.paused || autoPlayer.seeking) return;", SCRIPT)


@unittest.skipUnless(NODE, "node is not installed")
class ComingBackToTheTabTests(unittest.TestCase):
    def test_a_hidden_tab_that_fell_behind_is_checked_the_moment_it_is_shown(self):
        # Hidden: the browser holds the page's timers back. The recording loses 50 s meanwhile.
        out = play([["tick", 10], "hide", ["tick", 120], ["lose", 50], "show"])
        self.assertEqual(len(out["corrections"]), 1)
        self.assertEqual(out["corrections"][0]["at"], 130, "on showing, not a tick later")
        self.assertEqual(out["behind"], 0)

    def test_a_hidden_tab_that_kept_up_is_left_alone(self):
        self.assertEqual(play([["tick", 10], "hide", ["tick", 120], "show", ["tick", 5]])["corrections"], [])

    def test_a_player_the_browser_paused_is_started_at_the_session_position(self):
        # Existing behaviour, kept: a paused player is restarted by keepOnAir and seated by `play`.
        out = play([["tick", 10], "pause", "hide", ["tick", 90], "show", ["tick", 2]])
        self.assertFalse(out["paused"])
        self.assertEqual(out["behind"], 0)
        self.assertIn("document.addEventListener('visibilitychange', () => { if (!document.hidden) { keepOnAir(); keepInStep(); } });",
                      SCRIPT)


@unittest.skipUnless(NODE, "node is not installed")
class WhatIsNotChangedTests(unittest.TestCase):
    def test_a_seek_past_the_session_position_is_still_refused(self):
        out = play([["tick", 10], ["drag", 900], ["tick", 1]])
        self.assertEqual(out["sets"][-1]["to"], 70, "snapped back to the session position")
        self.assertEqual(out["behind"], 0)
        self.assertIn("if (autoPlayer.currentTime > edge + 1) autoPlayer.currentTime = edge;", SCRIPT)

    def test_a_correction_never_lands_past_the_session_position(self):
        out = play([["tick", 10], *stall(CEILING + 20), ["tick", 30]])
        for row in out["corrections"]:
            self.assertLessEqual(row["to"], 60 + row["at"])

    def test_the_clock_still_ends_the_session(self):
        out = play([["tick", 10], *stall(12), ["tick", 100]], late=60, length=120)
        self.assertTrue(out["paused"])
        late = [row for row in out["corrections"] if row["at"] > 60]
        self.assertEqual(late, [], "nothing is corrected after the end")

    def test_nothing_is_corrected_before_the_start(self):
        out = play([["tick", 30]], late=-600)
        self.assertEqual(out["corrections"], [])
        self.assertTrue(out["paused"])

    def test_the_replay_player_is_a_different_element_and_is_not_touched(self):
        self.assertIn("const autoPlayer = document.querySelector('[data-event-player]');", SCRIPT)
        self.assertNotIn("data-room-replay", SCRIPT)
        replay = ROOM[ROOM.index("const replayBtn = room.querySelector('[data-room-replay]');"):]
        replay = replay[:replay.index("roomReplaying = true;")]
        self.assertIn("film.controls = true;", replay)
        for word in ("keepInStep", "liveEdge", "syncTolerance"):
            self.assertNotIn(word, replay)

    def test_the_offer_and_the_end_are_still_the_servers(self):
        # The room decides the offer from the server's answer and its own clock; the player script names
        # neither, before or after this change.
        for word in ("roomState", "applyOffer", "offer"):
            self.assertNotIn(word, SCRIPT.split("const keepInStep")[1].split("keepOnAir();")[0])

    def test_the_player_still_starts_itself(self):
        self.assertIn("setInterval(() => { keepOnAir(); keepInStep(); }, 1000);", SCRIPT)


class SkippingForwardIsNotWatchingTests(unittest.TestCase):
    """Analytics. A correction moves the playhead; it must not be counted as time watched."""

    def test_watched_time_is_the_time_between_reports_not_the_distance_moved(self):
        lead = record_attendance({}, position=600, now=1000)
        lead = record_attendance(lead, position=630, now=1030)
        # The player was 25 s behind and has just been brought back: the position jumps 55 s in 30 s.
        jumped = record_attendance(lead, position=685, now=1060)
        steady = record_attendance(lead, position=660, now=1060)
        self.assertEqual(jumped["attendance"]["watched_seconds"], 60)
        self.assertEqual(jumped["attendance"]["watched_seconds"], steady["attendance"]["watched_seconds"])

    def test_how_far_they_got_is_a_position_and_says_so(self):
        lead = record_attendance(record_attendance({}, position=600, now=1000), position=685, now=1030)
        self.assertEqual(lead["attendance"]["furthest_position"], 685)
        self.assertEqual(lead["attendance"]["watched_seconds"], 30)

    def test_the_rooms_played_counter_credits_at_most_a_tick_across_a_jump(self):
        # "Really played" seconds are what make a visit count as watching (MIN_PLAYBACK_SECONDS). The
        # counter adds the playhead's advance since the last tick, capped, and nothing during a seek.
        self.assertIn("const playhead = film && !film.paused && !film.seeking ? film.currentTime : -1;", ROOM)
        self.assertIn("if (playhead > roomPlayedAt && roomPlayedAt >= 0) roomPlayed += Math.min(playhead - roomPlayedAt, 1.5);", ROOM)


if __name__ == "__main__":
    unittest.main()
