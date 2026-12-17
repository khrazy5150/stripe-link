"""The sessions a recurring schedule produces (plans/WEBINAR_SALES.md §5.1)."""
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from stripe_link.domain import event_schedule as es

NY = ZoneInfo("America/New_York")


def at(text, zone=NY):
    return int(datetime.fromisoformat(text).replace(tzinfo=zone).timestamp())


def local(instants, zone=NY):
    return [datetime.fromtimestamp(t, zone).strftime("%m-%d %H:%M") for t in instants]


WEEKLY = {"kind": "weekly_times", "timezone": "America/New_York", "days": [0, 2], "times": ["19:00", "09:30"]}
HOURLY = {"kind": "every_n_hours", "timezone": "America/New_York", "hours": 2, "first": "08:00", "last": "22:00"}


class WhatARuleProduces(unittest.TestCase):
    def test_weekly_times_on_the_chosen_days_in_local_time(self):
        got = es.sessions_between(WEEKLY, at("2027-01-04T00:00"), at("2027-01-11T00:00"))   # Mon..Sun
        self.assertEqual(local(got), ["01-04 09:30", "01-04 19:00", "01-06 09:30", "01-06 19:00"])

    def test_every_n_hours_restarts_each_local_day(self):
        got = es.sessions_between(HOURLY, at("2027-01-04T00:00"), at("2027-01-06T00:00"))
        day = ["08:00", "10:00", "12:00", "14:00", "16:00", "18:00", "20:00", "22:00"]
        self.assertEqual(local(got), [f"01-04 {t}" for t in day] + [f"01-05 {t}" for t in day])

    def test_the_range_includes_its_start_and_excludes_its_end(self):
        self.assertEqual(local(es.sessions_between(HOURLY, at("2027-01-04T08:00"), at("2027-01-04T10:00"))), ["01-04 08:00"])

    def test_the_local_hour_holds_across_both_clock_changes(self):
        """8:00 stays 8:00. A continuous two-hour count would be 9:00 after March and 7:00 after November."""
        for day in ("2027-03-13", "2027-03-14", "2027-03-15", "2027-11-06", "2027-11-07", "2027-11-08"):
            with self.subTest(day=day):
                got = es.sessions_between(HOURLY, at(f"{day}T00:00"), at(f"{day}T23:59"))
                self.assertEqual(local(got)[0][-5:], "08:00")
                self.assertEqual(len(got), 8)

    def test_spring_forward_a_time_that_does_not_exist_is_skipped(self):
        rule = {"kind": "weekly_times", "timezone": "America/New_York", "days": [6], "times": ["02:30", "03:30"]}
        got = es.sessions_between(rule, at("2027-03-14T00:00"), at("2027-03-15T00:00"))    # 02:00 -> 03:00
        self.assertEqual(local(got), ["03-14 03:30"])
        # The week before, both exist.
        self.assertEqual(len(es.sessions_between(rule, at("2027-03-07T00:00"), at("2027-03-08T00:00"))), 2)

    def test_fall_back_a_time_that_occurs_twice_yields_the_earlier_one_only(self):
        rule = {"kind": "weekly_times", "timezone": "America/New_York", "days": [6], "times": ["01:30"]}
        got = es.sessions_between(rule, at("2027-11-07T00:00"), at("2027-11-08T00:00"))
        self.assertEqual(len(got), 1)
        self.assertEqual(datetime.fromtimestamp(got[0], NY).utcoffset().total_seconds(), -4 * 3600, "still daylight time")

    def test_starts_on_and_ends_on_are_local_dates_inclusive(self):
        rule = {**HOURLY, "starts_on": "2027-01-05", "ends_on": "2027-01-05"}
        got = es.sessions_between(rule, at("2027-01-01T00:00"), at("2027-01-31T00:00"))
        self.assertEqual({t[:5] for t in local(got)}, {"01-05"})

    def test_a_zone_on_the_other_side_of_the_date_line(self):
        rule = {"kind": "weekly_times", "timezone": "Pacific/Auckland", "days": [0], "times": ["09:00"]}
        zone = ZoneInfo("Pacific/Auckland")
        got = es.sessions_between(rule, at("2027-01-03T00:00"), at("2027-01-05T00:00"))
        self.assertEqual(local(got, zone), ["01-04 09:00"])

    def test_manual_a_broken_rule_and_an_empty_range_produce_nothing(self):
        for rule in ({}, None, {"kind": "manual"}, {**WEEKLY, "timezone": "Mars/Olympus"}, {**WEEKLY, "times": ["25:00"]},
                     {**HOURLY, "hours": 5}, {**HOURLY, "first": "22:00", "last": "08:00"}, {**WEEKLY, "days": []}):
            with self.subTest(rule=rule):
                self.assertEqual(es.sessions_between(rule, at("2027-01-04T00:00"), at("2027-01-11T00:00")), [])
        self.assertEqual(es.sessions_between(HOURLY, 100, 100), [])


class AStoredRuleReadsLikeASavedOne(unittest.TestCase):
    def test_numbers_come_back_from_dynamodb_as_decimals(self):
        from decimal import Decimal

        stored = {**WEEKLY, "days": [Decimal(0), Decimal(2)]}
        window = (at("2027-01-04T00:00"), at("2027-01-11T00:00"))
        self.assertEqual(es.sessions_between(stored, *window), es.sessions_between(WEEKLY, *window))
        hourly = {**HOURLY, "hours": Decimal(2)}
        self.assertEqual(es.sessions_between(hourly, *window), es.sessions_between(HOURLY, *window))
        es.validate(stored, duration_minutes=60, now=window[0])
        es.validate(hourly, duration_minutes=60, now=window[0])
        self.assertEqual(es.sessions_between({**WEEKLY, "days": [True]}, *window), [])


class AnIdNamesItsStart(unittest.TestCase):
    def test_the_id_round_trips_and_other_ids_name_nothing(self):
        start = at("2027-01-04T08:00")
        self.assertEqual(es.start_of(es.session_id(start)), start)
        for other in ("occ_abc", "occ_s12", "occ_s17x", "", None, "occ_p2pay1797474600"):
            self.assertEqual(es.start_of(other), 0)

    def test_the_rule_produces_exactly_its_own_instants(self):
        start = at("2027-01-04T08:00")
        self.assertTrue(es.produces(HOURLY, start))
        for wrong in (start + 1, start + 3600, at("2027-01-04T23:00"), 0):
            self.assertFalse(es.produces(HOURLY, wrong))
        self.assertFalse(es.produces({**HOURLY, "ends_on": "2027-01-03"}, start))

    def test_the_next_sessions_extend_the_horizon_only_as_far_as_needed(self):
        now = at("2027-01-04T07:00")
        self.assertEqual(local(es.next_sessions(HOURLY, now=now, count=3)), ["01-04 08:00", "01-04 10:00", "01-04 12:00"])
        monthly = {"kind": "weekly_times", "timezone": "America/New_York", "days": [0], "times": ["19:00"],
                   "starts_on": "2027-02-22"}                       # nothing for seven weeks
        self.assertEqual(local(es.next_sessions(monthly, now=now, count=2)), ["02-22 19:00", "03-01 19:00"])
        self.assertEqual(es.next_sessions({**monthly, "starts_on": "2027-06-01"}, now=now, count=2), [], "past 90 days")
        self.assertEqual(es.next_sessions({**HOURLY, "ends_on": "2027-01-04"}, now=at("2027-01-04T21:00"), count=3),
                         [at("2027-01-04T22:00")], "a sparse rule gives what it has")


class WhatMayBeSaved(unittest.TestCase):
    NOW = at("2027-01-04T07:00")

    def refuse(self, rule, saying, duration=60):
        with self.assertRaises(es.ScheduleError) as raised:
            es.validate(rule, duration_minutes=duration, now=self.NOW)
        self.assertIn(saying, str(raised.exception))

    def test_good_rules_and_manual_are_accepted(self):
        for rule in (None, {}, {"kind": "manual"}, WEEKLY, HOURLY, {**HOURLY, "hours": 1}, {**HOURLY, "days": [0, 1, 2, 3, 4]}):
            with self.subTest(rule=rule):
                es.validate(rule, duration_minutes=60, now=self.NOW)

    def test_overlap_is_refused_with_the_numbers(self):
        self.refuse(HOURLY, "start 120 minutes apart and the recording runs 150 minutes", duration=150)
        self.refuse({**WEEKLY, "times": ["19:00", "20:00"]}, "overlap", duration=90)

    def test_no_more_often_than_hourly(self):
        self.refuse({**WEEKLY, "times": ["19:00", "19:30"]}, "at most once an hour", duration=20)
        self.refuse({**HOURLY, "hours": 5}, "every 1, 2, 3, 4, 6, 8 or 12 hours")

    def test_a_day_that_wraps_into_the_next_is_measured_too(self):
        """23:00 then 00:30 the next morning is ninety minutes apart, not a day."""
        rule = {"kind": "weekly_times", "timezone": "America/New_York", "days": [0, 1, 2, 3, 4, 5, 6], "times": ["23:00", "00:30"]}
        self.refuse(rule, "start 90 minutes apart", duration=120)
        es.validate(rule, duration_minutes=90, now=self.NOW)

    def test_the_clock_change_cannot_squeeze_two_sessions_together(self):
        """01:30 and 03:00 are ninety minutes apart on every night but one: in March they are thirty."""
        rule = {"kind": "weekly_times", "timezone": "America/New_York", "days": [6], "times": ["01:30", "03:00"]}
        self.refuse(rule, "at most once an hour", duration=45)

    def test_shape_errors_speak_to_the_tenant(self):
        self.refuse({"kind": "fortnightly"}, "Choose how sessions repeat")
        self.refuse({**WEEKLY, "timezone": "Mars/Olympus"}, "time zone")
        self.refuse({**WEEKLY, "days": []}, "at least one day")
        self.refuse({**WEEKLY, "days": [7]}, "at least one day")
        self.refuse({**WEEKLY, "times": ["7pm"]}, "19:00")
        self.refuse({**WEEKLY, "times": ["19:00", "19:00"]}, "each one once")
        self.refuse({**HOURLY, "first": "22:00", "last": "08:00"}, "before the first")
        self.refuse({**HOURLY, "starts_on": "next week"}, "2027-01-31")
        self.refuse({**HOURLY, "starts_on": "2027-03-01", "ends_on": "2027-02-01"}, "ends before it starts")
        self.refuse({**WEEKLY, "starts_on": "2026-01-01", "ends_on": "2026-06-01"}, "no sessions")
        self.refuse("weekly", "not valid")

    def test_defaults(self):
        self.assertEqual((es.kind({}), es.kind({"schedule": {"kind": "x"}}), es.kind({"schedule": WEEKLY})),
                         ("manual", "manual", "weekly_times"))
        self.assertEqual([es.sessions_shown(e) for e in ({}, {"sessions_shown": 9}, {"sessions_shown": 0}, {"sessions_shown": 2})], [3, 5, 3, 2])
        self.assertEqual([es.seat_limit(e) for e in ({}, {"seat_limit": 25}, {"seat_limit": -1})], [0, 25, 0])


if __name__ == "__main__":
    unittest.main()
