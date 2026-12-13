"""Regression tests for the Codex installer and platform adapters."""

import json
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "codex"))

import guidance
import handoff
import hooks
import oturum
import term_sync
import transcript
from common import data_dir
from usage import LimitPolicy, account_sample


SESSION = "12345678-1234-1234-1234-123456789012"


def row(kind, payload, now=None):
    value = now if now is not None else time.time()
    return json.dumps({
        "timestamp": datetime.fromtimestamp(value, timezone.utc).isoformat(),
        "type": kind, "payload": payload,
    }, ensure_ascii=False) + "\n"


def text(role, value):
    body = {"type": "message", "role": role, "content": [{"type": "input_text", "text": value}]}
    return row("response_item", body)


def rate(percent, window=300, reset=None, native=False):
    expiration = int(time.time()) + 600 if reset is None else reset
    if native:
        return {"windowDurationMins": window, "resetsAt": expiration, "usedPercent": percent}
    return {"window_minutes": window, "resets_at": expiration, "used_percent": percent}


class CodexTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / "codex"
        self.skills = self.root / "skills"
        self.personal = self.root / "shared" / "local"
        self.personal.mkdir(parents=True)
        (self.personal / "secret-guard.local.json").write_text('{"paths": []}\n')
        (self.personal / "override.md").write_text("Türkçe yaz: dosya\n", encoding="utf-8")
        self.launch = [sys.executable, "-EsB", str(ROOT / "codex/install.py"),
                       "--codex-home", str(self.home), "--skills-dir", str(self.skills),
                       "--personal-dir", str(self.personal)]

    def run_install(self, *args):
        return subprocess.run([*self.launch, *args], capture_output=True, text=True, timeout=15)

    def transcript(self, body):
        path = self.home / "sessions/2026/12/13" / ("rollout-" + SESSION + ".jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        meta = {"id": SESSION, "cwd": str(self.root), "name": "Test"}
        path.write_text(row("session_meta", meta) + body, encoding="utf-8")
        return path

    def event(self, kind, path, **changes):
        return {"hook_event_name": kind, "session_id": SESSION, "turn_id": "turn-1",
                "cwd": str(self.root), "transcript_path": str(path), **changes}

    def test_check_is_read_only_install_keeps_user_entries_and_rollback(self):
        self.home.mkdir()
        original = b"# Personal guidance\n"
        guide = self.home / "AGENTS.override.md"
        guide.write_bytes(original)
        legacy = str(Path.home() / ".claude/hooks/secret-guard-codex.py")
        legacy_command = "/usr/bin/python3 -I " + shlex.quote(legacy)
        custom = {"type": "command", "command": "custom-hook"}
        settings = {"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": legacy_command}, custom]}]}}
        hooks_path = self.home / "hooks.json"
        hooks_path.write_text(json.dumps(settings))
        previous_hooks = hooks_path.read_bytes()
        first = self.run_install("--check")
        self.assertEqual(first.returncode, 1, first.stderr)
        self.assertEqual(guide.read_bytes(), original)
        self.assertFalse(data_dir(self.home).exists())
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        output = json.loads(hooks_path.read_bytes())["hooks"]
        self.assertIn({"hooks": [custom]}, output["PreToolUse"])
        self.assertNotIn(legacy_command, hooks_path.read_text())
        self.assertIn("codex/hooks.py", hooks_path.read_text())
        current = guide.read_text()
        self.assertTrue(current.startswith(original.decode()))
        self.assertIn(guidance.START, current)
        self.assertNotIn("AskUserQuestion", current)
        self.assertNotIn("wrap_up", current)
        self.assertTrue((self.skills / "humanizer-tr/SKILL.md").is_file())
        self.assertIn("oturum.py", (self.skills / "oturum/SKILL.md").read_text())
        self.assertEqual(self.run_install("--check").returncode, 0)
        self.assertIn("güncel", self.run_install().stdout)
        backups = data_dir(self.home) / "backups"
        backup, = list(backups.iterdir())
        self.assertEqual(self.run_install("--rollback", backup.name).returncode, 0)
        self.assertEqual(guide.read_bytes(), original)
        self.assertEqual(hooks_path.read_bytes(), previous_hooks)
        self.assertFalse((self.skills / "oturum/SKILL.md").is_file())

    def test_shared_legacy_guidance_is_replaced_in_place(self):
        self.home.mkdir()
        target = self.home / "AGENTS.md"
        target.write_text(
            f"<!-- Generated by ai_agent_rules: {self.personal.parent} skills=adhd-tr. Do not edit this file. -->\n"
            "Generated legacy content.\n",
        )
        self.assertEqual(self.run_install().returncode, 0)
        self.assertEqual(target.read_text().count(guidance.START), 1)
        self.assertNotIn("Generated legacy content", target.read_text())

    def test_registered_secret_guard_runs_without_claude(self):
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        handler = json.loads((self.home / "hooks.json").read_bytes())["hooks"]["PreToolUse"][0]["hooks"][0]
        path = self.transcript("")
        payload = self.event("PreToolUse", path, tool_name="Bash", tool_input={"command": "cat .env"})
        proc = subprocess.run(shlex.split(handler["command"]), input=json.dumps(payload),
                              capture_output=True, text=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        payload["tool_input"]["command"] = "git status --short"
        proc = subprocess.run(shlex.split(handler["command"]), input=json.dumps(payload),
                              capture_output=True, text=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(proc.stdout)

    def test_limit_stages_match_shared_defaults_and_expire(self):
        policy = LimitPolicy()
        now = int(time.time())
        self.assertEqual(policy.windows({"primary": rate(94)}, now), [])
        five, = policy.windows({"primary": rate(95)}, now)
        self.assertEqual((five["stage"], five["kind"]), (1, "stop"))
        week, = policy.windows({"secondary": rate(90, 10080, native=True)}, now)
        self.assertEqual((week["stage"], week["kind"]), (1, "ask"))
        week, = policy.windows({"secondary": rate(95, 10080)}, now)
        self.assertEqual((week["stage"], week["kind"]), (2, "stop"))
        self.assertEqual(policy.windows({"primary": rate(100, reset=now)}, now), [])

    def test_limits_pause_each_turn_once_and_can_be_skipped(self):
        usage = row("event_msg", {"type": "token_count", "rate_limits": {"primary": rate(96)}})
        path = self.transcript(text("user", "Bu görev için durum yaz.") + usage)
        with patch.object(handoff, "checkpoint", side_effect=handoff.save):
            begin = hooks.dispatch(self.home, self.event("UserPromptSubmit", path, prompt="Devam edelim"))
            self.assertIn("ara ver", begin["hookSpecificOutput"]["additionalContext"])
            shell = self.event("PreToolUse", path, tool_name="Bash", tool_input={"command": "ls"})
            self.assertEqual(hooks.dispatch(self.home, shell)["hookSpecificOutput"]["permissionDecision"], "deny")
            stop = hooks.dispatch(self.home, self.event("Stop", path))
            self.assertIn("Kullanım limiti", stop["systemMessage"])
            new = self.event("PreToolUse", path, turn_id="turn-2", tool_name="Bash", tool_input={"command": "ls"})
            self.assertEqual(hooks.dispatch(self.home, new), {})
            path = self.transcript(usage + row("event_msg", {"type": "token_count",
                                   "rate_limits": {"primary": rate(98, reset=int(time.time()) + 1500)}}))
            begin = hooks.dispatch(self.home, self.event("UserPromptSubmit", path, turn_id="turn-3", prompt="#limit-devam"))
            self.assertEqual(begin, {})

    def test_account_samples_do_not_cross_accounts(self):
        now = int(time.time())
        data = {"primary": rate(98)}
        policy = LimitPolicy()
        self.assertEqual(account_sample(self.home, "one", data, now, now, policy, False), data)
        self.assertEqual(account_sample(self.home, "two", {}, 0, now, policy, False), {})
        self.assertEqual(account_sample(self.home, "one", {}, 0, now, policy, False), data)

    def test_handoff_search_dump_and_transfer(self):
        path = self.transcript(text("user", "Bu index migration için not yaz.")
                               + text("assistant", "Migration tamamlandı."))
        note = handoff.save(self.home, self.event("PreCompact", path), "test")
        self.assertIn("READ FIRST", note.read_text())
        self.assertIsNotNone(handoff.load(self.home, self.event("SessionStart", path)))
        dump = handoff.dump(path, note.parent, "test", SESSION, self.root)
        self.assertIn("Migration tamamlandı.", dump.read_text())
        rows = oturum.entries(self.home, native=False)
        found, = oturum.search(self.home, rows, "INDEX migration", 10)
        self.assertEqual(found["id"], SESSION)
        encoded = oturum.transfer_text(rows, [SESSION])
        block, = oturum.parse_transfer(encoded)
        self.assertEqual(block["Klasör"], str(self.root))
        self.assertIn("READ FIRST", block["Prompt"])

    def test_profile_counts_only_user_prose_and_resumes_partial_append(self):
        fake_claude = self.root / "no-claude-cache.json"
        path = self.transcript(text("user", "Bu klasör için dosya yaz ve klasör kullan.\n") * 7
                               + text("assistant", "Bu dosya ve klasör için yaz.") * 4
                               + text("user", "# AGENTS.md instructions\nBu index dosyası."))
        next_line = text("user", "Bu klasör için dosya yaz ve klasör kullan.")
        with path.open("a") as stream:
            stream.write(next_line[:70])
        with patch.object(term_sync.terms, "CACHE_FILE", str(fake_claude)):
            profile = term_sync.update(self.home, self.personal)
            self.assertIn("Kaynak: 7 mesaj", profile)
            self.assertIn("Türkçe yaz: klasör", profile)
            with path.open("a") as stream:
                stream.write(next_line[70:])
            profile = term_sync.update(self.home, self.personal)
            self.assertIn("Kaynak: 8 mesaj", profile)
            cache = (data_dir(self.home) / "term-counts.json").read_text()
            self.assertNotIn("Bu klasör için", cache)

    def test_transcript_rejects_paths_outside_codex_history(self):
        path = self.root / "outside.jsonl"
        path.write_text("")
        self.assertIsNone(transcript.local_transcript(self.home, str(path)))


if __name__ == "__main__":
    unittest.main()
