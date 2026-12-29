#!/usr/bin/env python3
"""Weekly maintenance report: which git worktrees are finished. Read only.

usage: weekly_report.py ROOT [ROOT ...] [--days N] [--json]

Finds the git repositories under each ROOT (up to 3 folders deep) and lists their extra
worktrees. A worktree is
  done    clean, and its commit is in a merged pull request or in the default branch
  idle    no commit for N days (default 14), and not done
  active  everything else
A worktree with uncommitted files is never "done". The script deletes nothing, fetches nothing
and takes no git lock. Merged pull requests come from `gh`; without `gh` only the local copy of
the default branch counts, and the report says so.
"""

import argparse
import json
import os
import subprocess
import sys
import time

SKIP = {"node_modules", ".venv", ".terraform", ".git", "worktrees"}
DEPTH = 3


def run(args, cwd=None):
    """Return stdout, or None when the command fails."""
    try:
        done = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def git(path, *args):
    return run(["git", "--no-optional-locks", "-C", path, *args])


def find_repos(root):
    """Main checkouts under root: .git is a folder there, and a file in a worktree."""
    root = os.path.abspath(os.path.expanduser(root))
    found = []
    for folder, names, _ in os.walk(root):
        if os.path.isdir(os.path.join(folder, ".git")):
            found.append(folder)
        deep = folder[len(root):].count(os.sep) >= DEPTH
        names[:] = [] if deep else sorted(n for n in names if n not in SKIP)
    return found


def parse_worktrees(text):
    """The extra worktrees of `git worktree list --porcelain`: [{path, head, branch}]."""
    items = []
    for block in text.strip().split("\n\n"):
        fields = dict((line.split(" ", 1) + [""])[:2] for line in block.splitlines())
        if "worktree" in fields:
            items.append({
                "path": fields["worktree"],
                "head": fields.get("HEAD", ""),
                "branch": fields.get("branch", "").replace("refs/heads/", "", 1),
                "missing": "prunable" in fields,
            })
    return items[1:]


def merged_heads(repo):
    """Head commits of the merged pull requests, or None when gh cannot tell."""
    text = run(["gh", "pr", "list", "--state", "merged", "--limit", "1000",
                "--json", "headRefOid"], cwd=repo)
    try:
        return {item["headRefOid"] for item in json.loads(text)}
    except (TypeError, ValueError, KeyError):
        return None


def classify(is_dirty, is_merged, age_days, limit):
    if is_merged and not is_dirty:
        return "done"
    return "idle" if age_days >= limit else "active"


def inspect(repo, limit, now):
    listed = git(repo, "worktree", "list", "--porcelain")
    trees = parse_worktrees(listed) if listed else []
    if not trees:
        return [], True
    heads = merged_heads(repo)
    base = (git(repo, "rev-parse", "--abbrev-ref", "origin/HEAD") or "origin/main").strip()
    rows = []
    for tree in trees:
        row = {"repo": repo, "path": tree["path"], "branch": tree["branch"]}
        if tree["missing"] or not os.path.isdir(tree["path"]):
            rows.append({**row, "state": "missing", "dirty": 0, "age_days": 0})
            continue
        status = git(tree["path"], "status", "--porcelain")
        stamp = git(tree["path"], "log", "-1", "--format=%ct")
        if status is None or not stamp:
            rows.append({**row, "state": "unreadable", "dirty": 0, "age_days": 0})
            continue
        age = int((now - int(stamp)) // 86400)
        in_base = git(repo, "merge-base", "--is-ancestor", tree["head"], base) is not None
        # A new worktree without a commit of its own is in the default branch too.
        is_merged = tree["head"] in (heads or ()) or (in_base and age >= limit)
        dirty = len(status.splitlines())
        rows.append({**row, "state": classify(dirty > 0, is_merged, age, limit),
                     "dirty": dirty, "age_days": age})
    return rows, heads is not None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("roots", nargs="+", metavar="ROOT")
    parser.add_argument("--days", type=int, default=14)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    rows, blind = [], []
    for repo in sorted({r for root in args.roots for r in find_repos(root)}):
        found, knows = inspect(repo, args.days, time.time())
        rows += found
        if not knows:
            blind.append(repo)
    if args.json:
        print(json.dumps({"worktrees": rows, "no_pull_request_data": blind}, indent=1))
        return 0
    for state in ("done", "idle", "missing", "unreadable", "active"):
        group = [r for r in rows if r["state"] == state]
        print("%s: %d" % (state, len(group)))
        if state != "active":
            for r in sorted(group, key=lambda r: -r["age_days"]):
                print("  %s  %s  %d days  %d uncommitted" % (
                    r["path"], r["branch"] or "(no branch)", r["age_days"], r["dirty"]))
    for repo in blind:
        print("no pull request data: %s" % repo)
    return 0


if __name__ == "__main__":
    sys.exit(main())
