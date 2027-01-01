"""Tests of scripts/weekly_report.py with real git repositories in a throwaway folder."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import weekly_report  # noqa: E402

DAY = 86400


class WeeklyReport(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = os.path.realpath(temp.name)
        self.repo = os.path.join(self.root, "a", "repo")
        os.makedirs(self.repo)
        self.git(self.repo, "init", "-q", "-b", "main")
        self.commit(self.repo, 40)
        self.git(self.repo, "update-ref", "refs/remotes/origin/main", "HEAD")

    def git(self, path, *args, days=0):
        stamp = "%d +0000" % (time.time() - days * DAY)
        env = {**os.environ, "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp,
               "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
        done = subprocess.run(
            ["git", "-C", path, "-c", "user.name=T", "-c", "user.email=t@example.org", *args],
            env=env, capture_output=True, text=True, check=True)
        return done.stdout.strip()

    def commit(self, path, days):
        self.git(path, "commit", "-q", "--allow-empty", "-m", path, days=days)
        return self.git(path, "rev-parse", "HEAD")

    def tree(self, name):
        path = os.path.join(self.root, name)
        self.git(self.repo, "worktree", "add", "-q", "-b", name, path)
        return path

    def states(self, heads):
        with mock.patch.object(weekly_report, "merged_heads", return_value=heads):
            rows, _ = weekly_report.inspect(self.repo, 14, time.time())
        return {os.path.basename(r["path"]): r["state"] for r in rows}

    def test_states(self):
        merged = self.commit(self.tree("merged"), 1)
        self.commit(self.tree("fresh"), 1)
        self.commit(self.tree("old"), 20)
        self.tree("in-main")
        dirty = self.tree("dirty")
        head = self.commit(dirty, 1)
        with open(os.path.join(dirty, "note.txt"), "w") as handle:
            handle.write("x")
        self.assertEqual(self.states({merged, head}), {
            "merged": "done", "fresh": "active", "old": "idle", "in-main": "done",
            "dirty": "active"})

    def test_no_pull_request_data(self):
        self.commit(self.tree("merged"), 1)
        self.assertEqual(self.states(None), {"merged": "active"})

    def test_a_worktree_is_no_repository_of_its_own(self):
        self.tree("extra")
        self.assertEqual(weekly_report.find_repos(self.root), [self.repo])

    def test_a_deleted_folder(self):
        path = self.tree("gone")
        os.remove(os.path.join(path, ".git"))
        os.rmdir(path)
        self.assertEqual(self.states(set()), {"gone": "missing"})


class MemoryLint(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.projects = os.path.realpath(temp.name)

    def folder(self, project, index, files):
        """A memory folder with its index text (None: no MEMORY.md) and its files."""
        path = os.path.join(self.projects, project, "memory")
        os.makedirs(path)
        for name in files:
            with open(os.path.join(path, name), "w") as handle:
                handle.write("x")
        if index is not None:
            with open(os.path.join(path, "MEMORY.md"), "w", encoding="utf-8") as handle:
                handle.write(index)
        return path

    def report(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(weekly_report.main([self.projects, *args]), 0)
        return out.getvalue()

    def test_a_clean_folder(self):
        path = self.folder("p", "- [A](a.md) — short\n- [B](b.md)\n", ["a.md", "b.md"])
        row = weekly_report.inspect_memory(path)
        self.assertEqual((row["index_lines"], row["entries"], row["broken"], row["unlisted"],
                          row["long"]), (2, 2, [], [], 0))
        self.assertFalse(weekly_report.has_problem(row))

    def test_a_broken_link_and_a_file_that_the_index_does_not_list(self):
        path = self.folder("p", "- [A](a.md) — short\n- [Gone](gone.md) — short\n",
                           ["a.md", "extra.md"])
        row = weekly_report.inspect_memory(path)
        self.assertEqual((row["broken"], row["unlisted"]), (["gone.md"], ["extra.md"]))
        self.assertTrue(weekly_report.has_problem(row))

    def test_a_line_with_several_links(self):
        index = "## Group\n- Masking: [A](a.md), [B](b.md), [Gone](gone.md) OPEN\n"
        row = weekly_report.inspect_memory(self.folder("p", index, ["a.md", "b.md", "c.md"]))
        self.assertEqual((row["broken"], row["unlisted"], row["entries"]),
                         (["gone.md"], ["c.md"], 0))

    def test_a_long_description_is_counted_and_is_no_problem(self):
        index = "- [A](a.md) — %s\n- [B](b.md) — %s\n" % ("x" * 70, "x" * 71)
        row = weekly_report.inspect_memory(self.folder("p", index, ["a.md", "b.md"]))
        self.assertEqual(row["long"], 1)
        self.assertFalse(weekly_report.has_problem(row))

    def test_an_index_over_the_line_limit(self):
        def row(count):
            index = "".join("- [N](n%d.md) — x\n" % i for i in range(count))
            files = ["n%d.md" % i for i in range(count)]
            return weekly_report.inspect_memory(self.folder("p%d" % count, index, files))
        self.assertFalse(row(200)["over_limit"])
        self.assertTrue(row(201)["over_limit"])
        self.assertTrue(weekly_report.has_problem(row(202)))

    def test_files_without_an_index(self):
        row = weekly_report.inspect_memory(self.folder("p", None, ["a.md"]))
        self.assertTrue(row["no_index"])
        self.assertEqual(row["unlisted"], [])
        self.assertTrue(weekly_report.has_problem(row))

    def test_the_report_names_only_the_folders_with_a_problem(self):
        self.folder("clean", "- [A](a.md) — %s\n" % ("x" * 80), ["a.md"])
        bad = self.folder("bad", "- [Gone](gone.md) — short\n", ["extra.md"])
        text = self.report("--memory", self.projects)
        self.assertIn("memory folders: 2, with a problem: 1", text)
        self.assertIn("descriptions over 70 characters: 1 of 2 index entries", text)
        self.assertIn("  %s" % bad, text)
        self.assertIn("    broken link: gone.md", text)
        self.assertIn("    not in the index: extra.md", text)
        self.assertNotIn(os.path.join("clean", "memory"), text)

    def test_no_memory_turns_the_check_off(self):
        self.folder("bad", "- [Gone](gone.md) — short\n", [])
        self.assertNotIn("memory", self.report("--memory", self.projects, "--no-memory"))

    def test_json_carries_every_folder(self):
        self.folder("clean", "- [A](a.md) — short\n", ["a.md"])
        rows = json.loads(self.report("--memory", self.projects, "--json"))["memory"]
        self.assertEqual([r["broken"] for r in rows], [[]])


if __name__ == "__main__":
    unittest.main()
