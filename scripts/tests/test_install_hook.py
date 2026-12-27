"""Tests of scripts/install_hook.py: the term-profile SessionStart hook in settings.json."""
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(SCRIPTS, "install_hook.py")
COMMAND = "python3 '/repo/scripts/term_profile.py' --max-age-days 7 --quiet"
OLD = "python3 '/old/scripts/term_profile.py' --max-age-days 7 --quiet"
OTHER = {"hooks": [{"type": "command", "command": "other"}]}


def group(command):
    return {"hooks": [{"type": "command", "command": command, "async": True}]}


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.work = os.path.realpath(tempfile.mkdtemp(prefix="install-hook."))
        self.addCleanup(shutil.rmtree, self.work, True)
        self.path = os.path.join(self.work, "settings.json")

    def write(self, value, **options):
        text = value if isinstance(value, str) else json.dumps(value, **options)
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def read(self):
        with open(self.path, encoding="utf-8") as handle:
            return handle.read()

    def run_script(self, *args):
        done = subprocess.run([sys.executable, "-B", SCRIPT] + list(args) + [self.path, COMMAND],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return done.returncode, done.stdout.decode().strip(), done.stderr.decode()

    def start_groups(self):
        return json.loads(self.read())["hooks"]["SessionStart"]


class InstallHookTest(SettingsTest):
    def test_missing_file_is_created_for_the_user_only(self):
        self.assertEqual(self.run_script("--check")[:2], (1, "missing"))
        self.assertEqual(self.run_script()[:2], (0, "changed"))
        self.assertEqual(self.start_groups(), [group(COMMAND)])
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertEqual(self.run_script("--check")[:2], (0, "ok"))

    def test_mode_and_other_hooks_stay(self):
        self.write({"model": "x", "hooks": {"SessionStart": [OTHER], "Stop": [OTHER]}})
        os.chmod(self.path, 0o640)
        self.assertEqual(self.run_script()[:2], (0, "changed"))
        self.assertEqual(self.start_groups(), [OTHER, group(COMMAND)])
        self.assertEqual(json.loads(self.read())["hooks"]["Stop"], [OTHER])
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o640)

    def test_old_copy_is_replaced(self):
        self.write({"hooks": {"SessionStart": [group(OLD), OTHER]}})
        self.assertEqual(self.run_script("--check")[:2], (1, "outdated"))
        self.assertEqual(self.run_script()[:2], (0, "changed"))
        self.assertEqual(self.start_groups(), [OTHER, group(COMMAND)])

    def test_another_text_form_of_the_same_settings_is_not_written_again(self):
        self.write({"a": 1, "hooks": {"SessionStart": [group(COMMAND)]}}, indent=4)
        before = self.read()
        self.assertEqual(self.run_script()[:2], (0, "unchanged"))
        self.assertEqual(self.read(), before)

    def test_symlink_stops(self):
        real = os.path.join(self.work, "real.json")
        with open(real, "w", encoding="utf-8") as handle:
            handle.write("{}")
        os.symlink(real, self.path)
        code, _, err = self.run_script()
        self.assertEqual(code, 2)
        self.assertIn("symlink", err)
        with open(real, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "{}")

    def test_unusable_files_stop_without_a_traceback(self):
        for text in ("{", "[]", '{"hooks": []}', '{"hooks": {"SessionStart": {}}}', '{"a": 1e400}', '{"a": "\\ud800"}'):
            self.write(text)
            code, _, err = self.run_script()
            self.assertEqual(code, 2, text)
            self.assertNotIn("Traceback", err)
            self.assertEqual(self.read(), text)

    def test_entries_of_an_unknown_form_stay(self):
        odd = ["text", {"hooks": "text"}, {"hooks": ["text", {"command": 5}]}, {"matcher": "x"}]
        self.write({"hooks": {"SessionStart": odd}})
        code, out, err = self.run_script()
        self.assertEqual((code, out), (0, "changed"), err)
        self.assertEqual(self.start_groups(), odd + [group(COMMAND)])


class ConcurrentWriteTest(SettingsTest):
    """Another program writes settings.json between the read and the replace."""

    def setUp(self):
        super().setUp()
        with mock.patch.object(sys, "path", [SCRIPTS] + sys.path), mock.patch.object(sys, "dont_write_bytecode", True):
            spec = importlib.util.spec_from_file_location("install_hook_under_test", SCRIPT)
            self.module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.module)

    def install_while(self, writes):
        """Run the install. Each value in writes is written to settings.json right after one read."""
        read_settings = self.module.read_settings

        def read_then_write(path):
            result = read_settings(path)
            if writes:
                self.write(writes.pop(0))
            return result

        with mock.patch.object(self.module, "read_settings", read_then_write):
            return self.module.install(self.path, COMMAND)

    def test_a_change_during_the_merge_is_kept(self):
        self.write({"model": "old"})
        self.assertEqual(self.install_while([{"model": "new"}]), "changed")
        self.assertEqual(json.loads(self.read())["model"], "new")
        self.assertEqual(self.start_groups(), [group(COMMAND)])
        self.assertEqual(os.listdir(self.work), ["settings.json"])

    def test_a_file_that_keeps_changing_stops_the_install(self):
        self.write({"n": 0})
        with self.assertRaises(ValueError):
            self.install_while([{"n": 1}, {"n": 2}, {"n": 3}])
        self.assertEqual(json.loads(self.read()), {"n": 3})
        self.assertEqual(os.listdir(self.work), ["settings.json"])


if __name__ == "__main__":
    unittest.main()
