"""Extra regression tests: handoff notes, AGENTS.md owners, skill copies, codex binary path."""

import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "codex"))

import app_server
import guidance
import handoff
import install
from common import data_dir

import codex_rules


SESSION = "12345678-1234-1234-1234-123456789012"
OTHER = "22345678-1234-1234-1234-123456789012"


def row(kind, payload):
    return json.dumps({
        "timestamp": datetime.fromtimestamp(time.time(), timezone.utc).isoformat(),
        "type": kind, "payload": payload,
    }, ensure_ascii=False) + "\n"


def message(role, value):
    kind = "input_text" if role == "user" else "output_text"
    return row("response_item", {"type": "message", "role": role, "content": [{"type": kind, "text": value}]})


class ExtraTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.home = self.root / "codex"
        self.home.mkdir()
        self.project = str(self.root / "project")

    def event(self, session=SESSION, **changes):
        return {"session_id": session, "cwd": self.project, **changes}

    def transcript(self, body):
        path = self.home / "sessions/2026/12/13" / ("rollout-" + SESSION + ".jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(row("session_meta", {"id": SESSION, "cwd": self.project}) + body, encoding="utf-8")
        return path

    def test_long_summary_is_matched_cut_and_marked(self):
        long_text = "x" * 9000
        found = handoff.HANDOFF_TEXT.search(f"<codex-handoff>\n{long_text}\n</codex-handoff>")
        self.assertIsNotNone(found)
        note = handoff.save(self.home, self.event(), "agent özeti", found[1])
        text = note.read_text(encoding="utf-8")
        self.assertLessEqual(len(text), handoff.NOTE_LIMIT)
        self.assertIn("kesildi", text)

    def test_automatic_checkpoint_keeps_agent_summary(self):
        note = handoff.save(self.home, self.event(), "agent özeti", "AGENT-SUMMARY-TEXT")
        self.assertIn(f"- Proje: {self.project}\n", note.read_text(encoding="utf-8"))
        path = self.transcript(message("user", "yeni istek") + message("assistant", "yeni cevap"))
        handoff.save(self.home, self.event(transcript_path=str(path)), "oturum sonu")
        text = note.read_text(encoding="utf-8")
        self.assertIn("AGENT-SUMMARY-TEXT", text)
        self.assertIn("## Son konuşma kayıtları", text)
        self.assertIn("yeni cevap", text)

    def test_clear_loads_only_a_single_candidate(self):
        first = handoff.save(self.home, self.event(), "agent özeti", "one")
        self.assertEqual(handoff.load(self.home, self.event(OTHER, source="clear")), first)
        handoff.save(self.home, self.event(OTHER), "agent özeti", "two")
        third = "32345678-1234-1234-1234-123456789012"
        self.assertEqual(len(handoff.clear_candidates(self.home, self.event(third, source="clear"))), 2)
        self.assertIsNone(handoff.load(self.home, self.event(third, source="clear")))

    def test_clear_skips_old_notes_and_prefers_the_one_just_written(self):
        first = handoff.save(self.home, self.event(), "agent özeti", "one")
        second = handoff.save(self.home, self.event(OTHER), "agent özeti", "two")
        new = self.event("32345678-1234-1234-1234-123456789012", source="clear")
        now = time.time()
        os.utime(first, (now - 3600, now - 3600))
        self.assertEqual(handoff.load(self.home, new), second)
        os.utime(second, (now - 7200, now - 7200))
        self.assertEqual(len(handoff.clear_candidates(self.home, new)), 2)
        os.utime(first, (now - 4 * 86400, now - 4 * 86400))
        self.assertEqual(handoff.load(self.home, new), second)
        os.utime(second, (now - 4 * 86400, now - 4 * 86400))
        self.assertIsNone(handoff.load(self.home, new))

    def test_prune_deletes_old_dumps_and_state_and_keeps_notes(self):
        note = handoff.save(self.home, self.event(), "agent özeti", "one")
        dump = note.with_name("handoff.transcript.md")
        state = data_dir(self.home) / "sessions" / (SESSION + ".json")
        fresh = data_dir(self.home) / "sessions" / (OTHER + ".json")
        state.parent.mkdir(parents=True)
        for path in (dump, state, state.with_suffix(".lock"), fresh):
            path.write_text("x")
        old = time.time() - 31 * 86400
        for path in (note, dump, state):
            os.utime(path, (old, old))
        handoff.prune(self.home)
        self.assertEqual([path.exists() for path in (note, dump, state, state.with_suffix(".lock"), fresh)],
                         [True, False, False, False, True])

    def test_install_removes_files_that_left_the_repo(self):
        skills, personal = self.root / "skills", self.root / "shared/local"
        personal.mkdir(parents=True)
        install.update(self.home, install.plan(self.home, skills, personal))
        app = install.runtime(self.home)
        gone = [app / "codex/old.py", app / "scripts/old.py", skills / "oturum/old.md"]
        kept = [app / "hooks/state/secret-guard.log", self.home / "agents/mine.toml", skills / "other/SKILL.md"]
        for path in gone + kept:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x")
        agent = self.home / "agents/rules-old.toml"
        agent.write_text(install.AGENT_OWNER + "\n")
        install.update(self.home, install.plan(self.home, skills, personal))
        self.assertEqual([path for path in [*gone, agent] if path.exists()], [])
        self.assertEqual([path for path in kept if not path.exists()], [])

    def test_backups_keep_the_first_and_the_newest(self):
        base = self.root / "backups"
        for number in range(14):
            folder = base / f"install-{number:02}"
            folder.mkdir(parents=True)
            os.utime(folder, (1000 + number, 1000 + number))
        install.prune_backups(base)
        self.assertEqual(sorted(path.name for path in base.iterdir()),
                         ["install-00", *(f"install-{number:02}" for number in range(4, 14))])
        install.prune_backups(base)
        self.assertEqual(len(list(base.iterdir())), 11)

    def test_registered_python_stays_while_it_runs(self):
        python = self.root / "python"
        python.write_text("#!/bin/sh\n")
        python.chmod(0o700)
        settings = install.hook_settings(self.home, str(python))
        (self.home / "hooks.json").write_bytes(settings)
        self.assertEqual(install.interpreter(self.home), str(python))
        self.assertEqual(install.hook_settings(self.home, install.interpreter(self.home)), settings)
        python.unlink()
        with patch.object(install, "system_python", return_value="/usr/bin/python3"):
            self.assertEqual(install.interpreter(self.home), "/usr/bin/python3")

    def test_guidance_rejects_legacy_file_of_another_repo(self):
        personal = self.root / "repo" / "local"
        personal.mkdir(parents=True)
        legacy = "<!-- Generated by ai_agent_rules: /somewhere/else skills=adhd-tr. Do not edit. -->\nold\n"
        with self.assertRaises(ValueError):
            guidance.render(legacy, personal, "")
        mine = f"<!-- Generated by ai_agent_rules: {personal.parent} skills=adhd-tr. Do not edit. -->\nold\n"
        self.assertIn(guidance.START, guidance.render(mine, personal, ""))

    def test_guidance_skips_a_desktop_section_after_a_nested_code_block(self):
        repo = self.root / "nested-repo"
        (repo / "terms").mkdir(parents=True)
        (repo / "skills/adhd-tr").mkdir(parents=True)
        (repo / "codex").mkdir()
        (repo / "terms/override.md").write_text("", encoding="utf-8")
        (repo / "skills/adhd-tr/SKILL.md").write_text("skill\n", encoding="utf-8")
        (repo / "codex/rules.md").write_text("codex\n", encoding="utf-8")
        (repo / "AGENTS.md").write_text(
            "# R\n\n````\n```\n````\n\n### Soru kartı\n\nDESKTOP\n\n## Sonraki\n\nKALIR\n", encoding="utf-8")
        with patch.object(guidance, "ROOT", repo):
            text = guidance.render("", repo / "local", "")
        self.assertNotIn("DESKTOP", text)
        self.assertIn("KALIR", text)

    def test_codex_rules_leaves_codex_block_alone(self):
        target = self.home / "AGENTS.md"
        target.write_text(f"{guidance.START}\nrules\n{guidance.END}\n", encoding="utf-8")
        before = target.read_text(encoding="utf-8")
        self.assertEqual(codex_rules.file_state(str(target))[0], "codex")
        with patch.dict(os.environ, {"CODEX_HOME": str(self.home)}):
            self.assertEqual(codex_rules.install([]), 0)
            self.assertEqual(codex_rules.check([]), 0)
            self.assertEqual(codex_rules.refresh(), 0)
        self.assertEqual(target.read_text(encoding="utf-8"), before)

    def test_foreign_skill_copy_difference_is_listed(self):
        skills = self.root / "skills"
        (skills / "humanizer").mkdir(parents=True)
        (skills / "humanizer/SKILL.md").write_text("different\n", encoding="utf-8")
        self.assertEqual(install.foreign_skill_differences(skills, ("humanizer", "asd-ste100")), ["humanizer"])
        source = ROOT / "skills/humanizer"
        for item in source.rglob("*"):
            if item.is_file():
                target = skills / "humanizer" / item.relative_to(source)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(item.read_bytes())
        self.assertEqual(install.foreign_skill_differences(skills, ("humanizer",)), [])

    def test_codex_binary_falls_back_to_codex_home(self):
        binary = self.home / "packages/app-server-daemon/current/bin/codex"
        binary.parent.mkdir(parents=True)
        binary.write_text("#!/bin/sh\n", encoding="utf-8")
        with patch.dict(os.environ, {"CODEX_HOME": str(self.home)}), \
                patch.object(app_server.shutil, "which", return_value=None):
            self.assertEqual(app_server.codex_binary(), str(binary))
            self.assertEqual(app_server.AppServer().command[0], str(binary))
        with patch.dict(os.environ, {"CODEX_HOME": str(self.root / "none")}), \
                patch.object(app_server.shutil, "which", return_value=None):
            self.assertEqual(app_server.codex_binary(), "codex")


if __name__ == "__main__":
    unittest.main()
