"""Tests of local_info.sh, status.sh and the reader tools of install_subagents.sh.

Each test runs a copy of the script in a throwaway repo, with a throwaway HOME.
"""
import os
import pty
import re
import shutil
import subprocess
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class AgentFileTest(unittest.TestCase):
    def test_the_turn_limit_in_the_text_is_max_turns(self):
        """An agent that reaches maxTurns stops without a report, so its text must give the real limit."""
        folder = os.path.join(REPO, "agents")
        for name in sorted(os.listdir(folder)):
            with open(os.path.join(folder, name), encoding="utf-8") as handle:
                text = handle.read()
            limit = int(re.search(r"^maxTurns: (\d+)$", text, re.M).group(1))
            told = re.search(r"^Tur sınırın (\d+)\..* En geç (\d+)\. turda", text, re.M)
            self.assertIsNotNone(told, name)
            self.assertEqual((int(told.group(1)), int(told.group(2))), (limit, limit - 3), name)


class SetupScriptTest(unittest.TestCase):
    def setUp(self):
        self.work = os.path.realpath(tempfile.mkdtemp(prefix="setup-scripts."))
        self.addCleanup(shutil.rmtree, self.work, True)
        self.home = os.path.join(self.work, "home")
        self.repo = os.path.join(self.work, "repo")
        self.local = os.path.join(self.repo, "local")
        self.bin = os.path.join(self.work, "bin")
        for folder in (os.path.join(self.home, ".claude"), self.local, self.bin):
            os.makedirs(folder)
        for name in ("scripts", "agents", "rules"):
            shutil.copytree(os.path.join(REPO, name), os.path.join(self.repo, name),
                            ignore=shutil.ignore_patterns("__pycache__", "tests"))

    def write(self, path, text, mode=0o644):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(path, mode)

    def read(self, path):
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def run_script(self, name, *args, **options):
        env = dict(os.environ, HOME=self.home, PATH=self.bin + os.pathsep + os.environ["PATH"])
        for key in ("CLAUDE_CONFIG_DIR", "AI_AGENT_RULES_LOCAL_DIR"):
            env.pop(key, None)
        done = subprocess.run([os.path.join(self.repo, "scripts", name)] + list(args), env=env,
                              stdin=options.get("stdin", subprocess.DEVNULL),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return done.returncode, done.stdout.decode()


class LocalInfoTest(SetupScriptTest):
    def answer(self, text):
        """Run local_info.sh with a terminal on stdin and type text."""
        master, slave = pty.openpty()
        try:
            os.write(master, text.encode())
            return self.run_script("local_info.sh", stdin=slave)
        finally:
            os.close(slave)
            os.close(master)

    def tools(self, answer):
        """Answer the question for the reader tools. Return (output, the lines of the file)."""
        self.write(os.path.join(self.local, "ben.md"), "x")
        code, out = self.answer(answer + "\n")
        self.assertEqual(code, 0, out)
        path = os.path.join(self.local, "reader-tools.txt")
        lines = self.read(path).splitlines() if os.path.exists(path) else []
        return out, [line for line in lines if not line.startswith("#")]

    def test_the_read_only_mark_stays_with_its_tool(self):
        out, lines = self.tools("mcp__srv__foo read-only, mcp__srv__get_x,mcp__srv__bar   read-only")
        self.assertEqual(lines, ["mcp__srv__foo read-only", "mcp__srv__get_x", "mcp__srv__bar read-only"], out)

    def test_an_answer_that_is_not_a_tool_name_is_skipped(self):
        out, lines = self.tools("mcp__srv__get_x, two words, read-only, *, ")
        self.assertEqual(lines, ["mcp__srv__get_x"], out)
        self.assertIn('"two words" is not a tool name', out)
        self.assertIn('"*" is not a tool name', out)


class ReaderToolsTest(SetupScriptTest):
    def tools(self, text):
        self.write(os.path.join(self.local, "reader-tools.txt"), text)
        code, out = self.run_script("install_subagents.sh", "--preflight")
        self.assertEqual(code, 0, out)
        return out

    def test_a_query_tool_needs_the_read_only_mark(self):
        """A tool named "query" can take any SQL text, also a statement that writes."""
        out = self.tools("mcp__db__query\nmcp__vm__vm_query_range\n")
        self.assertNotIn("+ mcp__db__query", out)
        self.assertNotIn("+ mcp__vm__vm_query_range", out)
        self.assertIn('write "mcp__db__query read-only"', out)

    def test_a_marked_query_tool_is_added(self):
        self.assertIn("+ mcp__db__query (marked read-only in the file)", self.tools("mcp__db__query read-only\n"))

    def test_other_read_words_need_no_mark(self):
        out = self.tools("mcp__x__list_queries\nmcp__x__search_docs\n")
        self.assertIn("+ mcp__x__list_queries", out)
        self.assertIn("+ mcp__x__search_docs", out)


class StatusTest(SetupScriptTest):
    def test_text_from_another_machine_is_not_run(self):
        """[[ x -gt 0 ]] evaluates x as arithmetic: i[$(command)] runs the command."""
        proof = os.path.join(self.work, "proof")
        fields = {"format": "1", "commit": "abc", "changes": "i[$(touch %s)]" % proof, "behind": "0", "ahead": "0"}
        lines = "".join("%s\t%s\n" % item for item in fields.items())
        self.write(os.path.join(self.work, "remote.txt"), lines)
        self.write(os.path.join(self.bin, "ssh"), "#!/bin/sh\ncat '%s/remote.txt'\n" % self.work, 0o755)
        self.write(os.path.join(self.local, "machines.md"), "- other: `ssh user@host`, repo yolu `~/x`\n")
        # The rows of this machine are not under test. A stub keeps the test fast.
        self.write(os.path.join(self.repo, "install.sh"), "#!/bin/sh\nexit 0\n", 0o755)
        code, out = self.run_script("status.sh", "--all")
        self.assertIn("other", out)
        self.assertFalse(os.path.exists(proof), out)
        self.assertEqual(code, 1, out)
        self.assertIn("other: ", out)
        self.assertIn("unknown git state", out)

    def test_time_of_the_last_install_comes_from_its_own_file(self):
        backups = os.path.join(self.home, ".claude", "backups")
        os.makedirs(os.path.join(backups, "ai_agent_rules-20260101-000000-abcd"))
        os.utime(os.path.join(backups, "ai_agent_rules-20260101-000000-abcd"), (1000, 1000))
        self.write(os.path.join(self.repo, "install.sh"), "#!/bin/sh\nexit 0\n", 0o755)
        self.assertIn("installed\t1000\n", self.run_script("status.sh", "--porcelain")[1])
        marker = os.path.join(backups, ".ai_agent_rules-installed")
        self.write(marker, "")
        os.utime(marker, (2000, 2000))
        self.assertIn("installed\t2000\n", self.run_script("status.sh", "--porcelain")[1])


if __name__ == "__main__":
    unittest.main()
