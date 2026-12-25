#!/usr/bin/env python3
"""Tests for hooks/rule_check.py, the answer format checker.

The format itself is tested by the good and bad answers in rule_cases.json
(rule_check.py --selftest). These tests cover the rest: the self test finds a broken
check, and the commands --check, --selftest and --live report what they could not do.

Run: python3 -m unittest discover -s scripts/tests -p 'test_*.py'
"""

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

TESTS = os.path.dirname(os.path.abspath(__file__))
CHECKER = os.path.join(TESTS, "..", "..", "hooks", "rule_check.py")
CASES = os.path.join(TESTS, "rule_cases.json")
RULE = "━" * 30
GOOD = RULE + "\nSonuç.\n\nSenden: bir şey beklenmiyor.\n"

# A line of the checker that reports a problem: problems.append(...) or return ["..."].
PROBLEM_LINE = re.compile(r"^( +)(?:problems\.append\(|return \[\")")


def load(source=None):
    """Return the checker as a module, from the given source text or from the file."""
    if source is None:
        with open(CHECKER, encoding="utf-8") as handle:
            source = handle.read()
    module = types.ModuleType("rule_check_under_test")
    module.__file__ = CHECKER
    exec(compile(source, CHECKER, "exec"), module.__dict__)
    return module


def captured(function, *args):
    """Return (result, stdout, stderr) of a call."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        result = function(*args)
    return result, out.getvalue(), err.getvalue()


class TempDirTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="rule-check-test.")
        self.addCleanup(shutil.rmtree, self.dir)

    def write(self, name, text, mode=0o600):
        path = os.path.join(self.dir, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(text if isinstance(text, bytes) else text.encode("utf-8"))
        os.chmod(path, mode)
        return path

    def cases_file(self, cases):
        return self.write("cases.json", json.dumps({"cases": cases}))


class SelftestTest(TempDirTest):
    def selftest(self, bad):
        checker = load()
        checker.CASES_FILE = self.cases_file([{"name": "c", "kind": "short", "prompt": "p", "good": GOOD, "bad": bad}])
        return captured(checker.selftest)

    def test_bad_answer_with_its_expected_problem_passes(self):
        code, out, _ = self.selftest([{"problem": "long or middle dash", "answer": GOOD.replace("Sonuç.", "Sonuç — x.")}])
        self.assertEqual(code, 0, out)

    def test_bad_answer_that_fails_for_another_reason_is_reported(self):
        code, out, _ = self.selftest([{"problem": "semicolon", "answer": GOOD.replace("Sonuç.", "Sonuç — x.")}])
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL c: bad answer 1", out)
        self.assertIn("semicolon", out)

    def test_every_check_is_guarded_by_a_bad_answer(self):
        """Turn off one check at a time. The self test must fail each time."""
        with open(CHECKER, encoding="utf-8") as handle:
            lines = handle.read().split("\n")
        numbers = [n for n, line in enumerate(lines) if PROBLEM_LINE.match(line)]
        self.assertGreater(len(numbers), 15)
        unguarded = []
        for number in numbers:
            indent = PROBLEM_LINE.match(lines[number]).group(1)
            off = "return []" if lines[number].strip().startswith("return") else "pass"
            checker = load("\n".join(lines[:number] + [indent + off] + lines[number + 1:]))
            checker.CASES_FILE = CASES
            if captured(checker.selftest)[0] == 0:
                unguarded.append("%d: %s" % (number + 1, lines[number].strip()))
        self.assertEqual(unguarded, [])


class CheckCommandTest(TempDirTest):
    """--check: 0 is a good answer, 1 is a bad answer, 2 is no answer to check."""

    def run_check(self, *args, **kwargs):
        done = subprocess.run([sys.executable, CHECKER, "--check", "short"] + list(args), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, **kwargs)
        return done.returncode, done.stdout.decode("utf-8"), done.stderr.decode("utf-8")

    def test_exit_code_tells_good_from_bad(self):
        self.assertEqual(self.run_check(self.write("good.md", GOOD))[0], 0)
        self.assertEqual(self.run_check(self.write("bad.md", "Sonuç.\n"))[0], 1)
        self.assertEqual(self.run_check("-", input=GOOD.encode("utf-8"))[0], 0)

    def test_missing_file_exits_2_with_its_path(self):
        path = os.path.join(self.dir, "none.md")
        code, _, err = self.run_check(path)
        self.assertEqual(code, 2, err)
        self.assertIn(path, err)
        self.assertNotIn("Traceback", err)

    def test_file_that_is_not_utf8_exits_2(self):
        code, _, err = self.run_check(self.write("latin.md", "Sonuç".encode("iso-8859-9")))
        self.assertEqual(code, 2, err)
        self.assertIn("UTF-8", err)
        self.assertNotIn("Traceback", err)

    def test_stdin_that_is_not_utf8_exits_2(self):
        code, _, err = self.run_check("-", input="Sonuç".encode("iso-8859-9"))
        self.assertEqual(code, 2, err)
        self.assertNotIn("Traceback", err)


class InstalledCopyTest(TempDirTest):
    """~/.claude/hooks holds a copy of the checker without the sample tasks."""

    def test_selftest_without_cases_exits_2_and_names_the_file(self):
        os.makedirs(os.path.join(self.dir, "hooks"))
        copy = shutil.copy(CHECKER, os.path.join(self.dir, "hooks"))
        for command in ("--selftest", "--live"):
            done = subprocess.run([sys.executable, copy, command], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            err = done.stderr.decode("utf-8")
            self.assertEqual(done.returncode, 2, err)
            self.assertIn("rule_cases.json", err)
            self.assertNotIn("Traceback", err)


class LiveCommandTest(TempDirTest):
    """--live with a fake claude on PATH. No Claude session starts."""

    def setUp(self):
        super().setUp()
        self.checker = load()
        self.checker.CASES_FILE = self.cases_file([
            {"name": "slow", "kind": "short", "prompt": "slow", "good": GOOD, "bad": []},
            {"name": "good", "kind": "short", "prompt": "good", "good": GOOD, "bad": []},
            {"name": "bad", "kind": "short", "prompt": "bad", "good": GOOD, "bad": []},
            {"name": "situation", "kind": "interim", "prompt": "(A test runs.)", "good": "", "bad": []},
        ])

    def live(self, *names, **kwargs):
        if kwargs.get("claude", True):
            self.write("answer.md", GOOD)
            self.write("bin/claude", "#!/bin/sh\ncase \"$2\" in\n  slow) exec sleep 20 ;;\n  bad) echo Bitti. ;;\n"
                                     "  *) cat '%s/answer.md' ;;\nesac\n" % self.dir, mode=0o700)
        path = os.path.join(self.dir, "bin") + os.pathsep + "/usr/bin:/bin"
        with mock.patch.dict(os.environ, {"PATH": path}):
            return captured(self.checker.main, ["--live"] + list(names))

    def test_exit_code_tells_good_from_bad(self):
        self.assertEqual(self.live("good")[0], 0)
        self.assertEqual(self.live("good", "bad")[0], 1)

    def test_unknown_case_name_exits_2_and_checks_nothing(self):
        code, out, err = self.live("good", "goood")
        self.assertEqual(code, 2, err)
        self.assertIn("goood", err)
        self.assertEqual(out, "")

    def test_only_skipped_cases_is_not_a_pass(self):
        code, out, _ = self.live("situation")
        self.assertEqual(code, 2)
        self.assertIn("skip situation", out)

    def test_missing_claude_exits_2(self):
        code, _, err = self.live("good", claude=False)
        self.assertEqual(code, 2)
        self.assertIn("claude", err)

    def test_timeout_is_a_failure_and_the_next_case_still_runs(self):
        self.checker.LIVE_TIMEOUT = 1
        code, out, _ = self.live("slow", "good")
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL slow", out)
        self.assertIn("ok   good", out)
        self.assertIn("1 pass, 1 fail", out)


if __name__ == "__main__":
    unittest.main()
