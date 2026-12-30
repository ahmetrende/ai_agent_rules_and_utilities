"""Tests of the section hook. Each call is a real process with the payload on stdin."""
import json
import os
import subprocess
import sys
import unittest

from uzun_gorev.prompts import HEADINGS, note_paths
from uzun_gorev.task import submit
from uzun_gorev.tests.helpers import TaskCase

HOOK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "section_hook.py")


class SectionHookTest(TaskCase):
    turn = "is"

    def setUp(self):
        super().setUp()
        self.task = submit(self.make_task(rows="- [ ] 1. A\n- [ ] 2. B\n- [x] 3. C\n"))
        self.write(self.task.start_copy(2), self.task.list_text())

    def raw(self, text):
        env = dict(os.environ, UZUN_GOREV="1", UZUN_GOREV_KLASOR=self.task.folder, UZUN_GOREV_BOLUM="2",
                   UZUN_GOREV_TUR=self.turn)
        done = subprocess.run([sys.executable, HOOK], input=text.encode(), env=env, cwd=self.home,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        return done.stdout.decode()

    def call(self, event, **payload):
        out = self.raw(json.dumps(dict(payload, hook_event_name=event, session_id="s")))
        return json.loads(out) if out else None

    def notes(self, detail="\n".join(HEADINGS)):
        handoff, path, _ = note_paths(self.task, 2)
        self.write(handoff, "devir\n" * 50)
        self.write(path, detail)

    def close_all(self):
        self.task.write_list("- [x] 1. A\n- [?] 2. B\n- [x] 3. C\n")


class PostToolBatchTest(SectionHookTest):
    def test_post_tool_batch_delivers_once(self):
        self.task.add_request("dur", "DUR-METNİ")
        self.task.add_request("mesaj", "tek ' çift \" $HOME")
        out = self.call("PostToolBatch")["hookSpecificOutput"]
        self.assertEqual(out["hookEventName"], "PostToolBatch")
        self.assertIn("DUR-METNİ", out["additionalContext"])
        self.assertIn("tek ' çift \" $HOME", out["additionalContext"])
        self.assertIn("onay değildir", out["additionalContext"])
        self.assertIsNone(self.call("PostToolBatch"))

    def test_subagent_batch_is_skipped(self):
        self.task.add_request("dur", "x")
        self.assertIsNone(self.call("PostToolBatch", agent_id="a1"))
        self.assertEqual(self.task.pending_requests(), [("dur", "x")])

    def test_pause_of_the_user_becomes_a_stop_request(self):
        self.task.add_request("duraklat", "")
        text = self.call("PostToolBatch")["hookSpecificOutput"]["additionalContext"]
        self.assertIn(note_paths(self.task, 2)[0], text)
        self.assertTrue(text.endswith("Dur."))

    def test_decision_reaches_the_running_section_as_an_approval(self):
        self.task.add_request("karar", "4. Push edilsin mi? Karar: Evet")
        text = self.call("PostToolBatch")["hookSpecificOutput"]["additionalContext"]
        self.assertIn("onaydır", text)
        self.assertIn("4. Push edilsin mi? Karar: Evet", text)

    def test_the_context_window_is_written_for_the_runner(self):
        self.assertIsNone(self.task.window(2))
        self.call("PostToolBatch", context_window={"context_window_size": 200000}, agent_id="a1")
        self.assertIsNone(self.task.window(2))
        self.call("PostToolBatch", context_window={"context_window_size": 200000})
        self.assertEqual(self.task.window(2), 200000)
        self.call("Stop", context_window={"context_window_size": "x"})
        self.assertEqual(self.task.window(2), 200000)

    def test_kill_requests_are_left_for_the_runner(self):
        self.task.add_request("iptal", "")
        self.assertIsNone(self.call("PostToolBatch"))
        self.assertEqual(self.task.user_stop(), "iptal")


class StopTest(SectionHookTest):
    def test_stop_with_open_rows_goes_back(self):
        out = self.call("Stop")
        self.assertEqual(out["decision"], "block")
        self.assertIn("2 açık iş", out["reason"])

    def test_stop_without_open_rows_passes(self):
        self.close_all()
        self.assertIsNone(self.call("Stop"))

    def test_stop_after_a_request_checks_the_notes_once(self):
        self.task.add_request("dur", "x")
        self.call("PostToolBatch")
        self.notes("\n".join(HEADINGS[1:]))
        out = self.call("Stop")
        self.assertEqual(out["decision"], "block")
        self.assertIn(HEADINGS[0], out["reason"])
        self.assertNotIn(HEADINGS[1], out["reason"])
        self.assertIsNone(self.call("Stop"))

    def test_missing_note_files_are_named(self):
        self.task.add_request("dur-limit", "x")
        self.call("PostToolBatch")
        reason = self.call("Stop")["reason"]
        for path in note_paths(self.task, 2)[:2]:
            self.assertIn(path, reason)

    def test_stop_after_a_request_with_complete_notes_passes(self):
        self.task.add_request("duraklat", "")
        self.call("PostToolBatch")
        self.notes()
        self.assertIsNone(self.call("Stop"))

    def test_no_notes_are_needed_when_every_job_is_closed(self):
        self.task.add_request("dur", "x")
        self.call("PostToolBatch")
        self.close_all()
        self.assertIsNone(self.call("Stop"))

    def test_weekly_note_is_no_stop_request(self):
        self.task.add_request("not-haftalik", "x")
        self.call("PostToolBatch")
        self.notes()
        self.assertIn("2 açık iş", self.call("Stop")["reason"])

    def test_a_request_that_no_batch_delivered_comes_with_the_stop(self):
        self.close_all()
        self.task.add_request("mesaj", "şunu da ekle")
        out = self.call("Stop")
        self.assertEqual(out["decision"], "block")
        self.assertIn("şunu da ekle", out["reason"])
        self.assertIsNone(self.call("Stop"))

    def test_stop_is_not_blocked_forever(self):
        self.assertEqual([bool(self.call("Stop")) for _ in range(4)], [True, True, True, False])

    def test_progress_between_stops_starts_the_count_again(self):
        for _ in range(3):
            self.call("Stop")
        self.task.write_list("- [x] 1. A\n- [ ] 2. B\n- [x] 3. C\n")
        self.assertIn("1 açık iş", self.call("Stop")["reason"])

    def decide(self, *numbers):
        for number in numbers:
            self.task.add_request("karar", "%s. x Karar: Evet" % number)

    def test_jobs_with_a_decision_of_this_section_may_stay_open(self):
        self.decide(1, 2)
        self.call("PostToolBatch")
        self.assertIsNone(self.call("Stop"))

    def test_a_decision_that_comes_with_the_stop_may_stay_open_too(self):
        self.task.write_list("- [x] 1. A\n- [ ] 2. B\n- [x] 3. C\n")
        self.decide(2)
        self.assertIn("2. x Karar: Evet", self.call("Stop")["reason"])
        self.assertIsNone(self.call("Stop"))

    def test_the_other_open_jobs_still_go_back(self):
        self.decide(1)
        self.call("PostToolBatch")
        reason = self.call("Stop")["reason"]
        self.assertIn("1 açık iş", reason)
        self.assertIn("atla: 1.", reason)

    def test_without_a_decision_no_job_is_skipped(self):
        self.assertNotIn("atla", self.call("Stop")["reason"])

    def test_a_decision_of_an_earlier_section_is_no_reason_to_end(self):
        self.decide(1, 2)
        self.call("PostToolBatch")
        self.task.close_decisions()
        self.assertIn("2 açık iş", self.call("Stop")["reason"])

    def test_a_stop_request_needs_the_notes_for_jobs_with_a_decision_too(self):
        self.decide(1, 2)
        self.task.add_request("dur", "x")
        self.call("PostToolBatch")
        self.assertIn(note_paths(self.task, 2)[0], self.call("Stop")["reason"])

    def test_running_background_work_is_no_early_end(self):
        self.assertIsNone(self.call("Stop", background_tasks=[{"id": "b1", "status": "running"}]))
        self.assertIsNotNone(self.call("Stop", background_tasks=[{"id": "b1", "status": "completed"}]))

    def test_the_watch_of_a_published_artifact_is_no_running_work(self):
        watch = {"id": "s1", "type": "monitor", "status": "running",
                 "description": "live updates for artifact https://claude.ai/artifact/abc (auto-armed on publish)"}
        self.assertIsNotNone(self.call("Stop", background_tasks=[watch]))
        # A job of the Monitor tool has a command: it is running work.
        self.assertIsNone(self.call("Stop", background_tasks=[dict(watch, command="tail -f x")]))

    def test_broken_input_never_fails(self):
        before = len(self.read(self.task.path("olaylar.log")).splitlines())
        self.assertEqual(self.raw("x"), "")
        self.assertEqual(len(self.read(self.task.path("olaylar.log")).splitlines()), before + 1)

    def test_other_events_and_a_missing_folder_do_nothing(self):
        self.assertIsNone(self.call("PreToolUse"))
        done = subprocess.run([sys.executable, HOOK], input=b'{"hook_event_name":"Stop"}', cwd=self.home,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, b"", b""))


class ReportStopTest(SectionHookTest):
    turn = "rapor"

    def times(self, start, report):
        self.write(self.task.path("rapor.md"), "rapor")
        os.utime(self.task.start_copy(2), (start, start))
        os.utime(self.task.path("rapor.md"), (report, report))

    def test_report_section_needs_a_new_report(self):
        self.times(start=200, report=100)
        out = self.call("Stop")
        self.assertEqual(out["decision"], "block")
        self.assertIn(self.task.path("rapor.md"), out["reason"])
        self.assertIsNone(self.call("Stop"))

    def test_report_section_does_not_start_a_job_with_a_new_decision(self):
        self.task.add_request("karar", "4. Push edilsin mi? Karar: Evet")
        text = self.call("PostToolBatch")["hookSpecificOutput"]["additionalContext"]
        self.assertIn("4. Push edilsin mi? Karar: Evet", text)
        self.assertIn("Bu işe başlama", text)
        self.assertNotIn("Sıradaki açık işe geç", text)

    def test_report_section_with_a_new_report_passes(self):
        self.times(start=100, report=200)
        self.assertIsNone(self.call("Stop"))


if __name__ == "__main__":
    unittest.main()
