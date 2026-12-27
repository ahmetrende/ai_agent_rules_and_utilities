import calendar
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sessions  # noqa: E402
import content_search  # noqa: E402

SCRIPT = os.path.join(HERE, "sessions.py")
# 2023-11-14 22:13:20 UTC is 2023-11-15 01:13 in Turkey.
OLD_EPOCH = 1700000000
# A window wide enough for the fixed record dates of the scan tests (2026-11-28). The window
# counts the last record, so a 3-day window drops those records a few days later.
FIXED_DATE_DAYS = 36500


def write(path, text, mtime=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    if mtime is not None:
        os.utime(path, (mtime, mtime))


def transcript(*records):
    return "\n".join(json.dumps(r) for r in records) + "\n"


def utf8_transcript(*records):
    return "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n"


def say(text, ts):
    return {"type": "user", "timestamp": ts, "message": {"role": "user", "content": text}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.realpath(self.tmp.name)
        self.cfg = os.path.join(self.root, "cfg")
        self.work = os.path.join(self.root, "work")
        os.makedirs(self.cfg)
        os.makedirs(self.work)
        patcher = mock.patch.dict(
            os.environ,
            {"CLAUDE_CONFIG_DIR": self.cfg, "AI_AGENT_RULES_DIR": os.path.join(self.root, "repo")},
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def session_file(self, sid, *records, mtime=None, project="-p"):
        path = os.path.join(self.cfg, "projects", project, sid + ".jsonl")
        write(path, transcript(*records), mtime)
        return path


class ScanTests(Base):
    def test_titles_cwd_and_branch_use_the_newest_value(self):
        self.session_file(
            "s1",
            {"type": "ai-title", "aiTitle": "Old ai title"},
            {"type": "user", "cwd": "/a/old", "gitBranch": "old"},
            {"type": "custom-title", "customTitle": "Mine \"quoted\""},
            {"type": "ai-title", "aiTitle": "New ai title"},
            {"type": "user", "cwd": "/a/new proj", "gitBranch": "main"},
        )
        data = sessions.collect_local(3)
        self.assertEqual(len(data["sessions"]), 1)
        item = data["sessions"][0]
        self.assertEqual(item["sessionId"], "s1")
        self.assertEqual(item["title"], 'Mine "quoted"')
        self.assertEqual(item["cwd"], "/a/new proj")
        self.assertEqual(item["project"], "new proj")
        self.assertEqual(item["gitBranch"], "main")
        self.assertGreater(item["sizeBytes"], 0)
        self.assertIsNone(item["handoff"])

    def test_ai_title_is_used_without_custom_title(self):
        self.session_file("s1", {"aiTitle": "First"}, {"aiTitle": "Second"}, {"cwd": "/x"})
        self.assertEqual(sessions.collect_local(3)["sessions"][0]["title"], "Second")

    def test_row_has_the_transcript_path(self):
        path = self.session_file("s1", {"cwd": "/x", "aiTitle": "T"})
        item = sessions.collect_local(3)["sessions"][0]
        self.assertEqual(item["transcript"], path)

    def test_subagent_files_old_files_and_bad_lines(self):
        self.session_file("top", {"cwd": "/x"})
        sub = os.path.join(self.cfg, "projects", "-p", "top", "subagents", "agent-1.jsonl")
        write(sub, transcript({"cwd": "/sub"}))
        self.session_file("old", {"cwd": "/x"}, mtime=time.time() - 10 * 86400)
        path = os.path.join(self.cfg, "projects", "-p", "bad.jsonl")
        write(path, 'not json "cwd":"/bad\n{"cwd":"/good","aiTitle":"T"}\n\x00\xff garbage\n')
        data = sessions.collect_local(3)
        ids = sorted(item["sessionId"] for item in data["sessions"])
        self.assertEqual(ids, ["bad", "top"])
        bad = [item for item in data["sessions"] if item["sessionId"] == "bad"][0]
        self.assertEqual(bad["cwd"], "/good")

    def test_first_activity_is_the_first_timestamp(self):
        self.session_file(
            "s1",
            {"type": "queue-operation", "timestamp": "2026-11-28T21:57:19.109Z"},
            {"type": "user", "cwd": "/x", "timestamp": "2026-11-28T22:00:00.000Z"},
        )
        self.session_file("s2", {"cwd": "/y"})
        self.session_file("s3", {"cwd": "/z", "timestamp": "not a time"})
        by_id = {s["sessionId"]: s for s in sessions.collect_local(FIXED_DATE_DAYS)["sessions"]}
        # 2026-11-28 21:57:19 UTC.
        self.assertEqual(by_id["s1"]["firstActivity"], 1795903039)
        self.assertIsNone(by_id["s2"]["firstActivity"])
        self.assertIsNone(by_id["s3"]["firstActivity"])

    def test_has_prompt_counts_only_real_user_prompts(self):
        self.session_file("typed", {"cwd": "/a"}, {"type": "user", "message": {"role": "user", "content": "merhaba"}})
        self.session_file(
            "commands",
            {"cwd": "/b"},
            {"type": "user", "message": {"content": "<local-command-caveat>Caveat</local-command-caveat>"}},
            {"type": "user", "message": {"content": "<command-name>/oturum</command-name>"}},
            {"type": "user", "isMeta": True, "message": {"content": "meta text"}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "content": "x"}]}},
        )
        self.session_file(
            "blocks", {"cwd": "/c"}, {"type": "user", "message": {"content": [{"type": "text", "text": "selam"}]}}
        )
        by_id = {s["sessionId"]: s for s in sessions.collect_local(3)["sessions"]}
        self.assertTrue(by_id["typed"]["hasPrompt"])
        self.assertFalse(by_id["commands"]["hasPrompt"])
        self.assertTrue(by_id["blocks"]["hasPrompt"])

    def test_last_prompts_are_the_last_three_typed_prompts_oldest_first(self):
        human = {"kind": "human"}
        self.session_file(
            "s1",
            {"cwd": "/a"},
            say("birinci", "2026-11-28T10:00:00.000Z"),
            say("ikinci", "2026-11-28T10:01:00.000Z"),
            {"type": "user", "origin": human, "message": {"content": [{"type": "text", "text": "üçüncü"}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "content": "x"}]}},
            {"type": "user", "origin": human, "message": {"content": "dördüncü"}},
            # Not typed by the user: a command, meta text, a task note, a subagent prompt, a summary.
            {"type": "user", "message": {"content": "<command-name>/oturum</command-name>"}},
            {"type": "user", "isMeta": True, "message": {"content": "meta text"}},
            {"type": "user", "origin": {"kind": "task-notification"}, "message": {"content": "task bitti"}},
            {"type": "user", "isSidechain": True, "message": {"content": "agent görevi"}},
            {"type": "user", "isCompactSummary": True, "message": {"content": "özet"}},
        )
        item = sessions.collect_local(FIXED_DATE_DAYS)["sessions"][0]
        self.assertEqual(item["lastPrompts"], ["ikinci", "üçüncü", "dördüncü"])
        self.assertTrue(item["hasPrompt"])

    def test_last_prompts_skip_reminders_and_tagged_text(self):
        reminder = "<system-reminder>\nhook notu\n</system-reminder>"
        self.session_file(
            "s1",
            {"cwd": "/a"},
            {"type": "user", "message": {"content": reminder + "\n\nasıl mesaj"}},
            {"type": "user", "message": {"content": [{"type": "text", "text": reminder}, {"type": "text", "text": "ikinci blok"}]}},
            # A reminder alone, a task note, pasted text and an interrupt mark are no prompt.
            {"type": "user", "message": {"content": reminder}},
            {"type": "user", "message": {"content": "<task-notification>bitti</task-notification>"}},
            {"type": "user", "message": {"content": '<pasted_content id="1">gizli olabilir</pasted_content>'}},
            {"type": "user", "message": {"content": reminder + "<task-notification>bitti</task-notification>"}},
            {"type": "user", "message": {"content": "[Request interrupted by user]"}},
        )
        item = sessions.collect_local(3)["sessions"][0]
        self.assertEqual(item["lastPrompts"], ["asıl mesaj", "ikinci blok"])

    def test_last_prompts_are_one_line_and_cut(self):
        long_text = "kart   akışı\n\tiçin " + "a" * 300
        self.session_file("s1", {"cwd": "/a"}, {"type": "user", "message": {"content": long_text}})
        prompt = sessions.collect_local(3)["sessions"][0]["lastPrompts"][0]
        self.assertEqual(len(prompt), sessions.PROMPT_CHARS)
        self.assertTrue(prompt.startswith("kart akışı için aaa"))
        self.assertTrue(prompt.endswith("a…"))

    def test_a_session_without_a_typed_prompt_has_no_last_prompts(self):
        self.session_file("s1", {"cwd": "/a"}, {"type": "user", "message": {"content": "<command-name>/oturum</command-name>"}})
        self.session_file("s2", {"cwd": "/b"})
        by_id = {s["sessionId"]: s for s in sessions.collect_local(3)["sessions"]}
        self.assertEqual(by_id["s1"]["lastPrompts"], [])
        self.assertEqual(by_id["s2"]["lastPrompts"], [])

    def test_start_cwd_is_the_first_cwd_and_sets_the_folder(self):
        self.session_file("s1", {"cwd": "/p/proj"}, {"cwd": "/p/proj/.claude"})
        item = sessions.collect_local(3)["sessions"][0]
        self.assertEqual(item["startCwd"], "/p/proj")
        self.assertEqual(item["cwd"], "/p/proj/.claude")
        self.assertEqual(item["folder"], "/p/proj")

    def test_last_record_is_the_last_timestamp_not_the_file_time(self):
        self.session_file(
            "s1",
            {"cwd": "/x", "timestamp": "2026-11-28T21:57:19.000Z"},
            {"type": "user", "timestamp": "2026-11-28T22:00:00.000Z"},
            {"type": "cost-state", "totalCostUSD": 1},
        )
        item = sessions.collect_local(FIXED_DATE_DAYS)["sessions"][0]
        # 2026-11-28 22:00:00 UTC; the file time is now.
        self.assertEqual(item["lastRecord"], 1795903200)
        self.assertGreater(item["lastActivity"], item["lastRecord"])

    def test_last_record_is_the_newest_time_when_the_last_line_holds_an_older_one(self):
        self.session_file(
            "s1",
            {"cwd": "/x", "timestamp": "2026-11-28T21:57:19.000Z"},
            {"type": "user", "timestamp": "2026-11-28T22:00:00.000Z"},
            {"type": "file-history-snapshot", "snapshot": {"timestamp": "2026-11-28T21:58:00.000Z"}},
        )
        item = sessions.collect_local(FIXED_DATE_DAYS)["sessions"][0]
        self.assertEqual(item["lastRecord"], 1795903200)

    def test_the_window_uses_the_last_record(self):
        old = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - 10 * 86400))
        self.session_file("stale", {"cwd": "/x", "timestamp": old + ".000Z"}, {"type": "cost-state"})
        self.session_file("fresh", {"cwd": "/y"})
        self.assertEqual([s["sessionId"] for s in sessions.collect_local(3)["sessions"]], ["fresh"])

    def test_days_widens_the_window_and_sorts_newest_first(self):
        self.session_file("older", {"cwd": "/x"}, mtime=time.time() - 5 * 86400)
        self.session_file("newer", {"cwd": "/x"})
        self.assertEqual([s["sessionId"] for s in sessions.collect_local(3)["sessions"]], ["newer"])
        self.assertEqual(
            [s["sessionId"] for s in sessions.collect_local(7)["sessions"]], ["newer", "older"]
        )


class CacheTests(Base):
    """The scan of an unchanged transcript comes from <config>/oturum-cache.json."""

    def setUp(self):
        super().setUp()
        self.path = os.path.join(self.cfg, "oturum-cache.json")

    def collect(self, days=3):
        """(the session rows, the number of transcripts that were read)."""
        with mock.patch.object(sessions, "scan_transcript", wraps=sessions.scan_transcript) as scan:
            rows = sessions.collect_local(days)["sessions"]
        return rows, scan.call_count

    def test_an_unchanged_transcript_is_read_once(self):
        self.session_file("s1", {"cwd": "/x", "aiTitle": "Bir"}, say("ilk mesaj", "2026-11-28T22:00:00Z"))
        first, reads = self.collect(FIXED_DATE_DAYS)
        self.assertEqual(reads, 1)
        again, reads = self.collect(FIXED_DATE_DAYS)
        self.assertEqual(reads, 0)
        self.assertEqual(again, first)
        self.assertEqual(again[0]["lastPrompts"], ["ilk mesaj"])

    def test_a_transcript_that_changed_is_read_again(self):
        path = self.session_file("s1", {"cwd": "/x", "aiTitle": "Bir"})
        self.collect()
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(transcript({"aiTitle": "İki"}))
        rows, reads = self.collect()
        self.assertEqual(reads, 1)
        self.assertEqual(rows[0]["title"], "İki")

    def test_the_same_size_with_a_new_time_is_read_again(self):
        path = self.session_file("s1", {"cwd": "/x", "aiTitle": "Bir"})
        self.collect()
        write(path, transcript({"cwd": "/x", "aiTitle": "Two"}), mtime=time.time() - 60)
        rows, reads = self.collect()
        self.assertEqual((reads, rows[0]["title"]), (1, "Two"))

    def test_the_handoff_is_looked_up_on_every_read(self):
        self.session_file("s1", {"cwd": self.work})
        # is_dir keeps its answers while the script runs, so the folder is there from the start.
        os.makedirs(os.path.join(self.work, ".claude"))
        self.assertIsNone(self.collect()[0][0]["handoff"])
        write(os.path.join(self.work, ".claude", "x-handoff-s1.md"), "# Not\n")
        rows, reads = self.collect()
        self.assertEqual(reads, 0)
        self.assertTrue(rows[0]["handoff"]["path"].endswith("x-handoff-s1.md"))

    def test_a_bot_is_counted_without_a_second_look_at_its_file(self):
        self.session_file("bot", {"cwd": "/b", "entrypoint": "sdk-py"})
        self.assertEqual(sessions.collect_local(3)["botsHidden"], 1)
        with mock.patch.object(sessions, "is_bot", side_effect=AssertionError("read again")):
            self.assertEqual(sessions.collect_local(3)["botsHidden"], 1)

    def test_only_the_user_can_read_the_file(self):
        self.session_file("s1", {"cwd": "/x"})
        self.collect()
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        self.assertEqual([n for n in os.listdir(self.cfg) if n.startswith("oturum-cache")], ["oturum-cache.json"])

    def test_a_deleted_or_old_transcript_leaves_the_file(self):
        gone = self.session_file("gone", {"cwd": "/x"})
        old = self.session_file("old", {"cwd": "/x"}, mtime=time.time() - 40 * 86400)
        kept = self.session_file("kept", {"cwd": "/x"}, mtime=time.time() - 20 * 86400)
        self.collect(60)
        os.remove(gone)
        self.session_file("new", {"cwd": "/x"})
        self.collect(3)
        with open(self.path, encoding="utf-8") as handle:
            names = {os.path.basename(path) for path in json.load(handle)["files"]}
        self.assertNotIn(os.path.basename(old), names)
        self.assertEqual(names, {os.path.basename(kept), "new.jsonl"})

    def test_a_cache_of_another_script_version_or_a_broken_one_is_not_used(self):
        self.session_file("s1", {"cwd": "/x", "aiTitle": "Bir"})
        self.collect()
        with open(self.path, encoding="utf-8") as handle:
            good = json.load(handle)
        entry = next(iter(good["files"]))
        for bad in (
            json.dumps(dict(good, script="another")),
            "not json",
            "[]",
            json.dumps(dict(good, files=[])),
            json.dumps(dict(good, files={entry: "x"})),
            json.dumps(dict(good, files={entry: good["files"][entry][:2] + [["short"]]})),
        ):
            write(self.path, bad)
            rows, reads = self.collect()
            self.assertEqual((reads, rows[0]["title"]), (1, "Bir"), bad[:60])

    def test_a_folder_that_cannot_be_written_does_not_stop_the_list(self):
        self.session_file("s1", {"cwd": "/x"})
        with mock.patch.object(sessions.os, "replace", side_effect=OSError("read-only")):
            rows, _ = self.collect()
        self.assertEqual(len(rows), 1)
        self.assertEqual([n for n in os.listdir(self.cfg) if n.startswith("oturum-cache")], [])

    def test_nothing_is_written_when_nothing_changed(self):
        self.session_file("s1", {"cwd": "/x"})
        self.collect()
        before = os.stat(self.path).st_mtime_ns
        with mock.patch.object(sessions.os, "replace", side_effect=AssertionError("written")):
            self.collect()
        self.assertEqual(os.stat(self.path).st_mtime_ns, before)


class BotTests(Base):
    def test_sdk_sessions_are_skipped_and_counted(self):
        self.session_file("py", {"type": "queue-operation"}, {"type": "user", "cwd": "/b", "entrypoint": "sdk-py"})
        self.session_file("print", {"type": "user", "cwd": "/b", "entrypoint": "sdk-cli"})
        self.session_file("desk", {"type": "user", "cwd": "/d", "entrypoint": "claude-desktop"})
        self.session_file("term", {"type": "user", "cwd": "/t", "entrypoint": "cli"})
        self.session_file("none", {"type": "user", "cwd": "/n"})
        self.session_file("oldbot", {"cwd": "/b", "entrypoint": "sdk-py"}, mtime=time.time() - 10 * 86400)
        data = sessions.collect_local(3)
        self.assertEqual(sorted(s["sessionId"] for s in data["sessions"]), ["desk", "none", "term"])
        self.assertEqual(data["botsHidden"], 2)

    def test_an_entrypoint_after_the_head_does_not_count(self):
        records = [{"type": "progress"}] * sessions.BOT_HEAD_LINES + [{"cwd": "/b", "entrypoint": "sdk-py"}]
        self.session_file("late", *records)
        data = sessions.collect_local(3)
        self.assertEqual([s["sessionId"] for s in data["sessions"]], ["late"])
        self.assertEqual(data["botsHidden"], 0)

    def test_is_bot_on_a_missing_file_is_false(self):
        self.assertFalse(sessions.is_bot(os.path.join(self.root, "missing.jsonl")))


class HandoffTests(Base):
    def handoff_text(self):
        return "# Devir: kart akışı\n\nYazıldı.\n\n## READ FIRST\n\n\nİlk okunacak satır.\nİkinci satır.\n"

    def test_handoff_in_cwd_with_detail_and_dump(self):
        cwd = os.path.join(self.work, "proj")
        path = os.path.join(cwd, ".claude", "2026-11-23-handoff-s1.md")
        write(path, self.handoff_text(), OLD_EPOCH)
        write(path[:-3] + ".detay.md", "detay")
        write(os.path.join(self.cfg, "handoff-dumps", "2026-11-23-handoff-s1.transcript.md"), "x")
        self.session_file("s1", {"cwd": cwd})
        handoff = sessions.collect_local(3)["sessions"][0]["handoff"]
        self.assertEqual(handoff["path"], path)
        self.assertEqual(handoff["writtenAt"], OLD_EPOCH)
        self.assertEqual(handoff["title"], "Devir: kart akışı")
        self.assertEqual(handoff["readFirst"], "İlk okunacak satır.")
        self.assertTrue(handoff["detail"]["exists"])
        self.assertTrue(handoff["detail"]["path"].endswith("-handoff-s1.detay.md"))
        self.assertTrue(handoff["dump"]["exists"])

    def test_missing_detail_and_dump_and_plain_name(self):
        cwd = os.path.join(self.work, "proj")
        write(os.path.join(cwd, ".claude", "handoff-s2.md"), "# T\n\n## READ FIRST\nOnly line\n")
        self.session_file("s2", {"cwd": cwd})
        handoff = sessions.collect_local(3)["sessions"][0]["handoff"]
        self.assertFalse(handoff["detail"]["exists"])
        self.assertFalse(handoff["dump"]["exists"])
        self.assertEqual(handoff["readFirst"], "Only line")

    def test_read_first_is_cut_at_200(self):
        cwd = os.path.join(self.work, "proj")
        write(os.path.join(cwd, ".claude", "a-handoff-s3.md"), "# T\n## READ FIRST\n" + "x" * 500 + "\n")
        self.session_file("s3", {"cwd": cwd})
        handoff = sessions.collect_local(3)["sessions"][0]["handoff"]
        self.assertEqual(len(handoff["readFirst"]), 200)

    def test_newest_handoff_wins(self):
        cwd = os.path.join(self.work, "proj")
        write(os.path.join(cwd, ".claude", "a-handoff-s4.md"), "# Old\n", OLD_EPOCH)
        write(os.path.join(cwd, ".claude", "b-handoff-s4.md"), "# New\n", OLD_EPOCH + 100)
        self.session_file("s4", {"cwd": cwd})
        handoff = sessions.collect_local(3)["sessions"][0]["handoff"]
        self.assertEqual(handoff["title"], "New")

    def test_worktree_cwd_also_looks_in_the_base_repo(self):
        base = os.path.join(self.work, "repo")
        cwd = os.path.join(base, ".claude", "worktrees", "feature-x")
        os.makedirs(cwd)
        write(os.path.join(base, ".claude", "z-handoff-s5.md"), "# Base\n## READ FIRST\nfrom base\n")
        self.session_file("s5", {"cwd": cwd})
        handoff = sessions.collect_local(3)["sessions"][0]["handoff"]
        self.assertEqual(handoff["readFirst"], "from base")
        self.assertEqual(sessions.handoff_dirs(cwd)[1], os.path.join(base, ".claude"))

    def test_handoff_in_the_start_folder_when_the_session_moved_to_a_subfolder(self):
        proj = os.path.join(self.work, "proj")
        write(os.path.join(proj, ".claude", "x-handoff-s1.md"), "# T\n")
        self.session_file("s1", {"cwd": proj}, {"cwd": os.path.join(proj, ".claude")})
        item = sessions.collect_local(3)["sessions"][0]
        self.assertIsNotNone(item["handoff"])
        self.assertEqual(item["handoff"]["path"], os.path.join(proj, ".claude", "x-handoff-s1.md"))

    def test_other_session_handoff_is_not_matched(self):
        cwd = os.path.join(self.work, "proj")
        write(os.path.join(cwd, ".claude", "a-handoff-other.md"), "# Other\n")
        write(os.path.join(cwd, ".claude", "a-handoff-s6.detay.md"), "# Detail only\n")
        self.session_file("s6", {"cwd": cwd})
        self.assertIsNone(sessions.collect_local(3)["sessions"][0]["handoff"])


class MachinesTests(Base):
    def test_parse_machines(self):
        text = (
            "Intro line.\n\n"
            "- ubuntu: `ssh user@10.0.0.1`, repo yolu `~/Developer/ai_agent_rules`\n"
            "- Mac Mini: `ssh -p 2222 user@host`, repo yolu `/srv/my repo`\n"
            "- broken line without the format\n"
        )
        machines, notes = sessions.parse_machines(text)
        self.assertEqual(
            machines,
            [
                ("ubuntu", "user@10.0.0.1", "~/Developer/ai_agent_rules"),
                ("Mac Mini", "-p 2222 user@host", "/srv/my repo"),
            ],
        )
        self.assertEqual(len(notes), 1)
        self.assertIn("broken line", notes[0])

    def test_remote_cd_path(self):
        self.assertEqual(sessions.remote_cd_path("~/x y"), "\"$HOME\"/'x y'")
        self.assertEqual(sessions.remote_cd_path("~"), '"$HOME"')
        self.assertEqual(sessions.remote_cd_path("/srv/my repo"), "'/srv/my repo'")

    def test_fetch_remote_builds_the_ssh_command(self):
        payload = json.dumps({"host": "box", "generated": 1, "sessions": [{"sessionId": "a"}]})
        done = subprocess.CompletedProcess([], 0, stdout="banner\n" + payload + "\n", stderr="")
        with mock.patch.object(sessions.subprocess, "run", return_value=done) as run:
            result = sessions.fetch_remote(("box", "-p 22 u@h", "~/repo"), 5)
        argv = run.call_args[0][0]
        self.assertEqual(argv[:6], ["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"])
        self.assertEqual(argv[6:9], ["-p", "22", "u@h"])
        self.assertIn('cd "$HOME"/repo && python3 local-mods/oturum/bin/sessions.py --json --days 5', argv[-1])
        self.assertTrue(result["ok"])
        self.assertEqual(result["sessions"], [{"sessionId": "a"}])
        # An older script on the other machine sends no count.
        self.assertEqual(result["botsHidden"], 0)

    def test_a_slow_machine_ends_before_the_pane_stops_the_script(self):
        # register.tsx stops the list after TIMEOUT_MS: a slow machine must be an error row by then.
        with open(os.path.join(HERE, "..", "hooks", "register.tsx"), encoding="utf-8") as handle:
            pane = int(re.search(r"^const TIMEOUT_MS = ([\d_]+)$", handle.read(), re.M).group(1)) / 1000
        slow = subprocess.TimeoutExpired("ssh", 1)
        with mock.patch.object(sessions.subprocess, "run", side_effect=slow) as run:
            result = sessions.fetch_remote(("box", "u@h", "~/repo"), 3)
        limit = run.call_args[1]["timeout"]
        self.assertLessEqual(limit, pane - 10)
        self.assertEqual(result["error"], "ssh timeout (%d s)" % limit)
        with mock.patch.object(sessions.subprocess, "run", side_effect=slow) as run:
            sessions.fetch_remote_search(("box", "u@h", "~/repo"), "kart")
        self.assertEqual(run.call_args[1]["timeout"], 120)

    def test_the_other_machines_are_read_while_this_one_is_scanned(self):
        write(
            os.path.join(self.root, "repo", "local", "machines.md"), "- one: `ssh a@b`, repo yolu `~/r`\n",
        )
        asked = threading.Event()

        def fake_fetch(machine, days):
            asked.set()
            return {"name": machine[0], "host": None, "ok": True, "error": None, "sessions": [], "botsHidden": 0}

        def slow_scan(days):
            self.assertTrue(asked.wait(5), "the SSH read waited for the local scan")
            return {"host": "me", "generated": 1, "sessions": [], "botsHidden": 0}

        with mock.patch.object(sessions, "fetch_remote", side_effect=fake_fetch), \
                mock.patch.object(sessions, "collect_local", side_effect=slow_scan):
            data = sessions.collect_all(3)
        self.assertEqual([m["ok"] for m in data["machines"]], [True, True])

    def test_fetch_remote_keeps_the_bot_count(self):
        payload = json.dumps({"host": "box", "generated": 1, "sessions": [], "botsHidden": 4})
        done = subprocess.CompletedProcess([], 0, stdout=payload + "\n", stderr="")
        with mock.patch.object(sessions.subprocess, "run", return_value=done):
            self.assertEqual(sessions.fetch_remote(("box", "u@h", "~/repo"), 3)["botsHidden"], 4)

    def test_fetch_remote_failure_keeps_first_stderr_line(self):
        done = subprocess.CompletedProcess([], 255, stdout="", stderr="\nPermission denied (publickey).\nmore\n")
        with mock.patch.object(sessions.subprocess, "run", return_value=done):
            result = sessions.fetch_remote(("box", "u@h", "~/repo"), 3)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "Permission denied (publickey).")
        self.assertEqual(result["sessions"], [])

    def test_fetch_remote_bad_output(self):
        done = subprocess.CompletedProcess([], 0, stdout="hello\n", stderr="")
        with mock.patch.object(sessions.subprocess, "run", return_value=done):
            result = sessions.fetch_remote(("box", "u@h", "~/repo"), 3)
        self.assertFalse(result["ok"])
        self.assertTrue(result["error"])

    def test_collect_all_without_machines_file_is_a_note(self):
        os.makedirs(os.path.join(self.root, "repo"))
        self.session_file("bot", {"cwd": "/b", "entrypoint": "sdk-py"})
        data = sessions.collect_all(3)
        self.assertEqual(len(data["machines"]), 1)
        self.assertTrue(data["machines"][0]["ok"])
        self.assertEqual(data["machines"][0]["botsHidden"], 1)
        self.assertEqual(len(data["notes"]), 1)

    def test_collect_all_reads_machines_file_and_survives_a_failure(self):
        write(
            os.path.join(self.root, "repo", "local", "machines.md"),
            "- one: `ssh a@b`, repo yolu `~/r`\n- two: `ssh c@d`, repo yolu `~/r`\n",
        )
        good = json.dumps({"host": "two", "generated": 1, "sessions": []})

        def fake_run(argv, **kwargs):
            if "a@b" in argv:
                return subprocess.CompletedProcess(argv, 255, stdout="", stderr="no route\n")
            return subprocess.CompletedProcess(argv, 0, stdout=good + "\n", stderr="")

        with mock.patch.object(sessions.subprocess, "run", side_effect=fake_run):
            data = sessions.collect_all(3)
        names = [m["name"] for m in data["machines"]]
        self.assertEqual(names[1:], ["one", "two"])
        self.assertFalse(data["machines"][1]["ok"])
        self.assertEqual(data["machines"][1]["error"], "no route")
        self.assertTrue(data["machines"][2]["ok"])
        self.assertEqual(data["notes"], [])


class RepoDirTests(Base):
    def test_env_wins(self):
        self.assertEqual(sessions.repo_dir(self.cfg), os.path.join(self.root, "repo"))

    def test_claude_md_import_line(self):
        del os.environ["AI_AGENT_RULES_DIR"]
        write(
            os.path.join(self.cfg, "CLAUDE.md"),
            "@~/Developer/ai_agent_rules/skills/x/SKILL.md\n@~/Developer/ai_agent_rules/AGENTS.md\n",
        )
        self.assertEqual(
            sessions.repo_dir(self.cfg), os.path.expanduser("~/Developer/ai_agent_rules")
        )

    def test_none_when_nothing_matches_and_script_is_elsewhere(self):
        del os.environ["AI_AGENT_RULES_DIR"]
        with mock.patch.object(sessions, "SCRIPT", os.path.join(self.root, "a", "b", "c", "d.py")):
            self.assertIsNone(sessions.repo_dir(self.cfg))

    def test_script_place_fallback(self):
        del os.environ["AI_AGENT_RULES_DIR"]
        repo = os.path.join(self.root, "r")
        write(os.path.join(repo, "AGENTS.md"), "x")
        script = os.path.join(repo, "local-mods", "oturum", "bin", "sessions.py")
        with mock.patch.object(sessions, "SCRIPT", script):
            self.assertEqual(sessions.repo_dir(self.cfg), repo)


class TextTests(Base):
    def session(self, sid="abcdef123456", title="Kart akışı", written=OLD_EPOCH + 60, last=OLD_EPOCH + 60,
                detail=True, account="Acme2", path="/w/proj/.claude/Kart-handoff-abcdef123456.md"):
        item = {
            "sessionId": sid,
            "title": title,
            "cwd": "/w/proj",
            "folder": "/w/proj",
            "project": "proj",
            "lastActivity": last,
            "account": account,
            "handoff": None if path is None else {
                "path": path,
                "prompt": sessions.handoff_prompt(path),
                "writtenAt": written,
                "detail": {"exists": detail},
                "dump": {"exists": False},
            },
        }
        return item

    def machine(self, *items, name="Mac (bu makine)"):
        return {"name": name, "ok": True, "error": None, "sessions": list(items)}

    def test_tr_time(self):
        self.assertEqual(sessions.tr_time(OLD_EPOCH), "11-15 01:13")

    def test_summary_without_blocks_leaves_the_sessions_to_the_pane(self):
        text = sessions.render_text([self.machine(self.session())], [], 3, OLD_EPOCH, blocks=False)
        self.assertTrue(text.startswith("Oturumlar · 2023-11-15 01:13 TR · son 3 gün · devir notu olan 1 oturum · saatler TR"))
        self.assertNotIn("Kart akışı", text)
        self.assertNotIn("```", text)
        self.assertIn("Oturumların listesi yan panelde.", text)

    def test_block_has_name_machine_account_time_path_and_prompt(self):
        text = sessions.render_text([self.machine(self.session())], [], 3, OLD_EPOCH)
        self.assertTrue(text.startswith("Oturumlar · 2023-11-15 01:13 TR · son 3 gün · devir notu olan 1 oturum · saatler TR"))
        self.assertNotIn("###", text)
        self.assertIn("**1. Kart akışı** · Mac (bu makine) · Acme2 · 2023-11-15 01:14", text)
        self.assertNotIn("devir notu 2023", text)
        self.assertNotIn("```text\n/w/proj/.claude/Kart-handoff-abcdef123456.md\n```", text)
        self.assertIn("Önceki oturumun işine devam ediyorum. /w/proj/.claude/Kart-handoff-abcdef123456.md devir notunu ve bağlı detay notunu tamamen oku. Açık görünen her işin bitmediğini git log ve dosyalarla doğrula. READ FIRST bölümünü özetle ve onayımı bekle.", text)
        self.assertIn("Klasör: `/w/proj`", text)
        self.assertNotIn("━", text)
        self.assertNotIn("⚠", text)

    def test_warnings(self):
        item = self.session(last=OLD_EPOCH + 60 + 2 * 3600 + 600, detail=False, account=None)
        text = sessions.render_text([self.machine(item)], [], 3, OLD_EPOCH)
        self.assertIn("⚠ nottan sonra 2 sa 10 dk daha çalıştı", text)
        self.assertIn("⚠ detay notu yok", text)
        self.assertIn("· hesap bilinmiyor ·", text)

    def test_duration(self):
        self.assertEqual(sessions.duration(40 * 60), "40 dk")
        self.assertEqual(sessions.duration(2 * 3600), "2 sa")
        self.assertEqual(sessions.duration(26 * 3600), "1 gün 2 sa")

    def test_fence_is_longer_than_backticks_inside(self):
        self.assertTrue(sessions.fence("a ```b``` c").startswith("````text"))

    def test_sessions_without_handoff_are_counted_not_shown(self):
        machines = [self.machine(self.session(), self.session(sid="x1", title="Bos", path=None))]
        text = sessions.render_text(machines, [], 3, OLD_EPOCH)
        self.assertNotIn("Bos", text)
        self.assertIn("Devir notu olmayan 1 oturum gösterilmedi.", text)

    def test_hidden_bots_are_counted_across_machines(self):
        mac = dict(self.machine(self.session()), botsHidden=3)
        box = {"name": "box", "ok": True, "error": None, "sessions": [], "botsHidden": 2}
        text = sessions.render_text([mac, box], [], 3, OLD_EPOCH)
        self.assertIn("SDK ile açılan 5 bot oturumu gösterilmedi.", text)
        self.assertNotIn("bot oturumu", sessions.render_text([self.machine(self.session())], [], 3, OLD_EPOCH))

    def test_newest_handoff_first_across_machines_and_at_most_15(self):
        mac = self.machine(*[self.session(sid="m%02d" % i, title="M%02d" % i, written=OLD_EPOCH + i,
                                          path="/m/.claude/M-handoff-m%02d.md" % i) for i in range(10)])
        box = self.machine(*[self.session(sid="b%02d" % i, title="B%02d" % i, written=OLD_EPOCH + 100 + i,
                                          path="/b/.claude/B-handoff-b%02d.md" % i) for i in range(10)], name="box2")
        text = sessions.render_text([mac, box], [], 3, OLD_EPOCH)
        titles = [line.split("**")[1].split(". ", 1)[1] for line in text.splitlines() if line.startswith("**")]
        numbers = [line.split("**")[1].split(". ", 1)[0] for line in text.splitlines() if line.startswith("**")]
        self.assertEqual(numbers[:3], ["1", "2", "3"])
        self.assertEqual(len(titles), 15)
        self.assertEqual(titles[0], "B09")
        self.assertIn("5 oturum daha var. Tamamı yan panelde.", text)

    def test_error_machine_empty_list_and_notes(self):
        machines = [{"name": "bad", "ok": False, "error": "no route", "sessions": []}]
        text = sessions.render_text(machines, ["bir not"], 3, OLD_EPOCH)
        self.assertIn("Hata: bad: no route", text)
        self.assertIn("Son 3 günde devir notu olan oturum yok.", text)
        self.assertIn("Not: bir not", text)


def dead_pid():
    """The pid of a process that has ended."""
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    return child.pid


class LiveTests(Base):
    def registry(self, name, data):
        path = os.path.join(self.cfg, "sessions", name)
        write(path, data if isinstance(data, str) else json.dumps(data))
        return path

    def entry(self, sid, pid, **extra):
        # The start mark of this test process, as the registry writes it for a running session.
        mark = sessions.process_starts([os.getpid()]).get(os.getpid()) if pid == os.getpid() else None
        data = {"sessionId": sid, "pid": pid, "name": "Kurallar", "hostSessionId": "local_a",
                "updatedAt": 1700000000000, "procStart": mark}
        data.update(extra)
        return data

    def test_process_starts_knows_this_process_and_not_an_ended_one(self):
        dead = dead_pid()
        starts = sessions.process_starts([os.getpid(), dead])
        self.assertIsInstance(starts, dict)
        self.assertIsInstance(starts.get(os.getpid()), str)
        self.assertTrue(starts[os.getpid()])
        self.assertNotIn(dead, starts)

    def test_live_sessions_keeps_running_processes_with_their_name_and_desktop_session(self):
        mark = sessions.process_starts([os.getpid()])[os.getpid()]
        self.registry("1.json", self.entry("s-live", os.getpid(), procStart=mark))
        self.registry("2.json", self.entry("s-dead", dead_pid()))
        self.assertEqual(
            sessions.live_sessions(self.cfg),
            {"s-live": {"name": "Kurallar", "host": "local_a", "updatedAt": 1700000000}},
        )

    def test_a_pid_with_another_start_mark_is_a_new_process(self):
        # The pid of an ended session can come back for another program.
        self.registry("1.json", self.entry("s-old", os.getpid(), procStart="Mon Jan  1 00:00:00 2001"))
        self.assertEqual(sessions.live_sessions(self.cfg), {})

    def test_an_entry_without_a_start_mark_or_with_an_unknown_one_does_not_count(self):
        # Without a mark that can be compared, the pid may belong to another program now.
        self.registry("1.json", self.entry("s-none", os.getpid(), procStart=None))
        self.registry("2.json", self.entry("s-tr", os.getpid(), procStart="Pzt Ara 14 14:59:19 2026"))
        self.assertEqual(sessions.live_sessions(self.cfg), {})

    def test_the_start_mark_forms_of_linux_and_macos(self):
        # Field 22 counts after the last ")": the command name can hold spaces and ")".
        stat = "4242 (claude (x) y) S 1 4242 4242 0 -1 4194560 10 0 0 0 5 6 0 0 20 0 9 0 987654 1 2"
        self.assertEqual(sessions.stat_start(stat), "987654")
        self.assertIsNone(sessions.stat_start("4242 (short) S 1 2"))
        self.assertEqual(
            sessions.ps_starts("  501 Mon Dec  7 08:00:00 2026\n 4242 Mon Dec 14 14:59:19 2026\nbad\n"),
            {501: "Mon Dec 7 08:00:00 2026", 4242: "Mon Dec 14 14:59:19 2026"},
        )
        for mark in ("987654", "Mon Dec 7 08:00:00 2026", "Mon Dec 14 14:59:19 2026"):
            self.assertTrue(sessions.KNOWN_MARK.match(mark), mark)
        for mark in ("", "Pzt Ara 14 14:59:19 2026", "2026-12-14T14:59:19Z", "12.5"):
            self.assertFalse(sessions.KNOWN_MARK.match(mark), mark)

    def test_ps_that_prints_nothing_and_fails_cannot_say(self):
        done = subprocess.CompletedProcess([], 1, stdout="", stderr="ps: bad pid")
        with mock.patch.object(sessions.os.path, "isfile", return_value=False), \
                mock.patch.object(sessions.subprocess, "run", return_value=done):
            self.assertIsNone(sessions.process_starts([4242]))
        done = subprocess.CompletedProcess([], 1, stdout=" 4242 Mon Dec 14 14:59:19 2026\n", stderr="")
        with mock.patch.object(sessions.os.path, "isfile", return_value=False), \
                mock.patch.object(sessions.subprocess, "run", return_value=done):
            self.assertEqual(sessions.process_starts([4242, 4243]), {4242: "Mon Dec 14 14:59:19 2026"})

    def test_a_registry_write_long_after_the_transcript_is_not_trusted(self):
        item = {"name": "Kurallar", "host": "local_a", "updatedAt": 10000}
        self.assertEqual(sessions.trusted_live(item, 10000 - sessions.LIVE_TRUST_S), item)
        self.assertIsNone(sessions.trusted_live(item, 10000 - sessions.LIVE_TRUST_S - 1))
        self.assertEqual(sessions.trusted_live(item, 20000), item)
        self.assertIsNone(sessions.trusted_live(None, 10000))
        no_time = {"name": "Kurallar", "host": None, "updatedAt": None}
        self.assertEqual(sessions.trusted_live(no_time, 1), no_time)

    def test_bad_files_are_skipped_and_the_newest_entry_of_a_session_wins(self):
        self.registry("bad.json", "not json")
        self.registry("list.json", [1, 2])
        self.registry("nopid.json", {"sessionId": "s-x"})
        self.registry("noid.json", {"pid": os.getpid()})
        self.registry("a.json", self.entry("s-live", os.getpid(), name="Eski ad", updatedAt=1000))
        self.registry("b.json", self.entry("s-live", os.getpid(), hostSessionId=None, updatedAt=5000))
        self.assertEqual(
            sessions.live_sessions(self.cfg),
            {"s-live": {"name": "Kurallar", "host": None, "updatedAt": 5}},
        )

    def test_no_registry_folder_is_no_live_session(self):
        self.assertEqual(sessions.live_sessions(self.cfg), {})

    def test_collect_local_marks_the_transcript_of_a_running_process(self):
        self.session_file("s-live", {"cwd": "/x", "aiTitle": "Kurallar"})
        self.session_file("s-closed", {"cwd": "/x", "aiTitle": "Kurallar"})
        self.registry("1.json", self.entry("s-live", os.getpid()))
        by_id = {s["sessionId"]: s for s in sessions.collect_local(3)["sessions"]}
        self.assertEqual(by_id["s-live"]["live"], {"name": "Kurallar", "host": "local_a", "updatedAt": 1700000000})
        self.assertIsNone(by_id["s-closed"]["live"])


class AccountTests(Base):
    def test_org_id_is_read_and_agent_sessions_are_hidden(self):
        self.session_file("s1", {"cwd": "/w/p", "aiTitle": "Gerçek"},
                          {"type": "attachment", "attachment": {"type": "credential_org", "organizationUuid": "aaaaaaaa-1111"}},
                          {"type": "attachment", "attachment": {"type": "credential_org", "organizationUuid": "bbbbbbbb-2222"}})
        self.session_file("s2", {"cwd": "/w/p", "customTitle": "agent-a9"})
        data = sessions.collect_local(3)
        self.assertEqual([x["sessionId"] for x in data["sessions"]], ["s1"])
        self.assertEqual(data["sessions"][0]["orgId"], "bbbbbbbb-2222")

    def test_accounts_file(self):
        repo = os.path.join(self.root, "repo")
        write(os.path.join(repo, "local", "accounts.md"),
              "Başlık\n\n- aaaaaaaa-1111: Acme2\n- bozuk satır\n- bbbbbbbb-2222:  acme \n")
        names = sessions.load_accounts(repo)
        self.assertEqual(names, {"aaaaaaaa-1111": "Acme2", "bbbbbbbb-2222": "acme"})
        machines = [{"sessions": [{"orgId": "aaaaaaaa-1111"}, {"orgId": None}]}]
        sessions.add_accounts(machines, names)
        self.assertEqual([x["account"] for x in machines[0]["sessions"]], ["Acme2", None])
        self.assertEqual(sessions.load_accounts(os.path.join(self.root, "none")), {})

    def test_session_folder(self):
        self.assertEqual(sessions.session_folder("/r/x/.claude/worktrees/wt-1"), "/r/x")
        self.assertEqual(sessions.session_folder("/r/x"), "/r/x")
        self.assertIsNone(sessions.session_folder(None))

    def test_local_name(self):
        self.assertTrue(sessions.local_name("host").endswith("(bu makine)"))


class UsageTests(Base):
    def test_usage_summary_reads_each_account_newest_first(self):
        feed = os.path.join(self.cfg, "usage-feed")
        write(os.path.join(feed, "feed-aaaaaaaa-1111_u1.json"),
              json.dumps({"ts": 100, "five": {"pct": 15, "reset": 5000}, "week": {"pct": 90, "reset": 9000}}))
        write(os.path.join(feed, "feed-bbbbbbbb-2222_u2.json"),
              json.dumps({"ts": 150, "mts": 200, "five": {"pct": 29}, "week": "bad"}))
        write(os.path.join(feed, "feed-cccccccc-3333_u3.json"), "{not json")
        usage = sessions.usage_summary(self.cfg, {"aaaaaaaa-1111": "Acme2"})
        self.assertEqual([u["orgId"] for u in usage], ["bbbbbbbb-2222", "aaaaaaaa-1111"])
        self.assertEqual(usage[0], {"orgId": "bbbbbbbb-2222", "account": None, "fivePct": 29, "fiveReset": None,
                                    "weekPct": None, "weekReset": None, "measuredAt": 200})
        self.assertEqual(usage[1]["account"], "Acme2")
        self.assertEqual(sessions.usage_summary(os.path.join(self.root, "none"), {}), [])

    def test_usage_line_and_text(self):
        item = {"account": "Acme2", "fivePct": 15, "fiveReset": 1795446000, "weekPct": 90,
                "weekReset": 1795525200, "measuredAt": 1795436480}
        line = sessions.usage_line(item, now=1795440000)
        self.assertEqual(line, "Acme2 · 5-hour limit 15% (18:00) · Weekly 90% (2026-11-24 16:00)"
                               " · ölçüm 2026-11-23 15:21")
        self.assertIn("5-hour limit sıfırlandı", sessions.usage_line(item, now=1795450000))
        self.assertIn("hesap bilinmiyor · 5-hour limit - · Weekly -",
                      sessions.usage_line({"fivePct": None, "weekPct": None}, now=0))
        text = sessions.render_text([], [], 3, generated=1795440000, usage=[item])
        self.assertIn("Kullanım (son ölçüm, hesap başına):\n- Acme2 · 5-hour limit", text)
        self.assertNotIn("Kullanım", sessions.render_text([], [], 3, generated=1795440000))


class CliTests(Base):
    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, SCRIPT, *args], capture_output=True, text=True, env=os.environ.copy()
        )

    def test_json_mode(self):
        self.session_file("s1", {"cwd": "/w/p", "aiTitle": "Hello"})
        done = self.run_cli("--json")
        self.assertEqual(done.returncode, 0)
        data = json.loads(done.stdout)
        self.assertEqual(set(data), {"host", "generated", "sessions", "botsHidden"})
        self.assertEqual(data["sessions"][0]["title"], "Hello")

    def test_text_mode(self):
        self.session_file("s1", {"cwd": "/w/p", "aiTitle": "Hello"})
        done = self.run_cli("--text")
        self.assertEqual(done.returncode, 0)
        self.assertTrue(done.stdout.startswith("Oturumlar · "))
        self.assertIn("Devir notu olmayan 1 oturum gösterilmedi.", done.stdout)

    def test_all_json_with_missing_machines_file(self):
        os.makedirs(os.path.join(self.root, "repo"))
        done = self.run_cli("--all", "--json", "--days", "1")
        self.assertEqual(done.returncode, 0)
        data = json.loads(done.stdout)
        self.assertEqual(len(data["machines"]), 1)
        self.assertEqual(len(data["notes"]), 1)
        self.assertTrue(data["machines"][0]["name"].endswith("(bu makine)"))
        self.assertTrue(data["text"].startswith("Oturumlar · "))

    def test_empty_config_dir_still_prints_json(self):
        done = self.run_cli("--json")
        self.assertEqual(done.returncode, 0)
        self.assertEqual(json.loads(done.stdout)["sessions"], [])


    def test_search_json_shape_and_account_names(self):
        with mock.patch.dict(os.environ, {"HOME": self.work}):
            write(os.path.join(self.cfg, "projects", "-p", "s1.jsonl"), utf8_transcript(
                {"type": "attachment", "attachment": {"type": "credential_org", "organizationUuid": "aaaaaaaa-1111"}},
                {"cwd": self.work, "type": "user", "timestamp": "2026-12-01T10:00:00Z",
                 "message": {"role": "user", "content": "kart akışı"}},
            ))
            write(os.path.join(self.root, "repo", "local", "accounts.md"), "- aaaaaaaa-1111: work\n")
            done = self.run_cli("--search=kart", "--json")
        self.assertEqual(done.returncode, 0)
        data = json.loads(done.stdout)
        self.assertEqual(
            set(data),
            {"generated", "query", "words", "elapsedMs", "results", "more", "machines", "notes", "text"},
        )
        self.assertEqual(data["words"], ["kart"])
        self.assertEqual(data["results"][0]["account"], "work")
        self.assertTrue(data["results"][0]["machine"].endswith("(bu makine)"))
        self.assertEqual(data["machines"][0]["count"], 1)
        self.assertTrue(data["text"].startswith('Arama "kart": 1 sonuç · '))

    def test_search_empty_query_and_dash_query(self):
        with mock.patch.dict(os.environ, {"HOME": self.work}):
            done = self.run_cli("--search", " a ")
            dash = self.run_cli("--search=-xy", "--text")
        self.assertEqual(done.returncode, 0)
        data = json.loads(done.stdout)
        self.assertEqual(data["error"], "Sorgu boş: en az 2 harfli bir sözcük yaz.")
        self.assertEqual(data["results"], [])
        self.assertEqual(dash.returncode, 0)
        self.assertTrue(dash.stdout.startswith('Arama "-xy": 0 sonuç · '))
        self.assertIn("Sonuç yok.", dash.stdout)


class SearchTests(Base):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"HOME": self.work})
        patcher.start()
        self.addCleanup(patcher.stop)

    def chat(self, sid, *records, project="-p"):
        path = os.path.join(self.cfg, "projects", project, sid + ".jsonl")
        write(path, utf8_transcript(*records))
        return path

    def search(self, query):
        return sessions.search_local(content_search.parse_query(query), workers=1)

    def test_transcript_note_and_detail_make_one_row(self):
        cwd = os.path.join(self.work, "proj")
        self.chat("s1", {"cwd": cwd, "type": "custom-title", "customTitle": "Kartlar"},
                  say("kart akışı kararı", "2026-12-01T10:00:00Z"))
        note = os.path.join(cwd, ".claude", "k-handoff-s1.md")
        write(note, "# Devir\n\n- Karar: kart akışı tek kuyruk.\n", OLD_EPOCH)
        write(note[:-3] + ".detay.md", "Kart akışı ayrıntısı\nbaşka satır\n", OLD_EPOCH)
        result = self.search("KART akışı")
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["unreadable"], 0)
        row = result["results"][0]
        self.assertEqual(row["kind"], "session")
        self.assertEqual(row["sessionId"], "s1")
        self.assertEqual(row["title"], "Kartlar")
        self.assertEqual(row["sources"], ["transcript", "not", "detay"])
        self.assertEqual(row["matches"], 3)
        self.assertEqual(row["folder"], cwd)
        self.assertEqual(row["lastMatch"], calendar.timegm((2026, 12, 1, 10, 0, 0)))
        self.assertEqual(row["excerpt"], "kart akışı kararı")
        self.assertEqual(row["handoff"]["path"], note)
        self.assertTrue(row["handoff"]["prompt"].startswith("Önceki oturumun işine devam ediyorum."))
        self.assertTrue(row["cwdExists"])

    def test_note_without_transcript_and_dumps(self):
        old = os.path.join(self.work, "old")
        write(os.path.join(old, ".claude", "k-handoff-s2.md"), "# Eski iş\n\nkart akışı burada\n", OLD_EPOCH)
        dumps = os.path.join(self.cfg, "handoff-dumps")
        write(os.path.join(dumps, "k-handoff-s2.transcript.md"), "kullanıcı: kart akışı\n", OLD_EPOCH + 60)
        self.chat("s1", {"cwd": os.path.join(self.work, "p")}, say("başka", "2026-12-01T10:00:00Z"))
        write(os.path.join(dumps, "k-handoff-s1.transcript.md"), "kart akışı kopyası\n")
        rows = self.search("kart akışı")["results"]
        self.assertEqual([r["sessionId"] for r in rows], ["s2"])
        row = rows[0]
        self.assertEqual(row["title"], "Eski iş")
        self.assertEqual(row["sources"], ["not", "döküm"])
        self.assertIsNone(row["orgId"])
        self.assertEqual(row["folder"], old)
        self.assertEqual(row["lastMatch"], OLD_EPOCH + 60)
        self.assertEqual(row["excerpt"], "kullanıcı: kart akışı")

    def test_bot_session_and_its_note_are_skipped(self):
        cwd = os.path.join(self.work, "bot")
        self.chat("b1", {"entrypoint": "sdk-py", "cwd": cwd}, say("kart akışı", "2026-12-01T10:00:00Z"))
        write(os.path.join(cwd, ".claude", "k-handoff-b1.md"), "kart akışı\n")
        self.assertEqual(self.search("kart akışı")["results"], [])

    def test_subagent_transcripts_are_skipped(self):
        self.chat("agent-a1b2c3", {"cwd": self.work, "isSidechain": True}, say("kart akışı", "2026-12-01T10:00:00Z"))
        self.chat("s1", {"cwd": self.work, "type": "custom-title", "customTitle": "agent-a9"},
                  say("kart akışı", "2026-12-01T10:00:00Z"))
        self.assertEqual(self.search("kart akışı")["results"], [])

    def test_memory_file_is_its_own_row(self):
        path = os.path.join(self.cfg, "projects", "-p", "memory", "kart.md")
        write(path, "---\nname: kart-notu\n---\nKart akışı tek kuyruk.\n", OLD_EPOCH)
        row = self.search("kart akışı")["results"][0]
        self.assertEqual(row["kind"], "memory")
        self.assertEqual(row["path"], path)
        self.assertEqual(row["title"], "kart-notu")
        self.assertEqual(row["sources"], ["memory"])
        self.assertEqual(row["lastMatch"], OLD_EPOCH)
        self.assertNotIn("sessionId", row)

    def test_newest_first_and_at_most_30(self):
        for number in range(32):
            self.chat("s%02d" % number, {"cwd": self.work}, say("kart akışı", "2026-11-01T10:%02d:00Z" % number))
        result = self.search("kart")
        self.assertEqual(result["count"], 32)
        self.assertEqual(len(result["results"]), 30)
        self.assertEqual(result["results"][0]["sessionId"], "s31")
        self.assertEqual(result["results"][-1]["sessionId"], "s02")

    def test_note_in_a_project_outside_home(self):
        outside = os.path.join(self.root, "srv", "proj")
        self.chat("s9", {"cwd": outside}, say("başka", "2026-12-01T10:00:00Z"))
        note = os.path.join(outside, ".claude", "k-handoff-s9.md")
        write(note, "# Sunucu\n\nkart akışı\n")
        row = self.search("kart akışı")["results"][0]
        self.assertEqual(row["sessionId"], "s9")
        self.assertEqual(row["title"], "Sunucu")
        self.assertEqual(row["sources"], ["not"])
        self.assertEqual(row["folder"], outside)
        self.assertEqual(row["handoff"]["path"], note)

    def test_archived_copy_of_a_note_keeps_one_row_and_the_newest_prompt(self):
        cwd = os.path.join(self.work, "proj")
        live = os.path.join(cwd, ".claude", "k-handoff-s1.md")
        archived = os.path.join(self.cfg, "handoff-archive", "proj", "k-handoff-s1.md")
        write(archived, "# Devir\n\nkart akışı eski\n", OLD_EPOCH)
        write(live, "# Devir\n\nkart akışı yeni\n", OLD_EPOCH + 100)
        rows = self.search("kart akışı")["results"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["matches"], 2)
        self.assertEqual(rows[0]["handoff"]["path"], live)
        self.assertEqual(rows[0]["excerpt"], "kart akışı yeni")
        self.assertEqual(rows[0]["folder"], cwd)


class SearchMergeTests(Base):
    def test_fetch_remote_search_quotes_the_query(self):
        payload = json.dumps({
            "results": [{"kind": "session", "sessionId": "a"}], "more": False,
            "machines": [{"name": "x", "host": "box", "ok": True, "count": 3, "unreadable": 1}],
        })
        done = subprocess.CompletedProcess([], 0, stdout=payload + "\n", stderr="")
        query = "-x'; rm $y"
        with mock.patch.object(sessions.subprocess, "run", return_value=done) as run:
            result = sessions.fetch_remote_search(("box", "u@h", "~/repo"), query)
        command = run.call_args[0][0][-1]
        self.assertIn("sessions.py --search=" + shlex.quote(query) + " --json", command)
        self.assertEqual(shlex.split(command.split("sessions.py ", 1)[1])[0], "--search=" + query)
        self.assertTrue(result["ok"])
        self.assertEqual((result["host"], result["count"], result["unreadable"]), ("box", 3, 1))
        self.assertEqual(result["results"], [{"kind": "session", "sessionId": "a"}])

    def test_fetch_remote_search_old_script_and_remote_error(self):
        done = subprocess.CompletedProcess(
            [], 2, stdout="", stderr="usage: sessions.py [-h]\nsessions.py: error: unrecognized arguments: --search=kart\n"
        )
        with mock.patch.object(sessions.subprocess, "run", return_value=done):
            result = sessions.fetch_remote_search(("box", "u@h", "~/repo"), "kart")
        self.assertEqual(result["error"], sessions.OLD_SCRIPT)
        payload = json.dumps({"results": [], "error": sessions.NO_SEARCH_MODULE})
        done = subprocess.CompletedProcess([], 0, stdout=payload, stderr="")
        with mock.patch.object(sessions.subprocess, "run", return_value=done):
            result = sessions.fetch_remote_search(("box", "u@h", "~/repo"), "kart")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], sessions.NO_SEARCH_MODULE)

    def test_search_all_merges_machines_and_sets_more(self):
        local = {"host": "mac", "count": 1, "unreadable": 0, "results": [
            {"kind": "session", "sessionId": "a", "title": "A", "lastMatch": 100, "cwdExists": True}]}
        remote = {"name": "ubuntu", "host": "u", "ok": True, "error": None, "count": 40, "unreadable": 2,
                  "results": [{"kind": "session", "sessionId": "b", "title": "B", "lastMatch": 200, "cwdExists": True}]}
        broken = {"name": "far", "host": None, "ok": False, "error": "ssh timeout (120 s)", "count": 0,
                  "unreadable": 0, "results": []}
        by_name = {"ubuntu": remote, "far": broken}
        machines = [("ubuntu", "u@h", "~/r"), ("far", "f@h", "~/r")]
        with mock.patch.object(sessions, "load_machines", return_value=(machines, [])), \
                mock.patch.object(sessions, "search_local", return_value=local), \
                mock.patch.object(sessions, "fetch_remote_search", side_effect=lambda m, q: by_name[m[0]]):
            data = sessions.search_all("kart", ["kart"])
        here = sessions.local_name("mac")
        self.assertEqual([(r["machine"], r["sessionId"]) for r in data["results"]], [("ubuntu", "b"), (here, "a")])
        self.assertTrue(data["more"])
        self.assertEqual([m["name"] for m in data["machines"]], [here, "ubuntu", "far"])
        self.assertNotIn("results", data["machines"][0])


    def test_note_row_takes_the_transcript_copy_of_another_machine(self):
        # The Linux transcript is gone after 14 days, its note stays. The Mac keeps a copy.
        copy = {"kind": "session", "sessionId": "a", "title": "Oturum adı", "cwd": "/home/u/p",
                "folder": "/home/u/p", "cwdExists": False, "orgId": "org-1", "matches": 3,
                "sources": ["transcript"], "lastMatch": 200, "excerpt": "mac kopyası", "handoff": None}
        note = {"kind": "session", "sessionId": "a", "title": "Not başlığı", "cwd": None,
                "folder": "/home/u/p", "cwdExists": True, "orgId": None, "matches": 1,
                "sources": ["not"], "lastMatch": 100, "excerpt": "not satırı",
                "handoff": {"path": "/home/u/p/.claude/k-handoff-a.md", "prompt": "P"}}
        machines = [
            {"name": "mac", "ok": True, "count": 1, "unreadable": 0, "results": [copy]},
            {"name": "ubuntu", "ok": True, "count": 1, "unreadable": 0, "results": [note]},
        ]
        data = sessions.finish_search(machines, [])
        self.assertEqual(len(data["results"]), 1)
        row = data["results"][0]
        self.assertEqual(row["machine"], "ubuntu")
        self.assertEqual(row["orgId"], "org-1")
        self.assertEqual(row["title"], "Oturum adı")
        self.assertEqual(row["sources"], ["transcript", "not"])
        self.assertEqual(row["matches"], 4)
        self.assertEqual((row["lastMatch"], row["excerpt"]), (200, "mac kopyası"))
        self.assertEqual(row["handoff"]["prompt"], "P")
        # The folder is on the note's machine: the caption must not say it is missing.
        self.assertEqual((row["cwd"], row["cwdExists"]), ("/home/u/p", True))

    def test_a_copy_goes_when_the_home_machine_has_the_transcript_too(self):
        copy = {"kind": "session", "sessionId": "a", "title": "Kopya", "cwd": "/home/u/p",
                "folder": "/home/u/p", "cwdExists": False, "orgId": "org-1", "matches": 3,
                "sources": ["transcript"], "lastMatch": 200, "excerpt": "mac kopyası", "handoff": None}
        home = {"kind": "session", "sessionId": "a", "title": "Asıl", "cwd": "/home/u/p",
                "folder": "/home/u/p", "cwdExists": True, "orgId": "org-2", "matches": 2,
                "sources": ["transcript"], "lastMatch": 150, "excerpt": "ubuntu satırı", "handoff": None}
        machines = [
            {"name": "mac", "ok": True, "count": 1, "unreadable": 0, "results": [copy]},
            {"name": "ubuntu", "ok": True, "count": 1, "unreadable": 0, "results": [home]},
        ]
        data = sessions.finish_search(machines, [])
        self.assertEqual([(r["machine"], r["matches"], r["excerpt"], r["orgId"]) for r in data["results"]],
                         [("ubuntu", 2, "ubuntu satırı", "org-2")])

    def test_finish_search_cuts_the_merged_list_at_the_limit(self):
        def rows(prefix, first):
            return [{"kind": "session", "sessionId": "%s%d" % (prefix, i), "title": prefix,
                     "lastMatch": first + i, "cwdExists": True} for i in range(20)]

        machines = [
            {"name": "mac", "ok": True, "count": 20, "unreadable": 0, "results": rows("m", 0)},
            {"name": "ubuntu", "ok": True, "count": 20, "unreadable": 0, "results": rows("u", 100)},
        ]
        data = sessions.finish_search(machines, [])
        self.assertEqual(len(data["results"]), sessions.SEARCH_LIMIT)
        self.assertTrue(data["more"])
        self.assertEqual(data["results"][0]["sessionId"], "u19")
        self.assertEqual(data["results"][-1]["sessionId"], "m10")

class SearchTextTests(unittest.TestCase):
    def test_render_search_text(self):
        rows = [
            {"kind": "session", "machine": "mac", "account": None, "title": "Kart", "lastMatch": OLD_EPOCH,
             "matches": 2, "sources": ["transcript", "not"], "excerpt": "kart akışı", "folder": "/w/p",
             "handoff": {"path": "/w/p/.claude/k-handoff-s1.md", "prompt": "PROMPT"}},
            {"kind": "memory", "machine": "ubuntu", "title": "kart-notu", "lastMatch": None, "matches": 1,
             "sources": ["memory"], "excerpt": None, "path": "/m/kart.md", "folder": None, "handoff": None},
        ]
        data = {"query": "kart", "elapsedMs": 9800, "more": False, "results": rows, "notes": ["not 1"],
                "machines": [{"name": "mac", "ok": True, "unreadable": 2},
                             {"name": "far", "ok": False, "error": "ssh timeout (120 s)"}]}
        self.assertEqual(sessions.render_search_text(data), "\n".join([
            'Arama "kart": 2 sonuç · 9,8 sn',
            "",
            "1. Kart",
            "   mac · hesap bilinmiyor · son eşleşme 2023-11-15 01:13 TR · 2 eşleşme · transcript, not",
            "   Alıntı: kart akışı",
            "   Klasör: /w/p",
            "   Prompt: PROMPT",
            "2. kart-notu",
            "   ubuntu · zaman bilinmiyor · 1 eşleşme · memory",
            "   Yol: /m/kart.md",
            "Hata: far: ssh timeout (120 s)",
            "Okunamayan 2 dosya.",
            "Not: not 1",
        ]) + "\n")

    def test_render_search_text_more_limit_and_error(self):
        rows = [{"kind": "memory", "machine": "m", "title": "t%d" % n, "lastMatch": None, "matches": 1,
                 "sources": ["memory"], "path": "/p%d" % n} for n in range(30)]
        text = sessions.render_search_text(
            {"query": "x", "elapsedMs": 0, "more": True, "results": rows, "machines": [], "notes": []}
        )
        self.assertTrue(text.startswith('Arama "x": 30+ sonuç, ilk 30 gösteriliyor · 0,0 sn\n'))
        self.assertIn("15. t14", text)
        self.assertNotIn("16. t15", text)
        self.assertIn("Panelde 30 sonuç var.", text)
        self.assertEqual(sessions.render_search_text({"error": sessions.content_search.EMPTY_QUERY}),
                         sessions.content_search.EMPTY_QUERY + "\n")


    def test_render_search_text_marks_a_folder_that_is_not_on_the_machine(self):
        row = {"kind": "session", "machine": "mac", "account": "work", "title": "Kopya", "lastMatch": None,
               "matches": 1, "sources": ["transcript"], "folder": "/home/u/p", "cwdExists": False}
        text = sessions.render_search_text(
            {"query": "x", "elapsedMs": 0, "more": False, "results": [row], "machines": [], "notes": []}
        )
        self.assertIn("   mac · klasör bu makinede yok · work · zaman bilinmiyor · 1 eşleşme · transcript\n", text)

class DropCopiesTest(unittest.TestCase):
    def test_copy_without_folder_goes_when_another_machine_owns_it(self):
        machines = [
            {"name": "mac", "sessions": [
                {"sessionId": "a", "cwdExists": False},
                {"sessionId": "b", "cwdExists": False},
                {"sessionId": "c", "cwdExists": True},
            ]},
            {"name": "ubuntu", "sessions": [{"sessionId": "a", "cwdExists": True}]},
        ]
        sessions.drop_copies(machines)
        self.assertEqual([x["sessionId"] for x in machines[0]["sessions"]], ["b", "c"])
        self.assertEqual([x["sessionId"] for x in machines[1]["sessions"]], ["a"])

    def test_drop_copies_works_on_search_results(self):
        machines = [
            {"name": "mac", "results": [
                {"kind": "session", "sessionId": "a", "cwdExists": False},
                {"kind": "memory", "path": "/m.md", "cwdExists": True},
            ]},
            {"name": "ubuntu", "results": [{"kind": "session", "sessionId": "a", "cwdExists": True}]},
        ]
        sessions.drop_copies(machines, "results")
        self.assertEqual([r.get("path") for r in machines[0]["results"]], ["/m.md"])
        self.assertEqual(len(machines[1]["results"]), 1)


if __name__ == "__main__":
    unittest.main()
