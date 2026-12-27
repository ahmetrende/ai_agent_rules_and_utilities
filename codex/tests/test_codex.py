"""Regression tests for the Codex installer and platform adapters."""

import io
import json
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "codex"))

import guidance
import handoff
import hooks
import oturum
import term_sync
import transcript
from common import data_dir
from usage import LimitPolicy, account_sample, key_seen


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


class PromptTests(unittest.TestCase):
    def test_prompt_is_the_one_of_the_oturum_pane(self):
        sys.path.insert(0, str(ROOT / "local-mods" / "oturum" / "bin"))
        import sessions
        self.assertEqual(handoff.prompt("/w/.claude/a-handoff-1.md"), sessions.handoff_prompt("/w/.claude/a-handoff-1.md"))


class CodexTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        # Keep the real Claude Code conf of this machine out of the tests.
        env = patch.dict("os.environ", {"USAGE_LIMIT_CONF": str(self.root / "no-claude-conf")})
        env.start()
        self.addCleanup(env.stop)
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
        path = self.transcript(text("user", "Bu görev için durum yaz.") + text("assistant", "Tamam.") + usage)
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

    def test_transfer_matches_only_sessions_in_the_destination_login(self):
        block = {"name": "Same title", "Klasör": str(self.root), "Prompt": "Test.", "parent": None}
        old = {"id": "previous-login", "name": block["name"], "cwd": block["Klasör"]}
        server = MagicMock()

        def request(method, params=None):
            if method == "thread/list":
                return {"data": [] if params["currentAccountOnly"] else [old]}
            if method == "thread/start":
                return {"thread": {"id": "new-login"}}
            return {}

        server.call.side_effect = request
        with patch.object(oturum, "codex_home", return_value=self.home), \
                patch.object(oturum, "AppServer") as connect, \
                patch.object(oturum, "start_daemon"), patch.object(oturum, "queue") as queue:
            connect.return_value.__enter__.return_value = server
            result = oturum.apply_transfer(self.home, [block])
        self.assertEqual(result, [{"name": "Same title", "session": "new-login"}])
        queue.assert_not_called()
        first = server.call.call_args_list[0]
        self.assertEqual(first.args[0], "thread/list")
        self.assertTrue(first.args[1]["currentAccountOnly"])

    def transfer_over(self, status, archive=None):
        """Move a block onto an open session with the same name. Return (result, called methods)."""
        block = {"name": "Same title", "Klasör": str(self.root), "Prompt": "Test.", "parent": None}
        old = {"id": "old", "name": block["name"], "cwd": block["Klasör"], "status": {"type": status}}
        server, calls = MagicMock(), []

        def request(method, params=None):
            calls.append((method, (params or {}).get("threadId")))
            if method == "thread/list":
                return {"data": [old]}
            if method == "thread/start":
                return {"thread": {"id": "new"}}
            if method == "thread/archive" and archive:
                raise archive
            return {}

        server.call.side_effect = request
        with patch.object(oturum, "codex_home", return_value=self.home), \
                patch.object(oturum, "AppServer") as connect, patch.object(oturum, "start_daemon"):
            connect.return_value.__enter__.return_value = server
            result = oturum.apply_transfer(self.home, [block])
        return result, calls

    def test_transfer_opens_a_new_session_and_archives_the_old_one(self):
        result, calls = self.transfer_over("idle")
        self.assertEqual(result, [{"name": "Same title", "session": "new", "archived": "old"}])
        self.assertEqual(calls[-2:], [("turn/start", "new"), ("thread/archive", "old")])

    def test_transfer_leaves_a_running_session_alone(self):
        result, calls = self.transfer_over("active")
        self.assertIn("çalışıyor", result[0]["error"])
        self.assertEqual([method for method, _ in calls], ["thread/list"])

    def test_transfer_reports_an_archive_error_and_keeps_the_new_session(self):
        result, _ = self.transfer_over("idle", RuntimeError("no"))
        self.assertEqual(result[0]["session"], "new")
        self.assertIn("arşivlenemedi", result[0]["warning"])

    def test_remote_transfer_routes_only_to_the_configured_machine(self):
        block = {"name": "Remote title", "Makine": "lab", "Klasör": "/work/project",
                 "Prompt": "Synthetic test handoff.", "parent": None}
        remote = ("team/lab", "codex-test-host", "/opt/shared repo")
        reply = subprocess.CompletedProcess([], 0, stdout='[{"session":"remote-thread"}]')
        with patch.object(oturum, "codex_home", return_value=self.home), \
                patch.object(oturum, "machines", return_value=[remote]), \
                patch.object(oturum, "start_daemon") as daemon, \
                patch.object(oturum.subprocess, "run", return_value=reply) as ssh:
            result = oturum.apply_transfer(self.home, [block])
        self.assertEqual(result[0]["session"], "remote-thread")
        daemon.assert_not_called()
        call = ssh.call_args
        self.assertEqual(call.args[0][-2], "codex-test-host")
        self.assertIn("al --json --uygula --yerel", call.args[0][-1])
        self.assertNotIn("Synthetic test handoff.", call.args[0][-1])
        payload, = oturum.parse_transfer(call.kwargs["input"])
        self.assertEqual(payload["Makine"], "localhost")
        self.assertEqual(payload["Prompt"], block["Prompt"])

    def test_ambiguous_machine_is_not_contacted(self):
        block = {"name": "Ambiguous", "Makine": "lab", "Klasör": "/work/project",
                 "Prompt": "Synthetic test handoff.", "parent": None}
        hosts = [("one/lab", "host-one", "/opt/repo"), ("two/lab", "host-two", "/opt/repo")]
        with patch.object(oturum, "codex_home", return_value=self.home), \
                patch.object(oturum, "machines", return_value=hosts), \
                patch.object(oturum, "remote_call") as ssh:
            result = oturum.apply_transfer(self.home, [block])
        self.assertIn("SSH bağlantısı doğrulanamadı", result[0]["error"])
        ssh.assert_not_called()

    def test_transcript_rejects_paths_outside_codex_history(self):
        path = self.root / "outside.jsonl"
        path.write_text("")
        self.assertIsNone(transcript.local_transcript(self.home, str(path)))

    def run_main(self, payload):
        return self.run_raw(json.dumps(payload))

    def run_raw(self, raw):
        stdout = io.StringIO()
        with patch.object(sys, "argv", ["hooks.py", "--codex-home", str(self.home)]), \
                patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw.encode()))), \
                patch.object(sys, "stdout", stdout), patch.object(sys, "stderr", io.StringIO()):
            self.assertEqual(hooks.main(), 0)
        return stdout.getvalue()

    def test_remote_call_puts_json_before_double_dash(self):
        reply = subprocess.CompletedProcess([], 0, stdout="[]")
        with patch.object(oturum.subprocess, "run", return_value=reply) as ssh:
            oturum.remote_call(("lab", "codex-test-host", "/opt/repo"), ["ara", "--sonuc", "30", "--", "x"])
        remote = ssh.call_args.args[0][-1]
        self.assertIn("oturum.py ara --json --sonuc 30 -- x", remote)
        self.assertLess(remote.index("--json"), remote.index(" -- "))

    def test_bad_state_file_does_not_deny_but_secret_guard_error_does(self):
        path = self.transcript(text("user", "Merhaba.") + text("assistant", "Selam."))
        state = data_dir(self.home) / "sessions" / (SESSION + ".json")
        state.parent.mkdir(parents=True)
        safe = self.event("PreToolUse", path, tool_name="Bash", tool_input={"command": "ls"})
        for content in ("{broken", "[1, 2]"):
            state.write_text(content)
            self.assertEqual(self.run_main(safe), "")
        with patch.object(hooks, "dispatch", side_effect=OSError("boom")):
            self.assertEqual(self.run_main(safe), "")
        with patch.object(hooks, "secret_guard", side_effect=OSError("boom")):
            out = json.loads(self.run_main(safe))
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_unreadable_payload_is_denied_only_for_a_tool_call(self):
        payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "ls"}})
        deep = '{"hook_event_name": "PreToolUse", "tool_input": ' + "[" * 200000 + "]" * 200000 + "}"
        for raw in (payload[:-2], deep, "", "[1]"):
            out = json.loads(self.run_raw(raw))
            self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny", raw[:60])
        self.assertEqual(self.run_raw('{"hook_event_name": "Stop", "turn_id": '), "")

    def test_any_guard_exception_denies(self):
        safe = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "ls"}}
        with patch.object(hooks, "secret_guard", side_effect=KeyError("x")):
            out = json.loads(self.run_main(safe))
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        with patch.object(hooks, "dispatch", side_effect=KeyError("x")):
            self.assertEqual(self.run_main(safe), "")

    def test_guard_knows_the_folder_and_the_text_fields(self):
        keys = str(Path.home() / ".ssh")

        def verdict(tool, value, cwd="/w"):
            out = hooks.secret_guard({"tool_name": tool, "cwd": cwd, "tool_input": value})
            return out["hookSpecificOutput"]["permissionDecision"] if out else None

        self.assertEqual(verdict("Bash", {"command": "cat id_rsa"}, keys), "deny")
        self.assertEqual(verdict("exec_command", {"cmd": "cat id_rsa", "workdir": keys}), "deny")
        self.assertEqual(verdict("read_file", {"path": "id_rsa"}, keys), "deny")
        self.assertEqual(verdict("write_stdin", {"session_id": 1, "chars": "cat ~/.ssh/id_rsa\n"}), "deny")
        self.assertEqual(verdict("exec", {"input": "cat ~/.ssh/id_rsa"}), "deny")
        self.assertIsNone(verdict("Bash", {"command": "ls"}))
        self.assertIsNone(verdict("mcp__notes__add", {"input": "never run cat ~/.ssh/id_rsa"}))

    @unittest.skipUnless(shutil.which("zstd"), "no zstd command")
    def test_packed_transcript_is_listed_searched_and_dumped(self):
        path = self.transcript(text("user", "Bu index migration için not yaz.") + text("assistant", "Migration bitti."))
        subprocess.run(["zstd", "-q", "--rm", str(path)], check=True)
        packed = path.with_name(path.name + ".zst")
        self.assertEqual(transcript.local_transcript(self.home, str(path)), packed.resolve())
        row, = oturum.entries(self.home, native=False)
        self.assertEqual((row["id"], row["cwd"]), (SESSION, str(self.root)))
        found, = oturum.search(self.home, [row], "INDEX migration", 10)
        self.assertEqual(found["matches"], 1)
        note = handoff.save(self.home, self.event("PreCompact", path), "test")
        self.assertIn("Migration bitti.", note.read_text())
        messages, offset = transcript.user_messages(packed)
        self.assertEqual((len(messages), offset), (1, packed.stat().st_size))
        packed.write_bytes(b"broken")
        errors = io.StringIO()
        with patch.object(sys, "stderr", errors):
            self.assertEqual(oturum.entries(self.home, native=False), [])
        self.assertIn("1 transcript okunamadı", errors.getvalue())

    def test_reset_jitter_is_the_same_window(self):
        policy = LimitPolicy()
        now = int(time.time())
        reset = now + 600
        first, = policy.windows({"primary": rate(96, reset=reset)}, now)
        seen = {first["key"]}
        near, = policy.windows({"primary": rate(96, reset=reset + 2)}, now)
        later, = policy.windows({"primary": rate(96, reset=reset + 18000)}, now)
        self.assertTrue(key_seen(near["key"], seen))
        self.assertFalse(key_seen(later["key"], seen))
        usage = row("event_msg", {"type": "token_count", "rate_limits": {"primary": rate(96, reset=reset)}})
        path = self.transcript(text("assistant", "Tamam.") + usage)
        with patch.object(handoff, "checkpoint", side_effect=handoff.save):
            first_turn = hooks.dispatch(self.home, self.event("UserPromptSubmit", path, prompt="Bir"))
            self.assertIn("ara ver", first_turn["hookSpecificOutput"]["additionalContext"])
            usage = row("event_msg", {"type": "token_count", "rate_limits": {"primary": rate(96, reset=reset + 2)}})
            path = self.transcript(text("assistant", "Tamam.") + usage)
            second = hooks.dispatch(self.home, self.event("UserPromptSubmit", path, turn_id="turn-2", prompt="İki"))
        self.assertNotIn("ara ver", second["hookSpecificOutput"]["additionalContext"])

    def test_later_prompts_after_a_stop_ask_for_handoff_update(self):
        usage = row("event_msg", {"type": "token_count", "rate_limits": {"primary": rate(96)}})
        path = self.transcript(text("assistant", "Tamam.") + usage)
        with patch.object(handoff, "checkpoint", side_effect=handoff.save):
            first = hooks.dispatch(self.home, self.event("UserPromptSubmit", path, prompt="Bir"))
            self.assertIn(hooks.NOTE_REQUEST, first["hookSpecificOutput"]["additionalContext"])
            second = hooks.dispatch(self.home, self.event("UserPromptSubmit", path, turn_id="turn-2", prompt="İki"))
        context = second["hookSpecificOutput"]["additionalContext"]
        self.assertIn(hooks.NOTE_REQUEST, context)
        self.assertIn("Kullanım limiti", context)
        self.assertNotIn("ara ver", context)

    def test_ask_directive_names_override_and_question_unlocks_tools(self):
        usage = row("event_msg", {"type": "token_count", "rate_limits": {"secondary": rate(90, 10080)}})
        path = self.transcript(text("assistant", "Tamam.") + usage)
        word = LimitPolicy().config["OVERRIDE_WORD"] or "#limit-devam"
        with patch.object(handoff, "checkpoint", side_effect=handoff.save):
            begin = hooks.dispatch(self.home, self.event("UserPromptSubmit", path, prompt="Bir"))
        context = begin["hookSpecificOutput"]["additionalContext"]
        self.assertIn(word, context)
        self.assertIn(hooks.NOTE_REQUEST, context)
        shell = self.event("PreToolUse", path, tool_name="Bash", tool_input={"command": "ls"})
        self.assertEqual(hooks.dispatch(self.home, shell)["hookSpecificOutput"]["permissionDecision"], "deny")
        question = self.event("PreToolUse", path, tool_name="request_user_input", tool_input={})
        self.assertEqual(hooks.dispatch(self.home, question), {})
        self.assertEqual(hooks.dispatch(self.home, shell), {})

    def test_new_session_gets_warning_without_stop(self):
        usage = row("event_msg", {"type": "token_count", "rate_limits": {"primary": rate(96)}})
        path = self.transcript(text("user", "Merhaba.") + usage)
        with patch.object(handoff, "checkpoint", side_effect=handoff.save):
            begin = hooks.dispatch(self.home, self.event("UserPromptSubmit", path, prompt="Merhaba."))
        context = begin["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Kullanım limiti", context)
        self.assertNotIn("ara ver", context)
        shell = self.event("PreToolUse", path, tool_name="Bash", tool_input={"command": "ls"})
        self.assertEqual(hooks.dispatch(self.home, shell), {})

    def test_installed_claude_conf_wins_over_the_copy(self):
        conf = self.root / "usage-limit.conf"
        conf.write_text("OVERRIDE_WORD=#test-word\n")
        with patch.dict("os.environ", {"USAGE_LIMIT_CONF": str(conf)}):
            self.assertEqual(LimitPolicy().config["OVERRIDE_WORD"], "#test-word")

    def test_context_pressure_full_request_once_per_bucket(self):
        def usage(tokens):
            return {"model_context_window": 1000000, "last_token_usage": {"total_tokens": tokens}}

        state = {}
        self.assertEqual(hooks.context_pressure(usage(350000), state)[0], "full")
        self.assertIsNone(hooks.context_pressure(usage(355000), state)[0])
        self.assertEqual(hooks.context_pressure(usage(360000), state)[0], "step")
        self.assertEqual(hooks.context_pressure(usage(400000), state)[0], "full")
        event = {"session_id": SESSION, "turn_id": "t", "prompt": "x", "hook_event_name": "UserPromptSubmit"}
        state = {}
        with patch.object(handoff, "checkpoint", return_value=Path("/work/.claude/test-handoff.md")):
            full = hooks.handle_turn(self.home, event, "UserPromptSubmit", state, [], usage(350000), LimitPolicy())
            step = hooks.handle_turn(self.home, event, "UserPromptSubmit", state, [], usage(360000), LimitPolicy())
        text_full = full["hookSpecificOutput"]["additionalContext"]
        self.assertIn("CLEAR · ~350K token · <durum> · handoff HH:MM · /work/.claude/test-handoff.md", text_full)
        self.assertIn("~360K token", step["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn("CLEAR ·", step["hookSpecificOutput"]["additionalContext"])


if __name__ == "__main__":
    unittest.main()
