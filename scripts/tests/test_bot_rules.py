#!/usr/bin/env python3
"""Tests for scripts/bot_rules.py.

Each test copies the script and codex_rules.py to a temporary repo with a small
AGENTS.md, exports/bot.json and one skill.

Run: python3 -m unittest discover -s scripts/tests -p 'test_*.py'
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

AGENTS = """# Rules

## Ben

@local/ben.md

## Dil

Türkçe yaz.

```
## Not a section
```

## Terimler

@local/override.md

## Yanıt biçimi

Desktop only.
"""


class BotRulesTest(unittest.TestCase):
    def setUp(self):
        self.repo = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.repo, "scripts"))
        for name in ("bot_rules.py", "codex_rules.py"):
            shutil.copy(os.path.join(SCRIPTS, name), os.path.join(self.repo, "scripts", name))
        self.write("AGENTS.md", AGENTS)
        self.write("local/ben.md", "PERSONAL\n")
        self.write("local/override.md", "İngilizce yaz: breaking change\n")
        self.write("skills/demo/SKILL.md", "---\nname: demo\n---\nDemo skill.\n")
        self.config(["Dil", "Terimler"], ["demo"])

    def tearDown(self):
        shutil.rmtree(self.repo)

    def write(self, rel, text):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def config(self, sections, skills, edits=None):
        data = {"sections": sections, "skills": skills}
        if edits is not None:
            data["line_edits"] = edits
        self.write("exports/bot.json", json.dumps(data))

    def run_script(self, *args):
        return subprocess.run([sys.executable, os.path.join(self.repo, "scripts", "bot_rules.py"), *args],
                              capture_output=True, text=True)

    def test_print_has_only_the_listed_sections_in_order(self):
        out = self.run_script("--print").stdout
        self.assertIn("## Dil", out)
        self.assertIn("## Terimler", out)
        self.assertLess(out.index("## Dil"), out.index("## Terimler"))
        self.assertNotIn("Desktop only.", out)
        self.assertNotIn("PERSONAL", out)

    def test_print_keeps_a_heading_in_a_code_block_inside_its_section(self):
        out = self.run_script("--print").stdout
        self.assertIn("## Not a section", out)
        self.assertLess(out.index("## Dil"), out.index("## Not a section"))

    def test_print_replaces_import_lines(self):
        out = self.run_script("--print").stdout
        self.assertIn("breaking change", out)
        self.assertNotIn("@local/override.md", out)

    def test_check_fails_for_a_missing_section(self):
        self.config(["Dil", "Saat"], ["demo"])
        result = self.run_script("--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Saat", result.stdout)

    def test_check_fails_for_a_missing_skill(self):
        self.config(["Dil"], ["nope"])
        result = self.run_script("--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("nope", result.stdout)

    def test_check_passes(self):
        result = self.run_script("--check")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_line_edits_replace_and_delete_lines(self):
        self.config(["Dil", "Terimler"], ["demo"], [
            {"section": "Dil", "old": "Türkçe yaz.", "new": "Sorunun dilinde yaz."},
            {"section": "Terimler", "old": "@local/override.md", "new": None},
        ])
        out = self.run_script("--print").stdout
        self.assertIn("Sorunun dilinde yaz.", out)
        self.assertNotIn("Türkçe yaz.", out)
        self.assertNotIn("breaking change", out)
        self.assertNotIn("\n\n\n", out)
        self.assertEqual(self.run_script("--check").returncode, 0)

    def test_check_fails_when_an_edit_line_is_missing(self):
        self.config(["Dil"], ["demo"], [{"section": "Dil", "old": "No such line.", "new": None}])
        result = self.run_script("--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("No such line.", result.stdout)

    def test_check_fails_for_an_edit_in_a_section_that_is_not_exported(self):
        self.config(["Dil"], ["demo"], [{"section": "Terimler", "old": "@local/override.md", "new": None}])
        result = self.run_script("--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Terimler", result.stdout)

    def test_manifest_hashes_match_the_text_and_files(self):
        printed = self.run_script("--print").stdout
        data = json.loads(self.run_script("--manifest").stdout)
        self.assertEqual(data["rules_sha256"], hashlib.sha256(printed.encode("utf-8")).hexdigest())
        files = data["skills"][0]["files"]
        self.assertEqual([f["path"] for f in files], ["skills/demo/SKILL.md"])
        with open(os.path.join(self.repo, "skills/demo/SKILL.md"), "rb") as handle:
            self.assertEqual(files[0]["sha256"], hashlib.sha256(handle.read()).hexdigest())

    def git(self, *args):
        subprocess.run(["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@example.com",
                        "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)

    def commit_all(self):
        self.write(".gitignore", "local/\ngenerated/\n.DS_Store\n__pycache__/\n")
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("commit", "-qm", "x")

    def manifest(self):
        result = self.run_script("--manifest")
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def assert_check_fails(self, text):
        result = self.run_script("--check")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(text, result.stdout)
        self.assertEqual(self.run_script("--print").returncode, 1)

    def test_a_shorter_fence_inside_a_code_block_does_not_leak_the_next_section(self):
        self.write("AGENTS.md", "# R\n\n## Dil\n\n````\n```\n````\n\n## Ben\n\nPERSONAL\n")
        self.config(["Dil"], ["demo"])
        self.assertNotIn("PERSONAL", self.run_script("--print").stdout)

    def test_an_import_line_in_a_nested_code_block_stays(self):
        self.write("AGENTS.md", "# R\n\n## Dil\n\n````\n```\n@local/ben.md\n\n\n```\n````\n")
        self.config(["Dil"], ["demo"])
        self.assertIn("````\n```\n@local/ben.md\n\n\n```\n````\n", self.run_script("--print").stdout)

    def test_check_fails_for_two_edits_of_the_same_line(self):
        self.config(["Dil"], ["demo"], [{"section": "Dil", "old": "Türkçe yaz.", "new": None},
                                        {"section": "Dil", "old": "Türkçe yaz.", "new": "B"}])
        self.assert_check_fails("Türkçe yaz.")

    def test_check_fails_when_new_is_not_a_line_or_null(self):
        for new in (["B"], 1, False):
            with self.subTest(new=new):
                self.config(["Dil"], ["demo"], [{"section": "Dil", "old": "Türkçe yaz.", "new": new}])
                self.assert_check_fails("\"new\"")

    def test_check_fails_when_the_new_key_is_missing_or_misspelled(self):
        for edit in ({}, {"nwe": "B"}, {"new": "B", "nwe": "B"}):
            with self.subTest(edit=edit):
                self.config(["Dil"], ["demo"], [dict(edit, section="Dil", old="Türkçe yaz.")])
                self.assert_check_fails("nwe" if "nwe" in edit else "\"new\"")

    def test_check_fails_for_a_section_or_skill_that_is_listed_twice(self):
        self.config(["Dil", "Dil"], ["demo"])
        self.assert_check_fails("Dil")
        self.config(["Dil"], ["demo", "demo"])
        self.assert_check_fails("demo")

    def test_manifest_is_dirty_after_a_change_in_the_scripts(self):
        for name in ("bot_rules.py", "codex_rules.py"):
            with self.subTest(name=name):
                shutil.rmtree(os.path.join(self.repo, ".git"), ignore_errors=True)
                self.commit_all()
                self.assertIs(self.manifest()["dirty"], False)
                with open(os.path.join(self.repo, "scripts", name), "a", encoding="utf-8") as handle:
                    handle.write("# changed\n")
                self.assertIs(self.manifest()["dirty"], True)

    def test_manifest_names_the_imported_files_that_git_does_not_track(self):
        self.write("local/override.md", "A\n@nested.md\n")
        self.write("local/nested.md", "nested v1\n")
        self.write("rules/tracked.md", "tracked\n")
        self.write("AGENTS.md", AGENTS.replace("Türkçe yaz.", "@rules/tracked.md"))
        self.commit_all()
        before = self.manifest()["untracked_imports"]
        self.assertEqual([entry["path"] for entry in before], ["local/nested.md", "local/override.md"])
        self.write("local/nested.md", "nested v2\n")
        after = self.manifest()["untracked_imports"]
        self.assertEqual(before[1], after[1])
        self.assertNotEqual(before[0]["sha256"], after[0]["sha256"])

    def test_manifest_is_dirty_after_a_change_in_a_tracked_import(self):
        self.write("rules/tracked.md", "tracked\n")
        self.write("AGENTS.md", AGENTS.replace("Türkçe yaz.", "@rules/tracked.md"))
        self.commit_all()
        self.assertIs(self.manifest()["dirty"], False)
        self.write("rules/tracked.md", "changed\n")
        self.assertIs(self.manifest()["dirty"], True)

    def test_manifest_has_no_import_list_when_git_tracks_all_of_the_text(self):
        self.config(["Dil"], ["demo"])
        self.commit_all()
        self.assertNotIn("untracked_imports", self.manifest())

    def test_manifest_skips_skill_files_that_git_ignores(self):
        self.commit_all()
        self.write("skills/demo/.DS_Store", "junk\n")
        self.write("skills/demo/yeni-ölçüt.md", "new file, not committed\n")
        data = self.manifest()
        self.assertEqual([f["path"] for f in data["skills"][0]["files"]],
                         ["skills/demo/SKILL.md", "skills/demo/yeni-ölçüt.md"])
        self.assertIs(data["dirty"], True)

    def test_manifest_skips_a_deleted_skill_file(self):
        self.write("skills/demo/old.md", "old\n")
        self.commit_all()
        os.remove(os.path.join(self.repo, "skills/demo/old.md"))
        data = self.manifest()
        self.assertEqual([f["path"] for f in data["skills"][0]["files"]], ["skills/demo/SKILL.md"])
        self.assertIs(data["dirty"], True)

    def test_manifest_without_git_skips_finder_files(self):
        self.write("skills/demo/.DS_Store", "junk\n")
        data = self.manifest()
        self.assertIsNone(data["commit"])
        self.assertEqual([f["path"] for f in data["skills"][0]["files"]], ["skills/demo/SKILL.md"])


if __name__ == "__main__":
    unittest.main()
