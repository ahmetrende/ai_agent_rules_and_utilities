"""Tests of the limit readings and the limit decision."""
import os
import stat
import unittest
from unittest import mock

from uzun_gorev.limits import (Reading, decide, fresh, from_event, newest, parse_usage, poll_interval, read_usage,
                               usage_command)
from uzun_gorev.tests.helpers import TaskCase

USAGE = ("You are currently using your subscription to power your Claude Code usage\n\n"
         "Current session: 44% used · 4h 36m of 5h · resets Dec 25, 10am (UTC)\n"
         "Current week (all models): 12% used · day 3 of 7 · resets Dec 29, 1pm (UTC)\n")
NOW = 1798191665.0  # 2026-12-25 09:41 UTC


def reading(five=None, weekly=None, at=NOW, five_reset=None, weekly_reset=None, overage=False, source="usage"):
    return Reading(at, five, weekly, five_reset, weekly_reset, overage, source)


class UsageTextTest(unittest.TestCase):
    def test_usage_text(self):
        r = parse_usage(USAGE, NOW)
        self.assertEqual((r.five_hour, r.weekly, r.overage), (44, 12, False))
        self.assertEqual((r.five_reset, r.weekly_reset), (1798192800.0, 1798549200.0))

    def test_reset_with_minutes_and_over_new_year(self):
        text = USAGE.replace("Dec 25, 10am", "Jan 1, 12:30am")
        self.assertEqual(parse_usage(text, 1798747200.0).five_reset, 1798763400.0)

    def test_noon_and_midnight(self):
        for clock, hour in (("12pm", 12), ("12am", 0), ("11:59pm", 23)):
            text = USAGE.replace("Dec 25, 10am", "Dec 26, " + clock)
            with self.subTest(clock):
                self.assertEqual(int(parse_usage(text, NOW).five_reset // 3600 % 24), hour)

    def test_other_time_zone_gives_no_reset_time(self):
        r = parse_usage(USAGE.replace("10am (UTC)", "1pm (Europe/Istanbul)"), NOW)
        self.assertEqual((r.five_hour, r.five_reset, r.weekly_reset), (44, None, 1798549200.0))

    def test_impossible_date_gives_no_reset_time(self):
        self.assertIsNone(parse_usage(USAGE.replace("Dec 25,", "Foo 45,"), NOW).five_reset)

    def test_overage_text(self):
        self.assertTrue(parse_usage(USAGE.replace("your subscription", "your overages"), NOW).overage)

    def test_unknown_usage_text_is_no_reading(self):
        for text in ("", "Session: 44 percent", "error: not logged in"):
            with self.subTest(text):
                self.assertIsNone(parse_usage(text, NOW))

    def test_one_missing_line_is_not_zero(self):
        r = parse_usage(USAGE.replace("Current session: 44% used", "Current session: unknown"), NOW)
        self.assertEqual((r.five_hour, r.weekly), (None, 12))


class EventTest(unittest.TestCase):
    def test_event(self):
        info = {"isUsingOverage": False, "unifiedWindows": {"five_hour": {"utilization": 0.44, "resetsAt": 5},
                                                            "seven_day": {"utilization": 0.12, "resetsAt": 9}}}
        self.assertEqual(from_event(info, NOW), Reading(NOW, 44, 12, 5, 9, False, "event"))

    def test_event_percent_is_not_cut_down(self):
        # 0.29 * 100 is 28.999999999999996 in floating point
        info = {"unifiedWindows": {"five_hour": {"utilization": 0.29}}}
        self.assertEqual(from_event(info, NOW), Reading(NOW, 29, None, None, None, False, "event"))

    def test_event_with_odd_shapes(self):
        for info in ({}, {"unifiedWindows": None}, {"unifiedWindows": {"five_hour": None, "seven_day": {"utilization": "x"}}}):
            with self.subTest(info):
                self.assertEqual(from_event(info, NOW), Reading(NOW, None, None, None, None, False, "event"))


class NewestTest(unittest.TestCase):
    def test_newest_wins_and_takes_missing_values_from_the_old_one(self):
        old = reading(40, 10, at=NOW - 60, five_reset=NOW + 100, weekly_reset=NOW + 900)
        new = reading(45, None, at=NOW, source="event")
        for pair in ((old, new), (new, old)):
            self.assertEqual(newest(*pair), Reading(NOW, 45, 10, NOW + 100, NOW + 900, False, "event"))

    def test_old_window_that_ended_is_not_taken(self):
        old = reading(96, 10, at=NOW - 60, five_reset=NOW - 10, weekly_reset=NOW + 900)
        self.assertEqual(newest(old, reading(None, 11)), Reading(NOW, None, 11, None, NOW + 900, False, "usage"))

    def test_none(self):
        self.assertIsNone(newest(None, None))
        self.assertEqual(newest(None, reading(1)), reading(1))
        self.assertEqual(newest(reading(1), None), reading(1))


class FreshTest(unittest.TestCase):
    def test_window_after_its_reset_is_unknown(self):
        r = reading(95, 80, at=NOW, five_reset=NOW + 10, weekly_reset=NOW + 20)
        self.assertEqual(fresh(r, NOW + 5), r)
        self.assertEqual((fresh(r, NOW + 10).five_hour, fresh(r, NOW + 10).weekly), (None, 80))
        self.assertIsNone(fresh(r, NOW + 20).weekly)

    def test_without_a_reset_time_the_window_length_counts(self):
        r = reading(95, 80, at=NOW)
        self.assertEqual(fresh(r, NOW + 5 * 3600 - 1).five_hour, 95)
        self.assertIsNone(fresh(r, NOW + 5 * 3600).five_hour)
        self.assertEqual(fresh(r, NOW + 7 * 86400 - 1).weekly, 80)
        self.assertIsNone(fresh(r, NOW + 7 * 86400).weekly)
        self.assertIsNone(fresh(None, NOW))


class DecideTest(unittest.TestCase):
    def test_decide(self):
        cases = [((95, 10), "five_hour"), ((94, 10), "ok"), ((10, 75), "weekly_note"), ((95, 75), "five_hour"),
                 ((95, 80), "weekly"), ((None, 80), "weekly"), ((10, 74), "ok"), ((None, None), "ok")]
        for (five, weekly), want in cases:
            with self.subTest(five=five, weekly=weekly):
                self.assertEqual(decide(reading(five, weekly), 80), want)
        self.assertEqual(decide(reading(99, 99, overage=True), 80), "overage")
        self.assertEqual(decide(None, 80), "ok")

    def test_poll_interval(self):
        for value, want in ((reading(75, 10), 600), (reading(76, 10), 120), (reading(10, 76), 120), (None, 600),
                            (reading(None, None), 600)):
            with self.subTest(value):
                self.assertEqual(poll_interval(value), want)


class ReadUsageTest(TaskCase):
    def script(self, body):
        path = os.path.join(self.home, "claude")
        self.write(path, "#!/bin/sh\n" + body)
        os.chmod(path, stat.S_IRWXU)
        return path

    def test_reads_the_command(self):
        path = self.script("cat <<'EOF'\n%sEOF\n" % USAGE)
        self.assertEqual(read_usage(path, NOW), parse_usage(USAGE, NOW))

    def test_the_times_are_asked_for_in_utc(self):
        path = self.script("echo \"Current session: 1% used · resets Dec 25, 10am ($TZ)\"\n")
        with mock.patch.dict(os.environ, {"TZ": "America/New_York"}):
            self.assertEqual(read_usage(path, NOW).five_reset, 1798192800.0)

    def test_every_failure_is_no_reading(self):
        self.assertIsNone(read_usage(os.path.join(self.home, "yok"), NOW))
        self.assertIsNone(read_usage(self.script("exit 3\n"), NOW))
        self.assertIsNone(read_usage(self.script("printf '\\377\\376'\n"), NOW))

    def test_command_runs_no_hook_and_leaves_no_transcript(self):
        command = usage_command("/x/claude")
        self.assertEqual(command[:3], ["/x/claude", "-p", "/usage"])
        self.assertEqual(command[command.index("--setting-sources") + 1], "")
        self.assertIn("--no-session-persistence", command)
        self.assertIn("--strict-mcp-config", command)


if __name__ == "__main__":
    unittest.main()
