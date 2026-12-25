"""Tests of the commands, and one run of the whole service with a fake claude."""
import contextlib
import fcntl
import io
import json
import os
import signal
import subprocess
import sys
import time
import unittest
from unittest import mock

from uzun_gorev import cli
from uzun_gorev.prompts import HEADINGS, note_paths
from uzun_gorev.task import submit
from uzun_gorev.tests.helpers import TaskCase

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), "uzun-gorev")
QUESTION = "- [x] 3. c → bulgular/3.md\n- [?] 4. Push edilsin mi? A: evet, B: hayır\n"


class CliCase(TaskCase):
    def run_cli(self, *args, stdin=""):
        """Run a command. Returns (exit code, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        source = io.TextIOWrapper(io.BytesIO(stdin.encode("utf-8")), encoding="utf-8")
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch.object(sys, "stdin", source):
            code = cli.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def ok(self, *args, **kwargs):
        code, out, err = self.run_cli(*args, **kwargs)
        self.assertEqual((code, err), (0, ""))
        return out

    def fails(self, *args, **kwargs):
        code, _, err = self.run_cli(*args, **kwargs)
        self.assertEqual(code, 1)
        self.assertTrue(err.startswith("HATA: "), err)
        return err

    def submit(self, state=None, **front):
        task = submit(self.make_task(**front))
        if state:
            task.update(durum=state)
        return task

    def with_question(self, state="karar-bekliyor"):
        task = self.submit(state)
        task.write_list(QUESTION)
        return task

    def runner_lock(self):
        handle = open(os.path.join(self.root, ".kilit"), "w")
        self.addCleanup(handle.close)
        fcntl.flock(handle, fcntl.LOCK_EX)


class StatusTest(CliCase):
    def test_start_and_status(self):
        out = self.ok("baslat", self.make_task())
        self.assertIn("2026-12-25-deneme", out)
        self.assertRegex(self.ok("durum"), r"kuyrukta.*0/3 iş")

    def test_start_of_a_broken_folder(self):
        self.assertIn("klasör", self.fails("baslat", self.make_task(klasor="/yok")).lower())

    def test_status_warns_when_the_service_is_not_running(self):
        self.submit()
        self.assertIn("yürütücü çalışmıyor", self.ok("durum"))
        self.runner_lock()
        self.assertNotIn("yürütücü çalışmıyor", self.ok("durum"))

    def test_no_warning_for_a_task_that_waits_for_nobody(self):
        self.submit("bitti")
        self.assertNotIn("yürütücü", self.ok("durum"))

    def test_status_shows_context_limits_and_reason(self):
        self.submit("durdu").update(bolum=4, baglam=123456, neden="Diskte yer yok.", limit={
            "at": 0, "five_hour": 44, "weekly": 12, "five_reset": 1798192800.0, "weekly_reset": None,
            "overage": False, "source": "usage"})
        out = self.ok("durum")
        for part in ("bölüm 4", "123K", "%44", "2026-12-25 13:00 TR", "%12", "Diskte yer yok."):
            self.assertIn(part, out)

    def test_status_of_two_tasks_shows_both(self):
        self.submit(folder="a", ad="Bir")
        self.submit(folder="b", ad="Ikinci")
        out = self.ok("durum")
        self.assertTrue("a: kuyrukta" in out and "b: kuyrukta" in out, out)

    def test_status_json(self):
        self.with_question()
        rows = json.loads(self.ok("durum", "--json"))
        self.assertEqual(len(rows), 1)
        self.assertEqual({key: rows[0][key] for key in ("ad", "durum", "kararlar", "yurutucu")}, {
            "ad": "2026-12-25-deneme", "durum": "karar-bekliyor", "yurutucu": False,
            "kararlar": [{"no": "4", "metin": "4. Push edilsin mi? A: evet, B: hayır"}]})

    def test_a_task_with_a_broken_state_file_is_named(self):
        self.submit()
        os.makedirs(os.path.join(self.root, "bozuk"))
        self.write(os.path.join(self.root, "bozuk", "durum.json"), "{")
        code, out, err = self.run_cli("durum")
        self.assertEqual(code, 0)
        self.assertIn("2026-12-25-deneme", out)
        self.assertIn(os.path.join("bozuk", "durum.json"), err)

    def test_no_task(self):
        self.assertIn("görev yok", self.fails("durum"))

    def test_wrong_use(self):
        for args in ((), ("olmayan",), ("mesaj",), ("izle", "--son", "otuz")):
            with self.subTest(args):
                self.assertEqual(self.run_cli(*args)[0], 2)


class MessageTest(CliCase):
    def test_message_from_stdin_is_kept_byte_for_byte(self):
        task = self.submit()
        text = "tek ' çift \" dolar $HOME `x`\r\nikinci satır ğüşıöç\n"
        self.ok("mesaj", "-", stdin=text)
        self.assertEqual(task.pending_requests(), [("mesaj", text)])

    def test_message_with_a_name(self):
        self.submit(folder="a", ad="Bir")
        task = self.submit(folder="b", ad="İki")
        self.ok("mesaj", "iki", "merhaba")
        self.assertEqual(task.pending_requests(), [("mesaj", "merhaba")])

    def test_message_starts_a_task_that_waits_for_a_decision(self):
        task = self.with_question()
        task.update(asil_rapor=True)
        self.ok("mesaj", "şunu da ekle")
        self.assertEqual((task.state()["durum"], task.state()["asil_rapor"]), ("kuyrukta", False))

    def test_message_of_a_stopped_task_names_the_next_command(self):
        self.submit("durdu")
        self.assertIn("surdur", self.ok("mesaj", "x"))

    def test_empty_message_and_closed_task(self):
        task = self.submit()
        self.assertIn("boş", self.fails("mesaj", "-", stdin=" \n"))
        task.update(durum="bitti")
        self.assertIn("kapandı", self.fails("mesaj", "x"))
        self.assertEqual(task.pending_requests(), [])

    def test_two_tasks_need_a_name(self):
        self.submit(folder="a", ad="Bir")
        self.submit(folder="b", ad="İki")
        for command in (("mesaj", "x"), ("duraklat",), ("rapor",)):
            err = self.fails(*command)
            self.assertTrue("  a" in err and "  b" in err, err)


class AnswerTest(CliCase):
    def test_answer_updates_list_and_task_file_and_queues(self):
        task = self.with_question()
        task.update(asil_rapor=True)
        self.ok("cevap", "4", "Evet")
        self.assertIn("- [ ] 4. Push edilsin mi? A: evet, B: hayır Karar: Evet\n", task.list_text())
        self.assertRegex(task.approvals(), r"(?s)## Kararlar\n- \d{4}-\d\d-\d\d \d\d:\d\d TR\. 4\. Push edilsin mi\? "
                                           r"A: evet, B: hayır Karar: Evet$")
        state = task.state()
        self.assertEqual((state["durum"], state["asil_rapor"]), ("kuyrukta", False))

    def test_answer_from_stdin_with_a_name(self):
        task = self.with_question()
        self.ok("cevap", "deneme", "4", "-", stdin="Evet,\nmain'e `x`\n")
        self.assertIn("Karar: Evet, main'e `x`\n", task.list_text())

    def test_answer_of_a_running_or_stopped_task_does_not_change_its_state(self):
        for number, state in enumerate(("calisiyor", "durdu", "haftalik-limit")):
            task = submit(self.make_task(folder="g%d" % number))
            task.write_list(QUESTION)
            task.update(durum=state)
            self.ok("cevap", task.name, "4", "Evet")
            self.assertEqual(task.state()["durum"], state)
            self.assertIn("[ ] 4.", task.list_text())
            self.assertEqual(len(task.pending_requests()), 1 if state == "calisiyor" else 0)

    def test_answer_goes_to_the_running_section_too(self):
        task = self.with_question("calisiyor")
        self.ok("cevap", "4", "Evet")
        (kind, text), = task.pending_requests()
        self.assertEqual(kind, "karar")
        self.assertIn("Push edilsin mi? A: evet, B: hayır Karar: Evet", text)

    def test_answer_of_a_wrong_number(self):
        task = self.with_question()
        for number in ("3", "9"):
            self.assertIn("%s numaralı bekleyen karar yok" % number, self.fails("cevap", number, "Evet"))
        self.assertIn("boş", self.fails("cevap", "4", " "))
        self.assertEqual((task.list_text(), task.state()["durum"]), (QUESTION, "karar-bekliyor"))
        self.assertNotIn("## Kararlar", self.read(task.path("gorev.md")))


class ControlTest(CliCase):
    def test_pause_now_and_later(self):
        task = self.submit("calisiyor")
        self.ok("duraklat")
        self.ok("duraklat", "--hemen")
        self.assertEqual([kind for kind, _ in task.pending_requests()], ["duraklat", "duraklat-hemen"])

    def test_pause_and_cancel_of_a_queued_task_need_no_runner(self):
        task = self.submit()
        self.ok("duraklat")
        self.assertEqual((task.state()["durum"], task.pending_requests()), ("duraklatildi", []))
        self.ok("iptal")
        self.assertEqual((task.state()["durum"], task.pending_requests()), ("iptal", []))

    def test_cancel_of_a_running_task_is_a_request(self):
        task = self.submit("limit-bekliyor")
        self.ok("iptal")
        self.assertEqual((task.state()["durum"], task.user_stop()), ("limit-bekliyor", "iptal"))

    def test_stopped_or_closed_tasks_refuse(self):
        task = self.submit("durdu")
        self.assertIn("durdu", self.fails("duraklat"))
        task.update(durum="bitti")
        self.assertIn("bitti", self.fails("iptal"))

    def test_resume_only_stopped_tasks(self):
        task = self.submit()
        for state in ("durdu", "duraklatildi", "haftalik-limit", "karar-bekliyor"):
            task.update(durum=state, ilerlemesiz=2, asil_rapor=True)
            self.ok("surdur")
            now = task.state()
            self.assertEqual((now["durum"], now["ilerlemesiz"], now["asil_rapor"]), ("kuyrukta", 0, False), state)
        for state in ("bitti", "iptal", "calisiyor", "kuyrukta"):
            task.update(durum=state)
            self.assertIn(state, self.fails("surdur"))
            self.assertEqual(task.state()["durum"], state)

    def test_resume_with_a_new_weekly_cap(self):
        task = self.submit("haftalik-limit")
        self.assertIn("95", self.fails("surdur", "--tavan", "96"))
        self.assertEqual((task.state()["durum"], task.settings["haftalik-tavan"]), ("haftalik-limit", 80))
        task.update(haftalik_not=5.0)
        self.ok("surdur", "--tavan", "90")
        self.assertEqual((task.state()["durum"], task.settings["haftalik-tavan"]), ("kuyrukta", 90))
        self.assertIsNone(task.state()["haftalik_not"])  # the note belongs to the old cap

    def test_a_section_cannot_approve_its_own_question(self):
        task = self.with_question()
        with mock.patch.dict(os.environ, {"UZUN_GOREV": "1"}):
            for args in (("cevap", "4", "Evet"), ("surdur",), ("iptal",), ("duraklat",), ("mesaj", "x"),
                         ("baslat", task.folder), ("yurut",)):
                with self.subTest(args):
                    self.assertIn("bölüm", self.fails(*args))
            self.ok("durum")
        self.assertEqual(task.list_text(), QUESTION)


class WatchAndReportTest(CliCase):
    def test_watch_tail(self):
        task = self.submit()
        now = 1798221600.0  # 2026-12-25 21:00 TR
        self.write(task.path("olaylar.log"), "2026-12-25 20:29:59 eski\n2026-12-25 20:30:01 yeni\nsaatsiz\n")
        with mock.patch.object(cli.time, "time", return_value=now):
            self.assertEqual(self.ok("izle", "--son", "30dk"), "2026-12-25 20:30:01 yeni\nsaatsiz\n")
            self.assertEqual(self.ok("izle", "--son", "1sa").count("\n"), 3)

    def test_watch_follows_until_the_task_stops(self):
        task = self.submit("calisiyor")
        self.write(task.path("olaylar.log"), "2026-12-25 20:30:01 bir\n")
        steps = [lambda: task.log("iki"), lambda: task.update(durum="durdu"), lambda: self.fail("izle durmadı")]
        with mock.patch.object(cli.time, "sleep", side_effect=lambda _: steps.pop(0)()):
            out = self.ok("izle")
        self.assertRegex(out, r"^2026-12-25 20:30:01 bir\n\S+ \S+ iki\n")

    def test_watch_ends_with_ctrl_c(self):
        self.submit("calisiyor")
        with mock.patch.object(cli.time, "sleep", side_effect=KeyboardInterrupt):
            self.ok("izle")

    def test_report(self):
        task = self.submit("calisiyor")
        self.assertIn("3 işin 3'ü açık.", self.ok("rapor"))
        self.write(task.path("rapor.md"), "# Asıl rapor\n")
        self.assertEqual(self.ok("rapor"), "# Asıl rapor\n")
        self.assertNotIn("rapor_goruldu", task.state())

    def test_report_that_was_shown(self):
        task = self.submit("karar-bekliyor")
        self.assertTrue(self.ok("rapor", "--goruldu").endswith("\n[uzun-gorev] durum: karar-bekliyor, kapandı: hayır\n"))
        task.update(durum="bitti")
        self.assertTrue(self.ok("rapor", "--goruldu").endswith("\n[uzun-gorev] durum: bitti, kapandı: evet\n"))
        self.assertGreater(task.state()["rapor_goruldu"], 0)


class VersionTest(CliCase):
    def test_version_depends_on_the_files_and_not_on_the_tests(self):
        import shutil
        repo = os.path.dirname(os.path.dirname(HERE))
        copy = os.path.join(self.home, "kopya")
        shutil.copytree(os.path.dirname(HERE), os.path.join(copy, "uzun_gorev"),
                        ignore=shutil.ignore_patterns("tests", "__pycache__"))
        shutil.copy(os.path.join(repo, "hooks", "handoff-dump.py"), copy)  # the layout of an install

        def version():
            return subprocess.run([os.path.join(copy, "uzun_gorev", "uzun-gorev"), "surum"], check=True,
                                  stdout=subprocess.PIPE).stdout.decode()
        first = version()
        self.assertRegex(first, r"^[0-9a-f]{12}\n$")
        self.assertEqual(first, self.ok("surum"))
        self.write(os.path.join(copy, "handoff-dump.py"), "x")
        self.assertNotEqual(version(), first)


class EndToEndTest(CliCase):
    def result(self, **fields):
        return {"emit": dict({"type": "result", "subtype": "success", "is_error": False, "permission_denials": [],
                              "result": "tamam"}, **fields)}

    def context(self, tokens):
        return {"emit": {"type": "assistant", "parent_tool_use_id": None, "message": {
            "id": "m%d" % tokens, "model": "claude-opus-5-6", "content": [
                {"type": "tool_use", "id": "t", "name": "Bash", "input": {"description": "Dosyaları oku"}}],
            "usage": {"input_tokens": tokens}}}}

    def test_end_to_end_with_fake_claude(self):
        from uzun_gorev.tests.test_limits import USAGE
        task = submit(self.make_task())
        claude, script, usage = (os.path.join(self.home, name) for name in ("claude", "script.json", "usage.txt"))
        self.write(claude, "#!/bin/sh\nexec '%s' '%s' \"$@\"\n" % (sys.executable, os.path.join(HERE, "fake_claude.py")))
        os.chmod(claude, 0o700)
        self.write(usage, USAGE)
        rows = task.list_text()
        handoff, detail, _ = note_paths(task, 1)
        findings = [{"write": [task.path("bulgular", "0%d.md" % n), "bulgu"]} for n in (1, 2, 3)]
        self.write(script, json.dumps({
            "1": [findings[0], {"write": [task.path("liste.md"), rows.replace("[ ] 1.", "[x] 1.")]},
                  self.context(301000), {"wait": "dur"}, {"batch": True}, {"write": [handoff, "devir"]},
                  {"write": [detail, "\n".join(HEADINGS)]}, {"stop": True}, self.result()],
            "2": [self.context(451000), {"sleep": 30}],
            "3": findings[1:] + [{"write": [task.path("liste.md"), rows.replace("[ ]", "[x]")]}, {"stop": True},
                                 self.result()],
            "4": [{"sleep": 0.05}, {"write": [task.path("rapor.md"), "# Asıl rapor\n"]}, {"stop": True}, self.result()],
        }))
        log = os.path.join(self.home, "fake.log")
        env = dict(os.environ, UZUN_GOREV_CLAUDE=claude, FAKE_CLAUDE_SCRIPT=script, FAKE_CLAUDE_USAGE=usage,
                   FAKE_CLAUDE_LOG=log)
        service = subprocess.Popen([sys.executable, SCRIPT, "yurut"], env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            deadline = time.time() + 30
            while task.state()["durum"] in ("kuyrukta", "calisiyor") and time.time() < deadline:
                time.sleep(0.1)
        finally:
            service.send_signal(signal.SIGTERM)
            output = service.communicate(timeout=20)[0]
        state = task.state()
        self.assertEqual((state["durum"], service.returncode, output), ("bitti", 0, b""), self.read(task.path("olaylar.log")))
        self.assertEqual([(r["tur"], r["sebep"], r["kapanan"]) for r in state["bolumler"]],
                         [("is", "baglam", 1), ("is", "baglam-kesildi", 0), ("is", "kendi", 2), ("rapor", "kendi", 0)])
        self.assertEqual(self.ok("rapor"), "# Asıl rapor\n")
        calls = [json.loads(line) for line in self.read(log).splitlines()]
        self.assertEqual([call["answer"] for call in calls if call.get("hook") == "Stop"], [None, None, None])
        self.assertIn(handoff, [call for call in calls if "args" in call][1]["args"][1])
        self.assertNotIn("/usage okunamadı", self.read(task.path("olaylar.log")))


if __name__ == "__main__":
    unittest.main()
