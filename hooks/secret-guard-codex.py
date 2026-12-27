#!/usr/bin/env python3
"""Codex PreToolUse adapter for secret-guard.py: the same rules in Codex sessions as in Claude Code.

Codex sends a Claude-style JSON payload on stdin. The shell command may be a string or an argv list
(["bash", "-lc", "..."]), and the tool name may be Bash, shell, local_shell or exec_command. A block is
returned two ways: a PreToolUse deny decision on stdout, and exit code 2 with the reason on stderr.
With SECRET_GUARD_DEBUG=1 the payload's key names (no values) are logged, to confirm the format.

The rules live in secret-guard.py in the same directory. codex/install.py copies both files below
~/.codex and registers codex/hooks.py, which calls check() here. install.sh copies both files to
~/.claude/hooks and registers nothing for Codex: main() is for a registration made by hand.
"""
import importlib.util
import json
import os
import sys

HOOKS = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("secret_guard", os.path.join(HOOKS, "secret-guard.py"))
sg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sg)


# Tools that send shell or script text in another field than command and cmd. The Codex docs say that
# write_stdin into a command that passed the check does not run the hook again: its text is then not seen.
TEXT_FIELDS = {"write_stdin": "chars", "exec": "input"}


def command_of(inp, tool=""):
    cmd = inp.get("command") or inp.get("cmd") or inp.get(TEXT_FIELDS.get(tool, "")) or ""
    if isinstance(cmd, list):
        if len(cmd) >= 3 and str(cmd[1]) in ("-c", "-lc"):
            return str(cmd[-1])
        return " ".join(map(str, cmd))
    return str(cmd)


def input_of(data):
    """The tool input as a dict. A plain string counts as a command."""
    inp = data.get("tool_input") or {}
    if isinstance(inp, str):
        try:
            inp = json.loads(inp)
        except ValueError:
            inp = {"command": inp}
        if isinstance(inp, str):
            inp = {"command": inp}
    return inp if isinstance(inp, dict) else {}


def check(data):
    """The reason to deny the call of this PreToolUse payload, or None. A denied call is logged."""
    tool = str(data.get("tool_name", ""))
    inp = input_of(data)
    cwd = str(data.get("cwd") or "") or None
    if isinstance(inp.get("workdir"), str) and inp["workdir"]:
        cwd = os.path.join(cwd or "", inp["workdir"])   # exec_command runs there
    cmd = command_of(inp, tool)
    if cmd:
        kind, args = "Bash", {"command": cmd}
        rule = sg.check_bash(cmd, cwd)
    else:
        kind, args = "Read", inp
        rule = sg.check_path_tool(kind, inp, cwd)
    if not rule:
        return None
    sg.log(f"codex:{tool}", rule)
    return sg.deny_reason(rule, sg.safe_user_command(kind, args, cwd))


def main():
    try:
        return run(json.load(sys.stdin))
    except Exception as error:
        # Exit code 1 lets the call run. This adapter is only for PreToolUse, so an error blocks.
        print(f"secret-guard: the call could not be checked ({type(error).__name__}).", file=sys.stderr)
        return 2


def run(data):
    if os.environ.get("SECRET_GUARD_DEBUG"):
        os.makedirs(os.path.join(HOOKS, "state"), exist_ok=True)
        with open(os.path.join(HOOKS, "state", "secret-guard-codex-debug.log"), "a") as f:
            f.write(json.dumps({"keys": sorted(data), "tool_name": str(data.get("tool_name", "")),
                                "input_keys": sorted(input_of(data))}) + "\n")
    reason = check(data)
    if not reason:
        return 0
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                             "permissionDecisionReason": reason}}))
    print(reason, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
