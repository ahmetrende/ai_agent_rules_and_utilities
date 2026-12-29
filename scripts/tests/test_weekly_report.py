"""Tests of scripts/weekly_report.py with real git repositories in a throwaway folder."""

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


if __name__ == "__main__":
    unittest.main()
