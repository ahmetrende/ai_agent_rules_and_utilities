"""Tests of one section: a real process (fake_claude.py), real request files and the real hook."""
import json
import os
import sys
import time
import unittest
from unittest import mock

from uzun_gorev import section
from uzun_gorev.limits import Reading
from uzun_gorev.section import Config, build_command, run_section, thresholds
from uzun_gorev.task import submit
from uzun_gorev.tests.helpers import TaskCase

FAKE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_claude.py")
RESULT = {"emit": {"type": "result", "subtype": "success", "is_error": False, "permission_denials": [],
                   "terminal_reason": "completed", "result": "bitti"}}


def context(tokens):
    """One answer of the main thread at this context size."""
    context.count += 1
    usage = {"input_tokens": 2, "cache_creation_input_tokens": 998, "cache_read_input_tokens": tokens - 1000}
    return {"emit": {"type": "assistant", "parent_tool_use_id": None, "message": {
        "id": "msg_%d" % context.count, "model": "claude-opus-5-6", "usage": usage, "content": []}}}


context.count = 0


def readings(*values):
    """A read_usage that gives (five_hour, weekly) pairs, then repeats the last one."""
    left = list(values)

    def read(_claude, now):
        five, weekly = left.pop(0) if len(left) > 1 else left[0]
        return Reading(now, five, weekly, now + 3600, now + 86400, False, "usage")
    return read


class SectionCase(TaskCase):
    def setUp(self):
        super().setUp()
        self.claude = os.path.join(self.home, "claude")
        self.write(self.claude, "#!/bin/sh\nexec '%s' '%s' \"$@\"\n" % (sys.executable, FAKE))
        os.chmod(self.claude, 0o700)
        self.fake_log = os.path.join(self.home, "fake.log")
        self.script = os.path.join(self.home, "script.json")
        env = mock.patch.dict(os.environ, {"FAKE_CLAUDE_LOG": self.fake_log, "FAKE_CLAUDE_SCRIPT": self.script})
        env.start()
        self.addCleanup(env.stop)
        self.task = submit(self.make_task())
        self.write(self.task.start_copy(1), self.task.list_text())

    def config(self, **fields):
        return Config(claude=self.claude, **dict({"kill_wait_s": 5, "read_usage": readings((10, 10))}, **fields))

    def run_steps(self, *steps, kind="is", **fields):
        self.write(self.script, json.dumps(steps))
        return run_section(self.task, 1, kind, "[uzun-gorev bölüm 1]\nmetin", self.config(**fields))

    def fake(self):
        return [json.loads(line) for line in self.read(self.fake_log).splitlines()]

    def kinds(self):
        """Kinds of every request file, delivered or not, in order."""
        names = sorted(name for name in os.listdir(self.task.path("istekler")) if name[0].isdigit())
        return [name.split("-", 1)[1].rsplit(".", 1)[0] for name in names]


class CommandTest(SectionCase):
    def test_thresholds(self):
        self.assertEqual(thresholds(1_000_000), (300_000, 400_000, 450_000))
        self.assertEqual(thresholds(200_000), (120_000, 150_000, 170_000))

    def value(self, command, flag):
        return command[command.index(flag) + 1]

    def test_command(self):
        command = build_command(self.task, "sid", "MESAJ", self.config())
        self.assertEqual(command[:3], [self.claude, "-p", "MESAJ"])
        for flag, want in (("--session-id", "sid"), ("--output-format", "stream-json"), ("--permission-mode", "auto"),
                           ("--permission-prompts", "none"), ("--add-dir", self.task.folder)):
            self.assertEqual(self.value(command, flag), want)
        self.assertIn("--verbose", command)
        self.assertIn("--strict-mcp-config", command)
        self.assertNotIn("--allowedTools", command)
        self.assertNotIn("--model", command)
        self.assertNotIn("bypassPermissions", " ".join(command))
        hooks = json.loads(self.value(command, "--settings"))["hooks"]
        self.assertEqual(sorted(hooks), ["PostToolBatch", "Stop"])

    def test_command_with_settings(self):
        task = submit(self.make_task(folder="b", mcp="evet", model="opus", izinler="Bash(git push origin x), Read"))
        command = build_command(task, "sid", "M", self.config())
        self.assertNotIn("--strict-mcp-config", command)
        self.assertEqual(self.value(command, "--model"), "opus")
        start = command.index("--allowedTools") + 1
        self.assertEqual(command[start:start + 2], ["Bash(git push origin x)", "Read"])
        self.assertTrue(command[start + 2:start + 3] in ([], ["--model"]) or command[start + 2].startswith("--"))


class RunTest(SectionCase):
    def test_plain_section(self):
        end = self.run_steps(context(60000), RESULT)
        self.assertEqual((end.cause, end.is_error, end.context), ("kendi", False, 60000))
        self.assertEqual(end.result["result"], "bitti")
        call = self.fake()[0]
        self.assertEqual((call["stdin"], call["cwd"]), ("", self.project))
        self.assertEqual(call["env"], {
            "UZUN_GOREV": "1", "UZUN_GOREV_KLASOR": self.task.folder, "UZUN_GOREV_BOLUM": "1", "UZUN_GOREV_TUR": "is",
            "UZUN_GOREV_HOME": self.root, "CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS": "1800000"})
        self.assertEqual(call["args"][call["args"].index("--session-id") + 1], end.session)
        self.assertEqual(self.task.state()["oturum"], end.session)

    def test_context_requests_go_out_once_each(self):
        end = self.run_steps(context(299000), context(301000), {"wait": "dur"}, {"batch": True}, context(350000),
                             context(401000), {"wait": "dur-2"}, {"batch": True}, context(402000), RESULT)
        self.assertEqual((end.cause, end.is_error), ("baglam", False))
        self.assertEqual(self.kinds(), ["dur", "dur-2"])
        answers = [row["answer"]["hookSpecificOutput"]["additionalContext"] for row in self.fake() if "hook" in row]
        self.assertIn("ilk açık işi bitir", answers[0])
        self.assertIn("İKİNCİ", answers[1])

    def test_no_request_below_the_limit(self):
        self.assertEqual(self.run_steps(context(299999), RESULT).cause, "kendi")
        self.assertEqual(self.kinds(), [])

    def test_a_jump_over_both_limits_gives_only_the_second_request(self):
        self.run_steps(context(410000), {"wait": "dur-2"}, context(350000), RESULT)
        self.assertEqual(self.kinds(), ["dur-2"])

    def test_kill_at_the_top(self):
        end = self.run_steps(context(451000), {"sleep": 20})
        self.assertEqual((end.cause, end.is_error), ("baglam-kesildi", True))
        self.assertEqual(end.result["terminal_reason"], "aborted_streaming")

    def test_smaller_window_of_an_earlier_section_counts(self):
        self.task.update(pencere=200000)
        self.run_steps(context(121000), {"wait": "dur"}, RESULT)
        self.assertEqual(self.kinds(), ["dur"])

    def test_smaller_window_is_known_in_the_first_section(self):
        with mock.patch.dict(os.environ, {"FAKE_CLAUDE_WINDOW": "200000"}):
            end = self.run_steps(context(60000), {"batch": True}, context(121000), {"wait": "dur"}, RESULT)
        self.assertEqual((end.cause, self.kinds()), ("baglam", ["dur"]))

    def test_window_of_the_result_is_kept_for_the_next_section(self):
        result = {"emit": dict(RESULT["emit"], modelUsage={"claude-opus-5-6": {"contextWindow": 200000}})}
        self.run_steps(context(60000), result)
        self.assertEqual(self.task.state()["pencere"], 200000)

    def test_five_hour_limit_asks_and_does_not_wait_for_the_work(self):
        end = self.run_steps(context(60000), {"wait": "dur-limit"}, {"batch": True}, {"sleep": 0.5}, RESULT,
                             poll_s=0.05, read_usage=readings((50, 10), (95, 10)))
        self.assertEqual((end.cause, end.reading.five_hour), ("limit-5", 95))
        self.assertEqual(self.kinds(), ["dur-limit"])

    def test_a_full_context_after_the_limit_request_does_not_ask_to_finish_a_job(self):
        # "dur" allows the first open job. On 2026-12-26 it reached a section that had to stop at the limit.
        end = self.run_steps(context(290000), {"wait": "dur-limit"}, {"batch": True}, context(305000), {"sleep": 0.3},
                             context(401000), {"wait": "dur-2"}, RESULT, poll_s=0.05, read_usage=readings((95, 10)))
        self.assertEqual((end.cause, self.kinds()), ("limit-5", ["dur-limit", "dur-2"]))

    def test_limit_event_counts_without_a_usage_text(self):
        event = {"emit": {"type": "rate_limit_event", "rate_limit_info": {
            "isUsingOverage": False, "unifiedWindows": {"five_hour": {"utilization": 0.96, "resetsAt": 9e9}}}}}
        end = self.run_steps(event, {"wait": "dur-limit"}, RESULT, read_usage=lambda *_: None)
        self.assertEqual((end.cause, end.reading.source), ("limit-5", "event"))

    def test_a_section_that_does_not_stop_at_the_limit_is_cut(self):
        end = self.run_steps(context(60000), {"sleep": 20}, poll_s=0.05, limit_grace_s=0.5,
                             read_usage=readings((95, 10)))
        self.assertEqual((end.cause, end.is_error, self.kinds()), ("limit-5", True, ["dur-limit"]))

    def test_far_over_the_limit_cuts_at_once(self):
        for five, weekly, cause in ((98, 10, "limit-5"), (10, 83, "limit-hafta")):
            with self.subTest(cause):
                start = time.time()
                end = self.run_steps(context(60000), {"sleep": 20}, poll_s=0.05, read_usage=readings((five, weekly)))
                self.assertEqual((end.cause, end.is_error), (cause, True))
                self.assertLess(time.time() - start, 10)

    def test_the_poll_starts_from_the_last_known_limit(self):
        now = time.time()
        self.task.update(limit={"at": now, "five_hour": 94, "weekly": 10, "five_reset": now + 3600,
                                "weekly_reset": now + 86400, "overage": False, "source": "usage"})
        with mock.patch.object(section.limits, "POLL_FAST_S", 0.1):
            end = self.run_steps(context(60000), {"wait": "dur-limit"}, RESULT, read_usage=readings((95, 10)))
        self.assertEqual(end.cause, "limit-5")

    def test_half_a_usage_text_is_logged(self):
        self.run_steps(context(60000), {"sleep": 0.4}, RESULT, poll_s=0.05, read_usage=readings((10, None)))
        self.assertEqual(self.read(self.task.path("olaylar.log")).count("haftalık limit okunamadı"), 1)

    def test_weekly_note_then_cap(self):
        end = self.run_steps(context(60000), {"wait": "not-haftalik"}, {"sleep": 0.4}, {"wait": "dur-limit"}, RESULT,
                             poll_s=0.1, read_usage=readings((10, 75), (10, 75), (10, 75), (10, 80)))
        self.assertEqual(end.cause, "limit-hafta")
        self.assertEqual(self.kinds(), ["not-haftalik", "dur-limit"])

    def test_weekly_note_is_asked_for_once_in_a_window(self):
        # Without this every section above the note limit would start with writing notes (2026-12-25).
        def run(reset):
            reading = Reading(time.time(), 10, 76, None, reset, False, "usage")
            self.run_steps(context(60000), {"sleep": 0.3}, RESULT, poll_s=0.05, read_usage=lambda *_: reading)
            return self.kinds().count("not-haftalik")
        reset = time.time() + 86400
        self.assertEqual([run(reset), run(reset + 60), run(reset + 7 * 86400)], [1, 1, 2])

    def test_weekly_cap_of_the_task_counts(self):
        self.task.set_setting("haftalik-tavan", "90")
        end = self.run_steps(context(60000), {"sleep": 0.4}, RESULT, poll_s=0.05, read_usage=readings((10, 84)))
        self.assertEqual((end.cause, self.kinds()), ("kendi", []))

    def test_overage_kills_at_once(self):
        event = {"emit": {"type": "rate_limit_event", "rate_limit_info": {"isUsingOverage": True}}}
        end = self.run_steps(event, {"sleep": 20})
        self.assertEqual((end.cause, end.is_error, self.kinds()), ("ek-kullanim", True, []))

    def test_pause_of_the_user_ends_the_section_with_notes(self):
        self.task.add_request("duraklat", "")
        end = self.run_steps(context(60000), {"batch": True}, {"sleep": 0.2}, RESULT)
        self.assertEqual((end.cause, end.is_error), ("kullanici", False))
        self.assertEqual(self.task.user_stop(), "duraklat")

    def test_a_full_context_after_a_pause_does_not_ask_to_finish_a_job(self):
        self.task.add_request("duraklat", "")
        end = self.run_steps(context(60000), {"batch": True}, context(305000), {"sleep": 0.3}, RESULT)
        self.assertEqual((end.cause, self.kinds()), ("kullanici", ["duraklat"]))

    def test_a_pause_after_the_last_event_counts(self):
        end = self.run_steps(RESULT, {"sleep": 0.1}, {"write": [self.task.path("istekler", "1-duraklat.txt"), ""]})
        self.assertEqual(end.cause, "kullanici")

    def test_cancel_and_pause_now_cut_the_section(self):
        for kind in ("iptal", "duraklat-hemen"):
            self.task.add_request(kind, "")
            with self.subTest(kind):
                end = self.run_steps(context(60000), {"sleep": 20})
                self.assertEqual((end.cause, end.is_error, self.task.user_stop()), ("kullanici", True, kind))
            self.task.close_user_stop()

    def test_stop_request_of_the_section_before_is_not_delivered(self):
        self.task.add_request("dur", "eski")
        self.run_steps({"batch": True}, RESULT)
        self.assertIsNone(self.fake()[1]["answer"])

    def test_silence_with_heartbeats_is_cut(self):
        end = self.run_steps(context(60000), {"beat": [100, 0.1]}, silence_s=0.5)
        self.assertEqual((end.cause, end.is_error), ("sessizlik", True))

    def test_a_process_that_ignores_sigint_is_killed(self):
        start = time.time()
        end = self.run_steps({"ignore_sigint": True}, context(451000), {"sleep": 30}, kill_wait_s=0.5)
        self.assertEqual((end.cause, end.is_error, end.result), ("baglam-kesildi", True, None))
        self.assertLess(time.time() - start, 10)

    def test_children_of_a_killed_process_do_not_live_on(self):
        mark = os.path.join(self.home, "cocuk")
        self.run_steps({"child": "sleep 2; touch '%s'" % mark}, {"ignore_sigint": True}, context(451000), {"sleep": 30},
                       kill_wait_s=0.3)
        time.sleep(2.2)
        self.assertFalse(os.path.exists(mark))

    def test_a_claude_that_cannot_start_is_an_error_and_no_crash(self):
        self.write(self.script, "[]")
        end = run_section(self.task, 1, "is", "m", Config(claude=os.path.join(self.home, "yok")))
        self.assertEqual((end.cause, end.is_error), ("kendi", True))
        self.assertIn("başlatılamadı", end.result["result"])

    def test_no_result_event_is_an_error(self):
        end = self.run_steps(context(60000), {"exit": 0})
        self.assertEqual((end.cause, end.is_error, end.result), ("kendi", True, None))

    def test_error_result(self):
        end = self.run_steps({"emit": dict(RESULT["emit"], is_error=True)})
        self.assertEqual((end.cause, end.is_error), ("kendi", True))

    def test_service_stop_cuts_the_section(self):
        end = self.run_steps(context(60000), {"sleep": 20}, stopping=lambda: True)
        self.assertEqual((end.cause, end.is_error), ("servis", True))

    def test_report_section_gets_no_weekly_note(self):
        end = self.run_steps(context(60000), {"sleep": 0.3}, context(301000), {"wait": "dur"}, RESULT, kind="rapor",
                             poll_s=0.05, read_usage=readings((10, 76)))
        self.assertEqual((end.cause, self.kinds()), ("baglam", ["dur"]))
        self.assertEqual(self.fake()[0]["env"]["UZUN_GOREV_TUR"], "rapor")
        self.assertIn("rapor.md", self.task.pending_requests()[0][1])

    def test_work_folder_of_the_state_wins(self):
        other = os.path.join(self.home, "calisma")
        os.mkdir(other)
        self.task.update(calisma=other)
        self.run_steps(RESULT)
        self.assertEqual(self.fake()[0]["cwd"], other)


class DumpTest(SectionCase):
    def test_the_dump_is_written_for_a_cut_section(self):
        projects = os.path.join(self.home, ".claude", "projects", "-bir-proje")
        os.makedirs(projects)
        row = {"type": "user", "timestamp": "2026-12-25T10:00:00.000Z", "isSidechain": False,
               "message": {"role": "user", "content": "ilk mesaj burada"}}
        with mock.patch.object(section.uuid, "uuid4", return_value="11111111-2222-3333-4444-555555555555"):
            end = self.run_steps({"write": [os.path.join(projects, "11111111-2222-3333-4444-555555555555.jsonl"),
                                            json.dumps(row) + "\n"]}, context(451000), {"sleep": 20})
        self.assertEqual(end.cause, "baglam-kesildi")
        self.assertIn("ilk mesaj burada", self.read(self.task.path("notlar", "bolum-1-dokum.md")))

    def test_a_missing_transcript_is_only_logged(self):
        self.assertFalse(self.run_steps(context(60000), RESULT).is_error)
        self.assertFalse(os.path.exists(self.task.path("notlar", "bolum-1-dokum.md")))
        self.assertIn("transcript", self.read(self.task.path("olaylar.log")))


if __name__ == "__main__":
    unittest.main()
