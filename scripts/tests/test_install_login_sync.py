"""Tests of scripts/install_login_sync.sh with a fake launchctl and a temporary home folder."""
import json
import os
import plistlib
import subprocess
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
SCRIPT = os.path.join(REPO, "scripts", "install_login_sync.sh")
LAUNCHCTL = """#!/usr/bin/env bash
echo "$*" >> "$HOME/launchctl.log"
case "$1" in
  print) [[ -f "$HOME/running" ]] ;;
  bootstrap) touch "$HOME/running" ;;
  bootout) rm -f "$HOME/running" ;;
esac
"""


@unittest.skipUnless(os.path.exists("/usr/bin/python3"), "the service uses /usr/bin/python3")
class InstallLoginSync(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name
        self.bin = os.path.join(tmp.name, "bin")
        os.makedirs(self.bin)
        self.tool("launchctl", LAUNCHCTL)
        self.tool("uname", "#!/usr/bin/env bash\necho Darwin\n")
        for org in ("org-a", "org-b"):
            folder = os.path.join(self.home, "Library/Application Support/Claude/claude-code-sessions/acc", org)
            os.makedirs(folder)
            with open(os.path.join(folder, "local_1.json"), "w") as f:
                f.write("{}")
        self.base = os.path.join(self.home, ".claude", "login-sync")
        self.plist = os.path.join(self.home, "Library/LaunchAgents/local.claude-login-sync.plist")

    def tool(self, name, text):
        path = os.path.join(self.bin, name)
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, 0o755)

    def run_it(self, *args):
        env = {"HOME": self.home, "PATH": self.bin + ":/usr/bin:/bin", "TMPDIR": self.home}
        return subprocess.run(["/bin/bash", SCRIPT, *args], env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, universal_newlines=True)

    def test_install_check_off(self):
        self.assertIn("not installed", self.run_it("--check").stdout)
        done = self.run_it()
        self.assertEqual(done.returncode, 0, done.stdout)
        with open(os.path.join(self.base, "config.json")) as f:
            self.assertEqual(json.load(f)["orgs"], ["org-a", "org-b"])
        with open(self.plist, "rb") as f:
            args = plistlib.load(f)["ProgramArguments"]
        self.assertEqual(args[1:], [os.path.join(self.base, "login_sync.py"), "run", "--home", self.base])
        self.assertTrue(os.path.exists(os.path.join(self.home, "running")))
        self.assertEqual(self.run_it("--check").returncode, 0)
        self.assertEqual(self.run_it("restore").returncode, 1)
        with open(os.path.join(self.base, "login_sync.py"), "a") as f:
            f.write("# old\n")
        self.assertEqual(self.run_it("--check").returncode, 1)
        self.assertEqual(self.run_it().returncode, 0)
        self.assertEqual(self.run_it("--check").returncode, 0)
        self.assertEqual(self.run_it("off").returncode, 0)
        self.assertFalse(os.path.exists(self.plist))
        self.assertTrue(os.path.exists(os.path.join(self.base, "config.json")))
        self.assertEqual(self.run_it("restore").returncode, 0)

    def test_plan_leaves_nothing_behind(self):
        done = self.run_it("plan")
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertFalse(os.path.exists(self.base))
        self.assertFalse(os.path.exists(self.plist))

    def test_other_systems_and_bad_arguments_stop(self):
        self.assertEqual(self.run_it("what").returncode, 2)
        self.assertEqual(self.run_it("plan", "more").returncode, 2)
        self.tool("uname", "#!/usr/bin/env bash\necho Linux\n")
        self.assertEqual(self.run_it().returncode, 1)
        self.assertEqual(self.run_it("--check").returncode, 0)


if __name__ == "__main__":
    unittest.main()
