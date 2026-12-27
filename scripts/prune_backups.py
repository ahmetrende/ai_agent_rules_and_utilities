#!/usr/bin/env python3
"""Delete old backups that the installers of this repo made in the Claude Code config folder.

Usage:
  prune_backups.py [KEEP]            Show what would go. Changes nothing. KEEP: 10 when missing.
  prune_backups.py [KEEP] --delete   Delete it. A deleted backup cannot be restored.
"./install.sh --prune-backups [KEEP] [--delete]" runs this script.

The newest KEEP backups of each kind stay. The time in the name decides, not the file time.
  backups/ai_agent_rules-<time>-<id>    install.sh: CLAUDE.md, settings.json, skill links
  settings.json.bak-<time>              install_hooks.sh
  hooks/<file>.bak-<time>               install_hooks.sh, one kind for each file. The .conf and
                                        .json files in hooks/ are yours: their copies stay.
  backup-local-mods-<time>, backup-usage-feed-<time>   install_hooks.sh
  backup-subagent-<time>                install_subagents.sh
A staging folder (.staging-*) that a failed install left goes when it is a day old. KEEP does
not count for it. Other files and all symlinks stay.

Config folder: $CLAUDE_CONFIG_DIR when it is set and not empty, else ~/.claude.
"""

import os
import re
import shutil
import stat
import sys
import time

DEFAULT_KEEP = 10
DAY = 86400

# (folder, pattern). The group "time" gives the order, the group "kind" splits a pattern into kinds.
BACKUPS = [
    ("backups", r"(?P<kind>ai_agent_rules)-(?P<time>\d{8}-\d{6})-\w+"),
    ("", r"(?P<kind>settings\.json)\.bak-(?P<time>\d{8}(T\d{6})?)"),
    ("", r"(?P<kind>backup-(local-mods|usage-feed|subagent))-(?P<time>\d{8}T\d{6})(-\d+)?"),
]
HOOK_BACKUP = r"(?P<kind>[\w.-]+?)\.bak-(?P<time>\d{8}(T\d{6})?)"
BACKUPS += [(folder, HOOK_BACKUP) for folder in ("hooks", "hooks/tests", "hooks/tests/shims")]
USER_FILES = (".conf", ".json")  # in hooks/: the user's own settings
STAGING = [
    ("", r"\.staging-(local-mods|usage-feed|subagents)-\d{8}T\d{6}(-\d+)?"),
    ("hooks", r"\.staging-\d{8}T\d{6}"),
]


def entries(folder, pattern):
    """Yield (path, match) for each name in folder that matches the whole pattern. No symlinks."""
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return
    for name in names:
        match = re.fullmatch(pattern, name)
        path = os.path.join(folder, name)
        if match and not os.path.islink(path):
            yield path, match


def old_backups(config, keep):
    """Return the backups that are not among the newest keep of their kind."""
    kinds = {}
    for folder, pattern in BACKUPS:
        for path, match in entries(os.path.join(config, folder), pattern):
            if folder.startswith("hooks") and match.group("kind").endswith(USER_FILES):
                continue
            kinds.setdefault((folder, match.group("kind")), []).append((match.group("time"), path))
    old = []
    for kind in sorted(kinds):
        newest_first = sorted(kinds[kind], reverse=True)
        old += [path for _, path in reversed(newest_first[keep:])]
    return old


def old_staging(config):
    return [path for folder, pattern in STAGING for path, _ in entries(os.path.join(config, folder), pattern)
            if time.time() - os.lstat(path).st_mtime > DAY]


def size_of(path):
    """Return the size of a file, or of all files in a folder. Symlinks are not followed."""
    info = os.lstat(path)
    if not stat.S_ISDIR(info.st_mode):
        return info.st_size
    return sum(os.lstat(os.path.join(folder, name)).st_size for folder, _, names in os.walk(path) for name in names)


def main(args):
    delete = "--delete" in args
    args = [arg for arg in args if arg != "--delete"]
    if len(args) > 1 or (args and not re.fullmatch(r"[0-9]{1,6}", args[0])):
        print(__doc__.strip().split("\n\n")[1], file=sys.stderr)
        return 2
    keep = int(args[0]) if args else DEFAULT_KEEP
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    print("Backups of the installers: %s" % config)
    print("The newest %d of each kind stay." % keep)
    paths = old_backups(config, keep) + old_staging(config)
    if not paths:
        print("Nothing to delete.")
        return 0
    total = failed = 0
    for path in paths:
        size = size_of(path)
        try:
            if delete:
                shutil.rmtree(path) if os.path.isdir(path) else os.unlink(path)
        except OSError as error:
            print("  NOT DELETED  %s (%s)" % (os.path.relpath(path, config), error.strerror))
            failed += 1
            continue
        total += size
        print("  %s  %s" % ("deleted" if delete else "old", os.path.relpath(path, config)))
    print("%d items, %.1f MB." % (len(paths) - failed, total / 1e6))
    if not delete:
        print("Nothing was deleted. Add --delete to delete them. A deleted backup cannot be restored.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
