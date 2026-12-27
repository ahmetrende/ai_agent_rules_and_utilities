#!/usr/bin/env python3
"""Add the term-profile SessionStart hook to a Claude Code settings file.

Usage:
  install_hook.py SETTINGS_FILE COMMAND
  install_hook.py --check SETTINGS_FILE COMMAND

The script removes an older copy of the same hook first, for example after
you move the repo. A copy that is already current keeps its place in the
list, so a second run changes nothing. It keeps all other hooks. It writes the file only when
the parsed settings change, and it prints "changed" or "unchanged".
The write gives the same guarantees as install_hooks.sh: a symlink stops it, the
new text replaces the file in one step, and a change that another program makes
during the merge is read again (at most three times). The file keeps its mode.
A new file gets mode 600.

--check changes nothing. It prints one word and exits:
  ok        exit 0. The install would not change the hooks.
  missing   exit 1. The file has no copy of this hook.
  outdated  exit 1. The file has an older copy, or a copy that the install moves.
A settings file that is not usable gives exit 2 and a message on stderr.
"""

import copy
import json
import os
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True  # no __pycache__ in the repo
from hooks_settings import InputError, handlers_of, same_json, to_json

# Every copy of this hook runs term_profile.py with this flag.
MARKER = "term_profile.py' --max-age-days"
ATTEMPTS = 3


def wanted_group(command):
    # No matcher: the hook runs on every session start. async: the session does not wait.
    return {"hooks": [{"type": "command", "command": command, "async": True}]}


def is_copy(handler):
    """Return True for a hook that runs term_profile.py, from this repo folder or another one."""
    command = handler.get("command") if isinstance(handler, dict) else None
    return isinstance(command, str) and MARKER in command


def add_hook(settings, command):
    """Put the current hook into settings. Return True if a copy was there before."""
    wanted = wanted_group(command)
    hooks = settings.get("hooks")
    if hooks is None:
        hooks = settings["hooks"] = {}
    if not isinstance(hooks, dict):
        raise ValueError('"hooks" is not a JSON object')
    groups = hooks.get("SessionStart")
    if groups is None:
        groups = []
    if not isinstance(groups, list):
        raise ValueError('"hooks.SessionStart" is not a JSON array')
    kept_groups = []
    found = False
    had_copy = False
    for group in groups:
        # The current hook keeps its place, so a second run changes nothing.
        if not found and group == wanted:
            kept_groups.append(group)
            found = True
            had_copy = True
            continue
        handlers = handlers_of(group)
        if handlers is None or not any(is_copy(handler) for handler in handlers):
            kept_groups.append(group)
            continue
        had_copy = True
        others = [handler for handler in handlers if not is_copy(handler)]
        if others:  # else the group held only an older copy of this hook
            kept_groups.append(dict(group, hooks=others))

    if not found:
        kept_groups.append(wanted)
    hooks["SessionStart"] = kept_groups
    return had_copy


def read_bytes(path):
    """Return the content of the file, or None when it does not exist."""
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except FileNotFoundError:
        return None


def read_settings(path):
    """Return (file content or None, parsed settings). Raise ValueError if not usable."""
    original = read_bytes(path)
    if original is None:
        return None, {}
    try:
        settings = json.loads(original.decode("utf-8"))
    except ValueError as error:
        raise ValueError(f"not valid JSON: {error}") from error
    if not isinstance(settings, dict):
        raise ValueError("the top level is not a JSON object")
    return original, settings


def install(path, command):
    """Add the hook. Return "changed" or "unchanged". Raise ValueError when the file is not usable."""
    for _ in range(ATTEMPTS):
        original, settings = read_settings(path)
        before = copy.deepcopy(settings)
        add_hook(settings, command)
        if same_json(settings, before):
            return "unchanged"
        if os.path.islink(path):
            raise ValueError("the file is a symlink. The installer does not write through a symlink")
        data = to_json(settings)
        folder = os.path.dirname(os.path.abspath(path))
        os.makedirs(folder, exist_ok=True)
        # mkstemp gives a unique name and mode 600.
        handle, temp_path = tempfile.mkstemp(prefix=os.path.basename(path) + ".new.", dir=folder)
        try:
            with os.fdopen(handle, "wb") as temp:
                temp.write(data)
            if original is not None:
                shutil.copymode(path, temp_path)
            # Another program may have changed the file since the read. Then start again.
            if read_bytes(path) == original:
                os.replace(temp_path, path)
                return "changed"
        finally:
            if os.path.exists(temp_path):
                os.unlink(temp_path)
    raise ValueError(f"the file changed {ATTEMPTS} times during the merge. It was not written. Run the installer again")


def main():
    args = sys.argv[1:]
    check = bool(args) and args[0] == "--check"
    if check:
        args = args[1:]
    if len(args) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    path, command = args

    try:
        if not check:
            print(install(path, command))
            return 0
        _, settings = read_settings(path)
        before = copy.deepcopy(settings)
        had_copy = add_hook(settings, command)
        to_json(settings)
    except (OSError, ValueError, InputError) as error:
        print(f"install_hook.py: {path}: {error}", file=sys.stderr)
        return 2
    if same_json(settings, before):
        print("ok")
        return 0
    print("outdated" if had_copy else "missing")
    return 1


if __name__ == "__main__":
    sys.exit(main())
