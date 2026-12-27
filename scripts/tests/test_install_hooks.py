"""Tests of scripts/install_hooks.sh with a throwaway HOME, a fake claude CLI and stub test suites.

The stub suites print the expected counts, so a test takes seconds, not minutes. Each stub writes
"start <label>" and "end <label>" to suites.log. The fake claude writes its arguments to claude.log.
"""
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
IGNORE = shutil.ignore_patterns("__pycache__", "node_modules")

SH_STUB = r'''#!/usr/bin/env bash
case "$2" in fallback-*) n=%(fallback)s ;; *) n=%(normal)s ;; esac
echo "start $2" >> "%(log)s"
sleep 1
echo "end $2" >> "%(log)s"
if [ -f "%(fail)s/$2" ]; then rm "%(fail)s/$2"; echo "$2: 0 pass, 1 fail"; exit 1; fi
[ -f "$1/context-pressure.sh" ] || exit 9
echo "$2: $n pass, 0 fail"
'''
PY_STUB = r'''import os, sys, time
label = sys.argv[2]
with open("%(log)s", "a") as handle: handle.write("start " + label + "\n")
time.sleep(1)
with open("%(log)s", "a") as handle: handle.write("end " + label + "\n")
if os.path.exists("%(fail)s/" + label):
    print(label + ": 0 pass, 1 fail")
    sys.exit(1)
print(label + ": %(normal)s pass, 0 fail")
'''
# "plugin install X" adds X to the list, so the next list call shows it.
FAKE_CLAUDE = r'''#!/usr/bin/env bash
echo "$*" >> "%(log)s"
case "$*" in
  --version) echo "2.9.9 (Claude Code)" ;;
  *"plugin marketplace list --json") echo '[{"name":"local-mods","source":"directory","path":"%(mods)s"}]' ;;
  *"plugin list --json") jq -s '[.[] | {id: ., scope: "user", enabled: true}]' "%(plugins)s" ;;
  *"plugin install "*) echo "$*" | sed 's/.*plugin install \([^ ]*\).*/"\1"/' >> "%(plugins)s" ;;
  *) echo "unexpected: $*" >&2; exit 1 ;;
esac
'''


class InstallHooksTest(unittest.TestCase):
    def setUp(self):
        self.work = os.path.realpath(tempfile.mkdtemp(prefix="install-hooks-test."))
        self.addCleanup(shutil.rmtree, self.work, True)
        self.home = os.path.join(self.work, "home")
        self.config = os.path.join(self.home, ".claude")
        self.repo = os.path.join(self.work, "repo")
        self.fail_dir = os.path.join(self.work, "fail")
        self.suites = os.path.join(self.work, "suites.log")
        self.claude_log = os.path.join(self.work, "claude.log")
        self.plugins = os.path.join(self.work, "plugins")
        self.settings = os.path.join(self.config, "settings.json")
        self.rules = os.path.join(self.config, "hooks", "secret-guard.local.json")
        os.makedirs(self.config)
        os.makedirs(self.fail_dir)
        for name in ("hooks", "local-mods", "scripts"):
            shutil.copytree(os.path.join(REPO, name), os.path.join(self.repo, name), ignore=IGNORE)
        self.script = os.path.join(self.repo, "scripts", "install_hooks.sh")
        expect = dict(re.findall(r"^(EXPECT_\w+)=(\d+)", self.read(self.script), re.M))
        for name, stub, key in (("run-tests.sh", SH_STUB, "EXPECT_A"), ("run-ul-tests.sh", SH_STUB, "EXPECT_B"),
                                ("run-sg-tests.py", PY_STUB, "EXPECT_SG"), ("run-rw-tests.py", PY_STUB, "EXPECT_RW")):
            self.write(os.path.join(self.repo, "hooks", "tests", name),
                       stub % {"normal": expect[key], "fallback": expect.get(key + "_FALLBACK"),
                               "log": self.suites, "fail": self.fail_dir})
        mods = os.path.join(self.config, "local-mods")
        self.write(os.path.join(self.work, "claude"),
                   FAKE_CLAUDE % {"log": self.claude_log, "mods": mods, "plugins": self.plugins}, 0o755)
        self.write(self.plugins, '"usage@local-mods"\n"oturum@local-mods"\n"secret-mask@local-mods"\n"clear-flow@local-mods"\n')
        # The mods are installed already: their own tests need a real claude CLI.
        shutil.copytree(os.path.join(self.repo, "local-mods"), mods)
        for folder, _, names in os.walk(mods):
            os.chmod(folder, 0o755)
            for name in names:
                os.chmod(os.path.join(folder, name), 0o644)

    def write(self, path, text, mode=0o644):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(path, mode)

    def read(self, path):
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def mode(self, path):
        return stat.S_IMODE(os.stat(path).st_mode)

    def run_script(self, *args):
        env = dict(os.environ, HOME=self.home, CLAUDE_BIN=os.path.join(self.work, "claude"))
        env.pop("CLAUDE_CONFIG_DIR", None)
        done = subprocess.run([self.script] + list(args), env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return done.returncode, done.stdout.decode()

    def install(self):
        code, out = self.run_script()
        self.assertEqual(code, 0, out)
        return out

    def claude_calls(self):
        calls = self.read(self.claude_log).splitlines()
        os.remove(self.claude_log)
        return calls

    def test_first_install_runs_the_suites_at_the_same_time(self):
        out = self.install()
        events = self.read(self.suites).splitlines()
        started = [line[6:] for line in events if line.startswith("start ")]
        for label in ("normal-A", "normal-B", "normal-SG", "normal-RW", "fallback-A", "fallback-B"):
            self.assertEqual(started.count(label), 1, events)
            self.assertRegex(out, r"  %s: (\d+)/\1 pass" % label)
        running = most = 0
        for line in events:
            running += 1 if line.startswith("start ") else -1
            most = max(most, running)
        self.assertGreater(most, 1, events)
        self.assertLessEqual(most, 4, events)
        self.assertEqual(self.mode(self.settings), 0o600)
        self.assertEqual([name for name in os.listdir(os.path.join(self.config, "hooks")) if "staging" in name], [])

    def test_a_suite_that_fails_next_to_others_gets_one_run_alone(self):
        self.write(os.path.join(self.fail_dir, "normal-B"), "")  # the stub removes it: the second run passes
        out = self.install()
        events = self.read(self.suites).splitlines()
        self.assertEqual(events.count("start normal-B"), 2)
        self.assertEqual(events[-2:], ["start normal-B", "end normal-B"])
        self.assertIn("again, alone", out)

    def test_a_suite_that_fails_alone_too_stops_the_install(self):
        self.write(os.path.join(self.fail_dir, "normal-SG"), "")  # the Python stub fails every time
        code, out = self.run_script()
        self.assertEqual(code, 1, out)
        self.assertIn("a test run failed", out)
        self.assertFalse(os.path.exists(os.path.join(self.config, "hooks", "context-pressure.sh")))
        self.assertFalse(os.path.exists(self.settings))

    def test_a_run_without_changes_starts_claude_four_times(self):
        self.install()
        self.claude_calls()
        self.assertIn("Nothing changed.", self.install())
        calls = self.claude_calls()
        # The version, the --settings probe, the marketplace list and the plugin list.
        self.assertEqual(len(calls), 4, calls)

    def test_the_lists_are_read_again_after_a_plugin_command(self):
        self.write(self.plugins, '"usage@local-mods"\n"secret-mask@local-mods"\n"clear-flow@local-mods"\n')
        out = self.install()
        self.assertIn("installed   plugin oturum@local-mods", out)
        calls = self.claude_calls()
        install = [index for index, call in enumerate(calls) if "plugin install" in call]
        self.assertEqual(len(install), 1, calls)
        self.assertTrue(any(call.endswith("plugin list --json") for call in calls[install[0]:]), calls)

    def test_the_local_rule_file_gets_mode_600(self):
        self.install()
        self.write(self.rules, json.dumps({}), 0o644)
        code, out = self.run_script("--check")
        self.assertEqual(code, 1, out)
        self.assertIn("mode 644 (want 600)  hooks/secret-guard.local.json", out)
        self.assertIn("mode fixed  hooks/secret-guard.local.json (644 -> 600)", self.install())
        self.assertEqual(self.mode(self.rules), 0o600)


if __name__ == "__main__":
    unittest.main()
