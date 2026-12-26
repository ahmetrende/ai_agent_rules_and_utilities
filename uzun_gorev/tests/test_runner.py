"""Tests of the runner loop. The clock is fake, the sections are scripted, all files are real."""
import collections
import os
import subprocess
import threading
import time
import unittest
from unittest import mock

from uzun_gorev import runner
from uzun_gorev.limits import Reading
from uzun_gorev.runner import Runner, after_section, prepare_worktree, retry_delay
from uzun_gorev.section import Config, SectionEnd
from uzun_gorev.task import TaskError, submit
from uzun_gorev.tests.helpers import TaskCase

START = 1798221600.0
HOUR = 3600


class Clock:
    """now() and sleep(). at() plans an action for a moment of this clock."""

    def __init__(self):
        self.time = START
        self.plan = []

    def now(self):
        return self.time

    def at(self, seconds, action):
        self.plan.append((START + seconds, action))

    def sleep(self, seconds):
        self.time += seconds
        for item in [item for item in self.plan if item[0] <= self.time]:
            self.plan.remove(item)
            item[1]()


Call = collections.namedtuple("Call", "n kind message at")


class RunnerCase(TaskCase):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        self.calls = []
        self.script = []  # one dict for each work section, see run_section()
        self.reports = []  # the same for report sections. Default: the report is written
        self.usage = lambda now: Reading(now, 10, 10, now + HOUR, now + 86400, False, "usage")
        self.org = mock.patch.object(runner, "org_id", side_effect=lambda claude: "org-1").start()
        mock.patch.object(runner, "run_section", self.run_section).start()
        self.addCleanup(mock.patch.stopall)
        self.runner = Runner(self.config())

    def config(self, **fields):
        return Config(claude="claude", **dict({"now": self.clock.now, "sleep": self.clock.sleep,
                                               "read_usage": lambda _, now: self.usage(now)}, **fields))

    def run_section(self, task, n, kind, message, cfg):
        """One scripted section. close: row numbers that it finishes. do: called before the end."""
        self.calls.append(Call(n, kind, message, self.clock.time - START))
        if kind == "rapor":
            step = self.reports.pop(0) if self.reports else {"report": "asıl rapor"}
        else:
            step = self.script.pop(0)
        self.clock.time += step.get("takes", 60)
        text = task.list_text()
        for number in step.get("close", ()):
            path = "bulgular/%s.md" % number
            self.write(task.path(path), "bulgu")
            text = "".join(line.replace("[ ]", "[x]").split(" → ")[0].rstrip() + " → " + path + "\n"
                           if "] %s. " % number in line else line for line in text.splitlines(True))
        task.write_list(text)
        if "report" in step:
            time.sleep(0.02)  # the file time must be later than the start of the section
            self.write(task.path("rapor.md"), step["report"])
        if "do" in step:
            step["do"](task)
        return SectionEnd(step.get("cause", "kendi"), step.get("error", False), step.get("result", {}),
                          step.get("reading"), step.get("context", 1000), "oturum-%d" % n)

    def submit(self, **front):
        return submit(self.make_task(**front))

    def reading(self, five=10, weekly=10, five_reset=None, overage=False):
        return Reading(self.clock.time, five, weekly, five_reset, None, overage, "event")


class AfterSectionTest(RunnerCase):
    def test_after_section_first_match_wins(self):
        def end(cause, error=False, reading=None):
            return SectionEnd(cause, error, {}, reading, 0, "s")
        cases = [
            (end("ek-kullanim", True), 1, 1, None, "durdu"),
            (end("kendi", True), 0, 0, None, "hata"),
            (end("baglam", True), 1, 1, None, "hata"),
            (end("sessizlik", True), 1, 1, None, "hata"),
            (end("limit-hafta"), 0, 1, None, "rapor"),
            (end("limit-hafta"), 1, 1, None, "haftalik-limit"),
            (end("kendi", reading=self.reading(10, 80)), 1, 1, None, "haftalik-limit"),
            (end("limit-5", True), 1, 1, None, "bekle-5"),
            (end("kendi", reading=self.reading(95, 10)), 1, 1, None, "bekle-5"),
            (end("baglam-kesildi", True), 1, 1, None, "yeni"),
            (end("kullanici", True), 0, 1, "iptal", "iptal"),
            (end("kullanici"), 1, 1, "duraklat", "duraklatildi"),
            (end("baglam"), 1, 1, "duraklat", "duraklatildi"),
        ]
        for number, (section_end, open_jobs, closed, request, want) in enumerate(cases):
            task = self.submit(folder="g%d" % number)
            if request:
                task.add_request(request, "")
            with self.subTest(number=number, want=want):
                self.assertEqual(after_section(task, section_end, open_jobs, closed), want)

    def test_only_full_sections_count_for_progress(self):
        for cause, want in (("limit-5", ["bekle-5"] * 3), ("servis", ["yeni"] * 3),
                            ("baglam", ["yeni", "durdu"]), ("kendi", ["yeni", "durdu"]),
                            ("baglam-kesildi", ["yeni", "durdu"])):
            task = self.submit(folder=cause)
            end = SectionEnd(cause, cause in ("baglam-kesildi", "servis"), {}, None, 0, "s")
            with self.subTest(cause):
                self.assertEqual([after_section(task, end, 1, 0) for _ in want], want)

    def test_a_closed_job_starts_the_count_again(self):
        task = self.submit()
        end = SectionEnd("baglam", False, {}, None, 0, "s")
        self.assertEqual([after_section(task, end, 1, closed) for closed in (0, 1, 0, 0)],
                         ["yeni", "yeni", "yeni", "durdu"])

    def test_a_section_that_got_a_decision_is_not_idle(self):
        task = self.submit()
        end = SectionEnd("kendi", False, {}, None, 0, "s")
        self.assertEqual(after_section(task, end, 1, 0), "yeni")
        task.add_request("karar", "1. A Karar: evet")
        task.take_requests()
        self.assertEqual(after_section(task, end, 1, 0), "yeni")
        task.close_decisions()
        self.assertEqual(after_section(task, end, 1, 0), "durdu")


class RunTaskTest(RunnerCase):
    def test_sections_until_the_list_is_closed_then_the_report(self):
        task = self.submit()
        self.script = [{"close": [1, 2], "cause": "baglam"}, {"close": [3]}]
        self.assertEqual(self.runner.run_task(task), "bitti")
        self.assertEqual([(c.n, c.kind) for c in self.calls], [(1, "is"), (2, "is"), (3, "rapor")])
        self.assertTrue(self.calls[1].message.startswith("[uzun-gorev bölüm 2]"))
        state = task.state()
        self.assertEqual((state["durum"], state["bolum"], len(state["bolumler"])), ("bitti", 3, 3))
        self.assertEqual([r["kapanan"] for r in state["bolumler"]], [2, 1, 0])
        self.assertEqual(self.read(task.path("rapor.md")), "asıl rapor")

    def test_end_states(self):
        task = self.submit()
        self.script = [{"close": [1, 3], "do": lambda t: t.write_list(t.list_text().replace("[ ] 2.", "[?] 2."))}]
        self.assertEqual(self.runner.run_task(task), "karar-bekliyor")

    def test_answer_during_the_report_section_goes_on(self):
        task = self.submit(rows="- [ ] 1. a\n")
        ask = {"do": lambda t: t.write_list("- [?] 1. a\n")}
        self.script = [ask, {"close": [1]}]
        self.reports = [{"report": "bir", "do": lambda t: t.write_list("- [ ] 1. a Karar: evet\n")}]
        self.assertEqual(self.runner.run_task(task), "bitti")
        self.assertEqual([c.kind for c in self.calls], ["is", "rapor", "is", "rapor"])

    def test_answer_in_the_moment_of_the_end_is_not_lost(self):
        task = self.submit(rows="- [ ] 1. a\n")
        write, late = Runner._write_short_report, ["- [ ] 1. a Karar: evet\n"]

        def write_and_answer(service, t):
            write(service, t)
            if t.state()["durum"] == "karar-bekliyor" and late:
                t.write_list(late.pop())  # `cevap` saw the old state and did not queue the task
        self.script = [{"do": lambda t: t.write_list("- [?] 1. a\n")}, {"close": [1]}]
        with mock.patch.object(Runner, "_write_short_report", write_and_answer):
            self.assertEqual(self.runner.run_task(task), "bitti")

    def test_message_without_open_jobs_gets_a_work_section(self):
        task = self.submit(rows="- [ ] 1. a\n")
        self.script = [{"close": [1], "do": lambda t: t.add_request("mesaj", "şunu da ekle")},
                       {"do": lambda t: t.take_requests()}]
        self.assertEqual(self.runner.run_task(task), "bitti")
        self.assertEqual([c.kind for c in self.calls], ["is", "is", "rapor"])

    def test_message_that_no_section_took_keeps_the_task_open(self):
        task = self.submit(rows="- [ ] 1. a\n")
        self.script = [{"close": [1]}, {"do": lambda t: t.take_requests()}]
        self.reports = [{"report": "bir", "do": lambda t: t.add_request("mesaj", "şunu da ekle")}]
        self.assertEqual(self.runner.run_task(task), "bitti")
        self.assertEqual([c.kind for c in self.calls], ["is", "rapor", "is", "rapor"])

    def test_message_of_a_cut_section_is_delivered_again(self):
        task = self.submit()
        taken = []

        def take(t):
            taken.append(t.take_requests())
        task.add_request("mesaj", "şunu da ekle")
        self.script = [{"cause": "baglam-kesildi", "error": True, "close": [1], "do": take}, {"close": [2, 3], "do": take}]
        self.assertEqual(self.runner.run_task(task), "bitti")
        self.assertEqual(taken, [[("mesaj", "şunu da ekle")]] * 2)

    def test_a_decision_is_in_the_first_message_of_the_next_section_and_not_sent_again(self):
        task = self.submit(rows="- [ ] 1. a\n")
        waiting = []

        def decide(t):  # one that the hook delivered, one that no batch took
            for text in ("1. a Karar: evet", "1. a Karar: hemen"):
                t.add_decision("- " + text)
                t.add_request("karar", text)
                if not waiting:
                    waiting.append(t.take_requests())
        self.script = [{"do": decide}, {"close": [1], "do": lambda t: waiting.append(t.take_requests())}]
        self.assertEqual(self.runner.run_task(task), "bitti")
        self.assertIn("- 1. a Karar: evet\n- 1. a Karar: hemen", self.calls[1].message)
        self.assertIn("yeniden dene", self.calls[1].message)
        self.assertEqual(waiting, [[("karar", "1. a Karar: evet")], []])
        self.assertEqual(task.delivered_decisions(), [])

    def test_a_decision_that_the_section_carried_out_is_not_asked_again(self):
        task = self.submit(rows="- [ ] 1. a\n- [ ] 2. b\n")

        def decide(t):
            t.add_request("karar", "1. a Karar: evet")
            t.take_requests()
        self.script = [{"close": [1], "do": decide}, {"close": [2]}]
        self.assertEqual(self.runner.run_task(task), "bitti")
        self.assertNotIn("yeniden dene", self.calls[1].message)

    def test_job_dropped_without_the_user_is_opened(self):
        task = self.submit()

        def drop(t):
            t.write_list(t.list_text().replace("[ ] 2.", "[-] 2."))
        self.script = [{"close": [1], "do": drop}, {"close": [2, 3]}]
        self.assertEqual(self.runner.run_task(task), "bitti")
        self.assertIn("- 2. B", self.calls[1].message)
        self.assertNotIn("[-]", task.list_text())

    def test_job_dropped_after_a_message_of_the_user_stays_dropped(self):
        task = self.submit()
        task.add_request("mesaj", "2. işi bırak")

        def drop(t):
            t.take_requests()
            t.write_list(t.list_text().replace("[ ] 2.", "[-] 2."))
        self.script = [{"close": [1, 3], "do": drop}]
        self.assertEqual(self.runner.run_task(task), "bitti")
        self.assertIn("[-] 2.", task.list_text())

    def test_changed_task_file_is_written_back(self):
        task = self.submit()
        given = self.read(task.path("gorev.md"))
        self.script = [{"close": [1], "do": lambda t: self.write(t.path("gorev.md"), given + "\n## Kararlar\n- sil\n")},
                       {"close": [2, 3]}]
        self.runner.run_task(task)
        self.assertNotIn("- sil", self.calls[1].message)
        self.assertEqual(self.read(task.path("gorev.md")), given)
        self.assertIn("gorev.md", self.read(task.path("olaylar.log")))

    def test_list_repairs_run_after_each_section(self):
        task = self.submit()

        def damage(t):
            t.write_list(t.list_text().replace("- [ ] 2. B → bulgular/02.md\n", "").replace("[ ] 3.", "[x] 3."))
        self.script = [{"close": [1], "do": damage}, {"close": [2, 3]}]
        self.assertEqual(self.runner.run_task(task), "bitti")
        self.assertIn("- 2. B", self.calls[1].message)
        self.assertIn("- 3. C", self.calls[1].message)
        self.assertEqual(task.state()["bolumler"][0]["kapanan"], 1)

    def test_rows_that_a_section_added_get_numbers(self):
        task = self.submit(rows="- [ ] 1. a\n")
        self.script = [{"close": [1], "do": lambda t: t.write_list(t.list_text() + "- [ ] yeni iş\n")}, {"close": [2]}]
        self.assertEqual(self.runner.run_task(task), "bitti")
        self.assertIn("2. yeni iş", task.list_text())

    def test_no_progress_stops_with_a_reason(self):
        task = self.submit()
        self.script = [{"cause": "baglam"}, {"cause": "baglam"}]
        self.assertEqual(self.runner.run_task(task), "durdu")
        self.assertIn("hiçbir iş kapanmadı", task.state()["neden"])
        self.assertIn("hiçbir iş kapanmadı", self.read(task.path("rapor.md")))

    def test_denied_calls_are_kept(self):
        task = self.submit(rows="- [ ] 1. a\n")
        denial = {"tool_name": "Bash", "tool_input": {"command": "rm -r SECRET", "description": "Sil"}}
        self.script = [{"close": [1], "result": {"permission_denials": [denial]}}]
        self.runner.run_task(task)
        self.assertEqual(task.state()["bolumler"][0]["retler"], [{"arac": "Bash", "ne": "Sil"}])
        self.assertNotIn("SECRET", self.read(task.path("durum.json")))

    def test_the_reason_of_a_denied_call_is_kept(self):
        task = self.submit(rows="- [ ] 1. a\n")
        denial = {"tool_name": "Bash", "tool_input": {"description": "Sil"}, "reason": "deny kuralı"}
        self.script = [{"close": [1], "result": {"permission_denials": [denial]}}]
        self.runner.run_task(task)
        self.assertEqual(task.state()["bolumler"][0]["retler"], [{"arac": "Bash", "ne": "Sil", "neden": "deny kuralı"}])

    def test_unexpected_error_stops_only_this_task(self):
        task = self.submit()

        def broken(_):
            raise RuntimeError("beklenmedik")
        self.script = [{"do": broken}]
        self.assertEqual(self.runner.run_task(task), "durdu")
        self.assertIn("beklenmedik", task.state()["neden"])

    def test_a_cancelled_task_does_not_start(self):
        task = self.submit()
        task.update(durum="iptal")
        self.assertEqual(self.runner.run_task(task), "iptal")
        self.assertEqual(self.calls, [])


class LimitTest(RunnerCase):
    def test_waiting_for_the_five_hour_reset(self):
        task = self.submit()
        reset = START + 60 + HOUR
        self.usage = lambda now: Reading(now, 96 if START < now < reset else 2, 10, reset, None, False, "usage")
        states = []
        self.clock.at(600, lambda: states.extend([task.state()["durum"], "limitin açılmasını bekliyor" in
                                                  self.read(task.path("rapor.md"))]))
        self.script = [{"close": [1], "cause": "limit-5"}, {"close": [2, 3]}]
        self.assertEqual(self.runner.run_task(task), "bitti")
        self.assertEqual(states, ["limit-bekliyor", True])
        self.assertEqual(self.calls[1].at, 60 + HOUR + 120)

    def test_waiting_ends_early_when_the_limit_drops(self):
        task = self.submit()
        reset = START + 4 * HOUR
        self.usage = lambda now: Reading(now, 96 if START < now < START + 1000 else 3, 10, reset, None, False, "usage")
        self.script = [{"close": [1], "cause": "limit-5"}, {"close": [2, 3]}]
        self.runner.run_task(task)
        self.assertEqual(self.calls[1].at, 60 + 1800)

    def test_reset_time_unknown(self):
        task = self.submit()
        reads = []

        def usage(now):
            reads.append(now - START)
            return Reading(now, 97 if now < START + 2 * HOUR else 50, 10, None, None, False, "usage")
        self.usage = usage
        self.script = [{"close": [1, 2, 3]}]
        self.runner.run_task(task)
        self.assertEqual(reads[:5], [0, 1800, 3600, 5400, 7200])
        self.assertEqual(self.calls[0].at, 7200)

    def test_limit_of_an_event_counts_when_usage_cannot_be_read(self):
        task = self.submit()
        self.usage = lambda now: None
        limit = Reading(START + 60, 97, 10, START + HOUR, None, False, "event")
        self.script = [{"close": [1], "cause": "limit-5", "reading": limit}, {"close": [2, 3]}]
        self.runner.run_task(task)
        self.assertEqual(self.calls[1].at, HOUR + 120)

    def test_weekly_cap_stops_and_names_the_opening(self):
        task = self.submit()
        self.usage = lambda now: Reading(now, 10, 79 if now == START else 80, None, START + 86400, False, "usage")
        self.script = [{"close": [1], "cause": "limit-hafta"}]
        self.assertEqual(self.runner.run_task(task), "haftalik-limit")
        self.assertIn("2026-12-26 21:00 TR", self.read(task.path("rapor.md")))

    def test_unreadable_weekly_limit_is_a_warning_in_the_report(self):
        task = self.submit()
        self.usage = lambda now: Reading(now, 10, None, None, None, False, "usage")
        self.script = [{"close": [1], "cause": "baglam"}, {"cause": "baglam"}, {"cause": "baglam"}]
        self.runner.run_task(task)
        self.assertIn("Haftalık limit okunamıyor", self.read(task.path("rapor.md")))

    def test_weekly_cap_before_the_first_section(self):
        task = self.submit()
        self.usage = lambda now: Reading(now, 10, 85, None, None, False, "usage")
        self.assertEqual(self.runner.run_task(task), "haftalik-limit")
        self.assertEqual(self.calls, [])

    def test_overage_stops(self):
        task = self.submit()
        self.usage = lambda now: Reading(now, 10, 10, None, None, True, "usage")
        self.assertEqual(self.runner.run_task(task), "durdu")
        self.assertIn("ücretli ek kullanım", task.state()["neden"])

    def test_report_waits_for_the_limit_and_is_not_overwritten(self):
        task = self.submit(rows="- [ ] 1. a\n")
        self.usage = lambda now: Reading(now, 10, 10 if now == START else 80, None, None, False, "usage")
        self.script = [{"close": [1]}]
        self.assertEqual(self.runner.run_task(task), "haftalik-limit")
        self.assertIn("1 işin 1'i bitti.", self.read(task.path("rapor.md")))
        self.usage = lambda now: Reading(now, 10, 10, None, None, False, "usage")
        task.update(durum="kuyrukta")
        self.assertEqual(self.runner.run_task(task), "bitti")
        self.assertEqual(self.read(task.path("rapor.md")), "asıl rapor")

    def test_new_work_after_a_full_report_gets_a_new_short_report(self):
        task = self.submit(rows="- [ ] 1. a\n")
        self.script = [{"close": [1]}]
        self.runner.run_task(task)
        task.write_list(task.list_text() + "- [ ] 2. b\n")
        task.update(durum="kuyrukta", limit={"eski": "biçim"})
        self.script = [{"cause": "baglam"}, {"cause": "baglam"}]
        self.assertEqual(self.runner.run_task(task), "durdu")
        self.assertIn("2 işin 1'i bitti, 1'i açık.", self.read(task.path("rapor.md")))

    def test_report_section_that_the_limit_ended_runs_again(self):
        task = self.submit(rows="- [ ] 1. a\n")
        self.script = [{"close": [1]}]
        self.reports = [{"cause": "limit-5"}, {"report": "ikinci"}]
        self.assertEqual(self.runner.run_task(task), "bitti")
        self.assertEqual(self.read(task.path("rapor.md")), "ikinci")

    def test_report_section_without_a_report_leaves_the_short_one(self):
        task = self.submit(rows="- [ ] 1. a\n")
        self.script = [{"close": [1]}]
        self.reports = [{}]
        self.assertEqual(self.runner.run_task(task), "bitti")
        self.assertIn("1 işin 1'i bitti.", self.read(task.path("rapor.md")))


class ErrorTest(RunnerCase):
    def test_retry_delay(self):
        self.assertEqual([retry_delay(n) for n in range(1, 7)], [60, 300, 900, 1800, 1800, 1800])

    def test_errors_back_off_and_stop_after_six_hours(self):
        task = self.submit()
        bad = {"error": True, "takes": 0, "result": {"result": "API Error: 500"}}
        self.script = [dict(bad) for _ in range(30)]
        self.assertEqual(self.runner.run_task(task), "durdu")
        starts = [c.at for c in self.calls]
        self.assertEqual([b - a for a, b in zip(starts, starts[1:])][:5], [60, 300, 900, 1800, 1800])
        self.assertGreaterEqual(starts[-1], 6 * HOUR)
        self.assertLess(starts[-1], 6 * HOUR + 1800)
        self.assertIn("API Error: 500", task.state()["neden"])

    def test_errors_of_sections_that_close_jobs_do_not_add_up(self):
        task = self.submit(rows="".join("- [ ] %d. a\n" % n for n in range(1, 6)))
        self.script = [{"close": [n], "error": True, "takes": 2 * HOUR} for n in range(1, 5)] + [{"close": [5]}]
        self.assertEqual(self.runner.run_task(task), "bitti")

    def test_one_good_section_resets_the_count(self):
        task = self.submit()
        bad = {"error": True, "takes": 0}
        self.script = [bad, bad, {"close": [1], "takes": 0}, bad, {"close": [2, 3]}]
        self.runner.run_task(task)
        starts = [c.at for c in self.calls]
        self.assertEqual([b - a for a, b in zip(starts, starts[1:])][:4], [60, 300, 0, 60])

    def test_a_limit_wait_resets_the_count(self):
        task = self.submit()
        reset = START + 8 * HOUR
        self.usage = lambda now: Reading(now, 97 if START < now < reset else 5, 10, reset, None, False, "usage")
        bad = {"error": True, "takes": 7000}  # the limit was reached inside the section
        self.script = [bad, bad, {"close": [1, 2, 3]}]
        self.assertEqual(self.runner.run_task(task), "bitti")

    def test_report_errors_are_tried_again(self):
        task = self.submit(rows="- [ ] 1. a\n")
        self.script = [{"close": [1]}]
        self.reports = [{"error": True, "report": "yarım"}, {"report": "tam"}]
        self.assertEqual(self.runner.run_task(task), "bitti")
        self.assertEqual(self.read(task.path("rapor.md")), "tam")

    def test_wrong_org_stops_before_a_section(self):
        self.org.side_effect = lambda claude: "org-2"
        task = self.submit()
        self.assertEqual(self.runner.run_task(task), "durdu")
        self.assertIn("organizasyon", task.state()["neden"])
        self.assertNotIn("org-2", task.state()["neden"])
        self.assertEqual(self.calls, [])

    def test_unreadable_login_is_tried_again_before_it_stops(self):
        answers = [None, "org-1", "org-1", "org-1", "org-1"]
        self.org.side_effect = lambda claude: answers.pop(0)
        task = self.submit()
        self.script = [{"close": [1, 2, 3]}]
        self.assertEqual(self.runner.run_task(task), "bitti")
        self.assertEqual(self.calls[0].at, 60)
        self.org.side_effect = lambda claude: None
        self.assertEqual(self.runner.run_task(self.submit(folder="b")), "durdu")

    def test_low_disk_stops_before_a_section(self):
        usage = collections.namedtuple("usage", "total used free")
        task = self.submit()
        with mock.patch.object(runner.shutil, "disk_usage", return_value=usage(9, 9, 2 * 1024 ** 3 - 1)):
            self.assertEqual(self.runner.run_task(task), "durdu")
        self.assertIn("2 GB", task.state()["neden"])
        self.assertEqual(self.calls, [])


class UserTest(RunnerCase):
    def test_pause_between_sections(self):
        task = self.submit()
        self.script = [{"close": [1], "do": lambda t: t.add_request("duraklat", "")}]
        self.assertEqual(self.runner.run_task(task), "duraklatildi")
        self.assertIsNone(task.user_stop())

    def test_cancel_in_the_moment_of_another_stop_wins(self):
        task = self.submit()
        self.usage = lambda now: (task.add_request("iptal", ""), Reading(now, 10, 85, None, None, False, "usage"))[1]
        self.assertEqual(self.runner.run_task(task), "iptal")
        self.assertIsNone(task.user_stop())

    def test_cancel_while_waiting_for_a_limit(self):
        task = self.submit()
        self.usage = lambda now: Reading(now, 99, 10, START + 4 * HOUR, None, False, "usage")
        self.clock.at(100, lambda: task.add_request("iptal", ""))
        self.assertEqual(self.runner.run_task(task), "iptal")
        self.assertLess(self.clock.time - START, 120)

    def test_pause_while_waiting_for_a_retry(self):
        task = self.submit()
        self.script = [{"error": True}] * 3
        self.clock.at(400, lambda: task.add_request("duraklat", ""))
        self.assertEqual(self.runner.run_task(task), "duraklatildi")
        self.assertLess(self.clock.time - START, 420)


class RestartTest(RunnerCase):
    def interrupted(self):
        """A task as a crash in section 3 leaves it."""
        task = self.submit()
        self.write(task.start_copy(3), task.list_text())
        task.write_list(task.list_text().replace("- [ ] 2. B → bulgular/02.md\n", ""))
        task.update(durum="calisiyor", bolum=3, oturum="s3", basladi=START - 100, bolumler=[
            {"no": 1, "tur": "is", "basla": 1, "bitis": 2}, {"no": 2, "tur": "is", "basla": 3, "bitis": 4},
            {"no": 3, "tur": "is", "basla": 5}])
        return task

    def run_forever(self, stop_when_idle=True):
        """Run the service loop until it waits for work."""
        def sleep(seconds):
            self.clock.sleep(seconds)
            if stop_when_idle and seconds == runner.IDLE_S:
                self.stop.set()
        self.stop = threading.Event()
        service = Runner(self.config(sleep=sleep, stopping=self.stop.is_set))
        return service.run_forever()

    def test_restart_continues_a_running_task(self):
        older = self.submit(folder="2026-12-24-eski")
        older.update(queued_at=1.0)
        task = self.interrupted()
        self.script = [{"close": [1, 2, 3]}, {"close": [1, 2, 3]}]
        with mock.patch.object(runner, "write_dump") as dump:
            self.run_forever()
        dump.assert_called_once_with(mock.ANY, 3, "s3")
        self.assertEqual([(c.n, c.kind) for c in self.calls], [(4, "is"), (5, "rapor"), (1, "is"), (2, "rapor")])
        self.assertIn("- 2. B", self.calls[0].message)
        self.assertEqual((task.state()["durum"], older.state()["durum"]), ("bitti", "bitti"))
        self.assertEqual(task.state()["bolumler"][2]["sebep"], "servis")

    def test_restart_while_waiting_for_a_limit(self):
        task = self.submit()
        task.update(durum="limit-bekliyor")
        self.script = [{"close": [1, 2, 3]}]
        self.run_forever()
        self.assertEqual(task.state()["durum"], "bitti")

    def test_sigterm_leaves_the_task_resumable(self):
        task = self.submit()
        self.script = [{"close": [1], "cause": "servis", "error": True, "do": lambda _: self.stop.set()}]
        self.run_forever(stop_when_idle=False)
        state = task.state()
        self.assertEqual((state["durum"], state["bolumler"][0]["sebep"]), ("calisiyor", "servis"))
        self.script = [{"close": [2, 3]}]
        self.run_forever()
        self.assertEqual((task.state()["durum"], self.calls[1].n), ("bitti", 2))

    def test_new_version_ends_the_loop_between_sections(self):
        task = self.submit()
        self.script = [{"close": [1]}]
        self.stop = threading.Event()
        service = Runner(self.config())
        with mock.patch.object(service, "version_changed", side_effect=lambda: len(self.calls) == 1):
            service.run_forever()
        self.assertEqual((len(self.calls), task.state()["durum"]), (1, "calisiyor"))

    def test_only_one_runner(self):
        import fcntl
        os.makedirs(self.root, exist_ok=True)
        with open(os.path.join(self.root, ".kilit"), "w") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            self.assertNotEqual(self.run_forever(), 0)

    def test_version_changed(self):
        base = os.path.join(self.home, ".local", "share", "uzun-gorev")
        for name in ("aaa", "bbb"):
            os.makedirs(os.path.join(base, name, "uzun_gorev"))
        current = os.path.join(base, "current")
        self.assertFalse(self.runner.version_changed())  # a run from the repo
        with mock.patch.object(runner, "PACKAGE", os.path.join(base, "aaa", "uzun_gorev")):
            os.symlink("aaa", current)
            self.assertFalse(self.runner.version_changed())
            os.remove(current)
            self.assertFalse(self.runner.version_changed())
            os.symlink("bbb", current)
            self.assertTrue(self.runner.version_changed())


class WorktreeTest(RunnerCase):
    def git(self, *args, cwd=None):
        done = subprocess.run(("git", "-c", "user.name=t", "-c", "user.email=t@example.com") + args,
                              cwd=cwd or self.project, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(done.returncode, 0, done.stdout)
        return done.stdout.decode().strip()

    def setUp(self):
        super().setUp()
        self.git("init", "-q", "-b", "main")
        os.mkdir(os.path.join(self.project, "alt"))
        self.write(os.path.join(self.project, "alt", "a.txt"), "bir")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "ilk")
        self.first = self.git("rev-parse", "HEAD")

    def test_without_a_worktree_the_project_folder_is_used(self):
        self.assertEqual(prepare_worktree(self.submit()), self.project)

    def test_worktree_branch_and_second_call(self):
        task = self.submit(worktree="evet")
        self.write(os.path.join(self.project, "alt", "a.txt"), "iki")
        self.git("commit", "-q", "-a", "-m", "sonraki")  # after the start of the task
        folder = prepare_worktree(task)
        self.assertEqual(folder, task.path("calisma"))
        self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD", cwd=folder), "uzun-gorev/deneme")
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=folder), self.first)
        self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD"), "main")
        self.write(os.path.join(folder, "yeni.txt"), "x")
        self.assertEqual(prepare_worktree(task), folder)
        self.assertTrue(os.path.exists(os.path.join(folder, "yeni.txt")))
        self.assertEqual(task.state()["branch"], "uzun-gorev/deneme")

    def test_half_made_worktree_is_made_again(self):
        task = self.submit(worktree="evet")
        self.git("worktree", "add", "-q", "-b", "uzun-gorev/deneme", task.path("calisma"), "HEAD")
        os.remove(os.path.join(task.path("calisma"), "alt", "a.txt"))  # the crash came in the middle
        folder = prepare_worktree(task)
        self.assertTrue(os.path.exists(os.path.join(folder, "alt", "a.txt")))
        self.assertEqual(self.git("rev-parse", "--abbrev-ref", "HEAD", cwd=folder), task.state()["branch"])

    def test_sub_folder_and_a_branch_name_in_use(self):
        self.git("branch", "uzun-gorev/deneme")
        task = self.submit(worktree="evet", klasor=os.path.join(self.project, "alt"))
        self.assertEqual(prepare_worktree(task), os.path.join(task.path("calisma"), "alt"))
        self.assertEqual(task.state()["branch"], "uzun-gorev/deneme-2")

    def test_worktree_needs_a_git_repo(self):
        with self.assertRaisesRegex(TaskError, "git"):
            self.submit(worktree="evet", klasor=self.home)

    def test_section_runs_in_the_worktree(self):
        task = self.submit(worktree="evet")
        self.script = [{"close": [1, 2, 3]}]
        self.assertEqual(self.runner.run_task(task), "bitti")
        self.assertEqual(task.state()["calisma"], task.path("calisma"))
        self.assertIn("uzun-gorev/deneme", self.calls[0].message)


if __name__ == "__main__":
    unittest.main()
