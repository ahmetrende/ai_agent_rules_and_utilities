"""Tests of scripts/prune_backups.py with a throwaway config folder."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "prune_backups.py")


class PruneBackupsTest(unittest.TestCase):
    def setUp(self):
        self.work = os.path.realpath(tempfile.mkdtemp(prefix="prune."))
        self.addCleanup(shutil.rmtree, self.work, True)
        self.config = os.path.join(self.work, "config")
        os.makedirs(os.path.join(self.config, "hooks", "tests"))

    def add(self, name, folder=True):
        path = os.path.join(self.config, name)
        os.makedirs(path if folder else os.path.dirname(path), exist_ok=True)
        with open(os.path.join(path, "file") if folder else path, "w") as handle:
            handle.write("x" * 100)
        return path

    def run_script(self, *args):
        env = dict(os.environ, CLAUDE_CONFIG_DIR=self.config, HOME=self.work)
        done = subprocess.run([sys.executable, "-B", SCRIPT] + list(args), env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return done.returncode, done.stdout.decode()

    def left(self, paths):
        return [os.path.basename(path) for path in paths if os.path.lexists(path)]

    def test_without_delete_nothing_changes(self):
        paths = [self.add("settings.json.bak-2026120%d" % day, folder=False) for day in range(1, 5)]
        code, out = self.run_script("1")
        self.assertEqual(code, 0, out)
        self.assertIn("settings.json.bak-20261201", out)
        self.assertIn("Nothing was deleted", out)
        self.assertEqual(len(self.left(paths)), 4)

    def test_each_kind_keeps_its_newest_backups(self):
        kinds = {
            "rules": [self.add("backups/ai_agent_rules-2026120%d-101010-aB1c" % day) for day in (3, 1, 2)],
            "settings": [self.add("settings.json.bak-" + stamp, folder=False)
                         for stamp in ("20261202T090000", "20261202", "20261201")],
            "mods": [self.add("backup-local-mods-2026120%dT101010" % day) for day in (3, 1, 2)],
            "subagents": [self.add("backup-subagent-" + stamp) for stamp in ("20261203T101010-77", "20261201T101010", "20261202T101010")],
            "one hook": [self.add("hooks/usage-limit.sh.bak-2026120%d" % day, folder=False) for day in (3, 1, 2)],
            "one test": [self.add("hooks/tests/run-tests.sh.bak-2026120%d" % day, folder=False) for day in (3, 1, 2)],
        }
        code, out = self.run_script("2", "--delete")
        self.assertEqual(code, 0, out)
        for kind, paths in kinds.items():
            left = self.left(paths)
            self.assertEqual(len(left), 2, (kind, left))
            self.assertIn(os.path.basename(paths[0]), left)
        self.assertNotIn("settings.json.bak-20261201", self.left(kinds["settings"]))

    def test_other_files_stay(self):
        paths = [self.add(name, folder=False) for name in (
            "settings.json", "settings.json.bak", "settings.json.bak-old", "backups/.claude.json.backup.1700000000000",
            "backups/.ai_agent_rules-installed", "hooks/usage-limit.conf.bak-20261201",
            "hooks/secret-guard.local.json.bak-20261201", "hooks/usage-limit.sh")]
        paths += [self.add(name) for name in ("backup-mine", "backups/other-20261201-101010-abcd", "hooks/state")]
        outside = self.add("../outside")
        link = os.path.join(self.config, "backup-local-mods-20261201T101010")
        os.symlink(outside, link)
        code, out = self.run_script("0", "--delete")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.left(paths + [link, outside]), [os.path.basename(path) for path in paths + [link, outside]])
        self.assertTrue(os.path.exists(os.path.join(outside, "file")))

    def test_staging_folders_go_when_they_are_a_day_old(self):
        old = [self.add(name) for name in (".staging-local-mods-20261201T101010", ".staging-subagents-20261201T101010-5",
                                           "hooks/.staging-20261201T101010")]
        for path in old:
            os.utime(path, (time.time() - 90000,) * 2)
        new = self.add(".staging-local-mods-20261202T101010")
        code, out = self.run_script("--delete")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.left(old + [new]), [os.path.basename(new)])

    def test_wrong_arguments(self):
        for args in (("-1",), ("x",), ("1", "2"), ("--remove",)):
            self.assertEqual(self.run_script(*args)[0], 2, args)


if __name__ == "__main__":
    unittest.main()
