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


if __name__ == "__main__":
    unittest.main()
