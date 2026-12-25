#!/usr/bin/env python3
"""Tests for scripts/hooks_settings.py, which adds the hook registrations to settings.json.

Each test runs the script on files in a temporary folder.

Run: python3 -m unittest discover -s scripts/tests -p 'test_*.py'
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hooks_settings.py")


class HooksSettingsTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="hooks-settings-test.")
        self.addCleanup(shutil.rmtree, self.dir)
        self.output = os.path.join(self.dir, "output.json")

    def write(self, name, data):
        path = os.path.join(self.dir, name)
        with open(path, "wb") as handle:
            handle.write(data if isinstance(data, bytes) else data.encode("utf-8"))
        return path

    def run_script(self, *args):
        done = subprocess.run([sys.executable, SCRIPT] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertNotIn("Traceback", done.stderr.decode("utf-8"))
        return done.returncode, done.stdout.decode("utf-8"), done.stderr.decode("utf-8")

    def merge(self, data, directory="~/.claude"):
        """Merge into the given settings text. Returns (exit code, stdout, stderr)."""
        path = self.write("input.json", data)
        return self.run_script("--input", path, "--output", self.output, "--current-dir", directory)

    def merged(self):
        with open(self.output, encoding="utf-8") as handle:
            return json.load(handle)

    def assert_refused(self, result, text):
        code, _, err = result
        self.assertEqual(code, 2, err)
        self.assertIn(text, err)
        self.assertFalse(os.path.exists(self.output), "an output file was written")


class MergeTest(HooksSettingsTest):
    def test_second_merge_changes_nothing(self):
        code, out, _ = self.merge("{}")
        self.assertEqual(code, 0)
        self.assertIn("result changed", out)
        with open(self.output, encoding="utf-8") as handle:
            code, out, _ = self.merge(handle.read())
        self.assertEqual(code, 0)
        self.assertIn("result unchanged", out)

    def test_hook_of_another_tool_stays(self):
        other = {"matcher": "Bash", "hooks": [{"type": "command", "command": "other.sh"}]}
        self.assertEqual(self.merge(json.dumps({"model": "opus", "hooks": {"Stop": [other]}}))[0], 0)
        self.assertEqual(self.merged()["model"], "opus")
        self.assertEqual(self.merged()["hooks"]["Stop"][0], other)

    def test_command_that_is_not_text_stays(self):
        other = {"hooks": [{"type": "command", "command": ["x"]}, {"type": "command", "command": {"a": 1}}]}
        code, _, err = self.merge(json.dumps({"hooks": {"Stop": [other]}}))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.merged()["hooks"]["Stop"][0], other)

    def test_folder_with_a_space_after_the_tilde_gives_a_command_that_runs(self):
        home = os.path.join(self.dir, "home")
        script = os.path.join(home, "x y", ".claude", "hooks", "session-end-mark.sh")
        os.makedirs(os.path.dirname(script))
        with open(script, "w") as handle:
            handle.write("#!/bin/sh\necho ran\n")
        os.chmod(script, 0o700)
        self.assertEqual(self.merge("{}", "~/x y/.claude")[0], 0)
        command = self.merged()["hooks"]["SessionEnd"][0]["hooks"][0]["command"]
        done = subprocess.run(["/bin/sh", "-c", command], env={"HOME": home, "PATH": "/usr/bin:/bin"},
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(done.stdout, b"ran\n", (command, done.stderr))

    def test_old_unquoted_command_after_the_tilde_is_replaced(self):
        old = {"hooks": [{"type": "command", "command": "~/x y/.claude/hooks/session-end-mark.sh", "timeout": 5}]}
        code, out, _ = self.merge(json.dumps({"hooks": {"SessionEnd": [old]}}), "~/x y/.claude")
        self.assertEqual(code, 0)
        self.assertIn("normalized SessionEnd session-end-mark.sh", out)
        self.assertEqual(len(self.merged()["hooks"]["SessionEnd"]), 1)

    def test_default_folder_is_written_without_quotes(self):
        self.merge("{}")
        command = self.merged()["hooks"]["SessionEnd"][0]["hooks"][0]["command"]
        self.assertEqual(command, "~/.claude/hooks/session-end-mark.sh")


class UnusableInputTest(HooksSettingsTest):
    """Exit code 2, a message and no output file."""

    def test_not_json(self):
        self.assert_refused(self.merge("{"), "not valid JSON")

    def test_not_utf8(self):
        self.assert_refused(self.merge(b"\xff{}"), "UTF-8")

    def test_folder_as_input(self):
        result = self.run_script("--input", self.dir, "--output", self.output, "--current-dir", "~/.claude")
        self.assert_refused(result, self.dir)

    def test_half_of_a_surrogate_pair(self):
        self.assert_refused(self.merge('{"a": "\\ud83d"}'), "surrogate")

    def test_number_that_json_cannot_hold(self):
        for number in ("1e400", "-1e400", "NaN"):
            self.assert_refused(self.merge('{"e": %s}' % number), "number")


class ComparePluginsTest(HooksSettingsTest):
    def compare(self, before, after):
        return self.run_script("--compare-plugins", self.write("before.json", before), self.write("after.json", after))[0]

    def test_keys_of_the_plugin_commands_do_not_count(self):
        after = {"a": 1, "enabledPlugins": {"usage@local-mods": True}}
        self.assertEqual(self.compare('{"a": 1}', json.dumps(after)), 0)
        self.assertEqual(self.compare('{"a": 1}', '{"a": 2}'), 1)

    def test_one_and_true_are_different(self):
        self.assertEqual(self.compare('{"n": 1}', '{"n": true}'), 1)
        self.assertEqual(self.compare('{"n": [{"m": 0}]}', '{"n": [{"m": false}]}'), 1)

    def test_same_number_in_another_form_is_not_a_difference(self):
        self.assertEqual(self.compare('{"n": 1.0, "b": true, "l": [1, 2]}', '{"l": [1, 2], "b": true, "n": 1}'), 0)

    def test_missing_key_and_extra_item_are_different(self):
        self.assertEqual(self.compare('{"n": null}', '{}'), 1)
        self.assertEqual(self.compare('{"l": [1]}', '{"l": [1, 1]}'), 1)

    def test_unusable_file(self):
        for data in (b"\xff{}", b"{", b"[]"):
            self.assertEqual(self.compare("{}", data), 2)
        code, _, err = self.run_script("--compare-plugins", self.dir, self.write("after.json", "{}"))
        self.assertEqual(code, 2, err)


if __name__ == "__main__":
    unittest.main()
