"""Tests of scripts/install_uzun_gorev.sh with a throwaway HOME. No service is installed.

The script needs Linux. A fake `uname` on PATH lets the same tests run on macOS.
"""
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.work = os.path.realpath(tempfile.mkdtemp(prefix="uzun-gorev-install."))
        self.addCleanup(shutil.rmtree, self.work, True)
        self.home = os.path.join(self.work, "home")
        self.repo = os.path.join(self.work, "repo")
        self.bin = os.path.join(self.work, "bin")
        for folder in (self.home, self.bin, os.path.join(self.repo, "scripts"), os.path.join(self.repo, "hooks")):
            os.makedirs(folder)
        shutil.copytree(os.path.join(REPO, "uzun_gorev"), os.path.join(self.repo, "uzun_gorev"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("scripts/install_uzun_gorev.sh", "hooks/handoff-dump.py"):
            shutil.copy2(os.path.join(REPO, name), os.path.join(self.repo, name))
        self.base = os.path.join(self.home, ".local", "share", "uzun-gorev")
        self.current = os.path.join(self.base, "current")
        self.command = os.path.join(self.home, ".local", "bin", "uzun-gorev")
        self.system("Linux")

    def system(self, name):
        path = os.path.join(self.bin, "uname")
        with open(path, "w") as handle:
            handle.write("#!/bin/sh\necho %s\n" % name)
        os.chmod(path, 0o755)

    def run_script(self, *args):
        env = dict(os.environ, HOME=self.home, PATH=self.bin + os.pathsep + os.environ["PATH"])
        env.pop("UZUN_GOREV", None)
        done = subprocess.run([os.path.join(self.repo, "scripts", "install_uzun_gorev.sh")] + list(args), env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return done.returncode, done.stdout.decode()

    def install(self):
        code, out = self.run_script("--no-service")
        self.assertEqual(code, 0, out)
        return out

    def change_a_file(self, text):
        with open(os.path.join(self.repo, "uzun_gorev", "limits.py"), "a") as handle:
            handle.write("# %s\n" % text)

    def versions(self):
        return sorted(name for name in os.listdir(self.base) if re.match(r"[0-9a-f]{12}$", name))

    def test_install(self):
        self.install()
        version = os.readlink(self.current)
        self.assertEqual(self.versions(), [version])
        self.assertTrue(os.path.isfile(os.path.join(self.current, "handoff-dump.py")))
        self.assertFalse(os.path.exists(os.path.join(self.current, "uzun_gorev", "tests")))
        env = dict(os.environ, HOME=self.home)
        out = subprocess.run([self.command, "surum"], env=env, check=True, stdout=subprocess.PIPE).stdout.decode()
        self.assertEqual(out.strip(), version)

    def test_second_install_changes_nothing(self):
        self.install()
        before = os.stat(os.path.join(self.current, "uzun_gorev", "cli.py")).st_mtime_ns
        self.assertIn("değişmedi", self.install())
        self.assertEqual(os.stat(os.path.join(self.current, "uzun_gorev", "cli.py")).st_mtime_ns, before)
        self.assertEqual(len(self.versions()), 1)

    def test_a_changed_file_gives_a_new_version_and_old_ones_stay(self):
        self.install()
        first = os.readlink(self.current)
        self.change_a_file("bir")
        self.assertNotIn("değişmedi", self.install())
        second = os.readlink(self.current)
        self.assertNotEqual(first, second)
        self.assertEqual(self.versions(), sorted([first, second]))

    def test_only_three_versions_stay_and_the_current_one_is_never_removed(self):
        seen = []
        for number in range(5):
            self.change_a_file(str(number))
            self.install()
            seen.append(os.readlink(self.current))
            time.sleep(0.02)
        self.assertEqual(self.versions(), sorted(seen[-3:]))
        # Back to an older text: its version is the newest one again.
        path = os.path.join(self.repo, "uzun_gorev", "limits.py")
        with open(path) as handle:
            lines = handle.readlines()
        with open(path, "w") as handle:
            handle.writelines(lines[:-2])
        self.install()
        self.assertEqual(os.readlink(self.current), seen[2])
        self.assertIn(seen[2], self.versions())

    def test_a_damaged_version_is_written_again(self):
        self.install()
        path = os.path.join(self.current, "uzun_gorev", "cli.py")
        with open(path, "w") as handle:
            handle.write("bozuk")
        self.assertEqual(self.run_script("--check", "--no-service")[0], 1)
        self.install()
        self.assertEqual(self.run_script("--check", "--no-service")[0], 0)

    def test_check(self):
        code, out = self.run_script("--check")
        self.assertEqual(code, 0)
        self.assertIn("kurulu değil", out)
        self.assertFalse(os.path.exists(self.base))
        self.install()
        self.assertEqual(self.run_script("--check", "--no-service")[0], 0)
        self.change_a_file("iki")
        code, out = self.run_script("--check", "--no-service")
        self.assertEqual(code, 1)
        self.assertIn(os.readlink(self.current), out)

    def test_check_names_a_missing_command_link(self):
        self.install()
        os.remove(self.command)
        code, out = self.run_script("--check", "--no-service")
        self.assertEqual(code, 1)
        self.assertIn(self.command, out)

    def test_a_foreign_file_at_the_command_path_is_kept(self):
        os.makedirs(os.path.dirname(self.command))
        with open(self.command, "w") as handle:
            handle.write("benim")
        code, out = self.run_script("--no-service")
        self.assertEqual(code, 1)
        self.assertIn(self.command, out)
        with open(self.command) as handle:
            self.assertEqual(handle.read(), "benim")

    def test_other_systems_are_refused(self):
        self.system("Darwin")
        code, out = self.run_script("--no-service")
        self.assertEqual(code, 1)
        self.assertIn("Linux", out)
        self.assertFalse(os.path.exists(self.base))
        code, out = self.run_script("--check")
        self.assertEqual(code, 0)
        self.assertIn("kurulu değil", out)

    def test_wrong_argument(self):
        self.assertEqual(self.run_script("--baska")[0], 2)

    def test_service_file(self):
        self.install()
        path = os.path.join(self.base, "uzun-gorev.service")
        with open(path) as handle:
            text = handle.read()
        self.assertNotIn("@", text)
        self.assertIn("\nEnvironment=PATH=%s/.local/bin:" % self.home, text)
        self.assertIn("ExecStart=/usr/bin/python3 %s/uzun_gorev/uzun-gorev yurut\n" % self.current, text)
        if shutil.which("systemd-analyze"):
            done = subprocess.run(["systemd-analyze", "verify", path], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertEqual(done.returncode, 0, done.stdout.decode())


if __name__ == "__main__":
    unittest.main()
