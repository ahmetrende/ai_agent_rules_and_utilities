#!/usr/bin/env python3
"""A claude command for the tests. It prints recorded events and runs the real hooks.

FAKE_CLAUDE_SCRIPT  JSON file: a list of steps, or {"<section number>": [steps], ...}
FAKE_CLAUDE_LOG     JSON lines: the arguments, the hook answers
FAKE_CLAUDE_USAGE   file with the text of "/usage"
FAKE_CLAUDE_ORG     orgId that "auth status" prints

Steps: {"emit": event}, {"sleep": s}, {"write": [path, text]}, {"wait": kind} (until a request
of that kind was written), {"batch": true} and {"stop": true} (run the hook of --settings),
{"beat": [count, seconds]} (tool_progress events), {"child": shell command}, {"ignore_sigint": true},
{"exit": code}.
A SIGINT gives the result event that the trial recorded, and exit code 0.
"""
import glob
import json
import os
import re
import signal
import subprocess
import sys
import time


def log(**fields):
    if os.environ.get("FAKE_CLAUDE_LOG"):
        with open(os.environ["FAKE_CLAUDE_LOG"], "a", encoding="utf-8") as handle:
            handle.write(json.dumps(fields, ensure_ascii=False) + "\n")


def emit(event):
    sys.stdout.write(json.dumps(event, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def on_sigint(*_):
    emit({"type": "result", "subtype": "error_during_execution", "is_error": True, "num_turns": 8,
          "terminal_reason": "aborted_streaming", "permission_denials": []})
    os._exit(0)


def run_hook(args, event):
    settings = json.loads(args[args.index("--settings") + 1])
    for group in settings["hooks"][event]:
        for hook in group["hooks"]:
            payload = json.dumps({"hook_event_name": event, "session_id": args[args.index("--session-id") + 1],
                                  "context_window": {"context_window_size": int(os.environ.get("FAKE_CLAUDE_WINDOW", 10**6))}})
            done = subprocess.run(hook["command"], shell=True, input=payload.encode(), stdout=subprocess.PIPE)
            log(hook=event, answer=json.loads(done.stdout) if done.stdout else None, code=done.returncode)


def wait_for(kind):
    pattern = os.path.join(os.environ["UZUN_GOREV_KLASOR"], "istekler", "*-%s.txt" % kind)
    deadline = time.time() + 10
    while not glob.glob(pattern):
        if time.time() > deadline:
            log(timeout=kind)
            return
        time.sleep(0.02)


def main(args):
    if args[:2] == ["auth", "status"]:
        print(json.dumps({"loggedIn": True, "orgId": os.environ.get("FAKE_CLAUDE_ORG", "org-1")}))
        return 0
    if args[:2] == ["-p", "/usage"]:
        path = os.environ.get("FAKE_CLAUDE_USAGE")
        if path:
            with open(path, encoding="utf-8") as handle:
                sys.stdout.write(handle.read())
        return 0
    signal.signal(signal.SIGINT, on_sigint)
    log(args=args, stdin=sys.stdin.read(), cwd=os.getcwd(),
        env={key: value for key, value in os.environ.items() if key.startswith(("UZUN_GOREV", "CLAUDE_CODE_PRINT"))})
    with open(os.environ["FAKE_CLAUDE_SCRIPT"], encoding="utf-8") as handle:
        steps = json.load(handle)
    if isinstance(steps, dict):
        steps = steps[re.match(r"\[uzun-gorev bölüm (\d+)\]", args[1]).group(1)]
    for step in steps:
        (name, value), = step.items()
        if name == "emit":
            emit(value)
        elif name == "sleep":
            time.sleep(value)
        elif name == "write":
            with open(value[0], "w", encoding="utf-8") as handle:
                handle.write(value[1])
        elif name == "wait":
            wait_for(value)
        elif name in ("batch", "stop"):
            run_hook(args, "PostToolBatch" if name == "batch" else "Stop")
        elif name == "beat":
            for _ in range(value[0]):
                emit({"type": "tool_progress", "heartbeat": True})
                time.sleep(value[1])
        elif name == "child":  # as the Bash tool of claude: a child in its own session
            subprocess.Popen(value, shell=True, start_new_session=True, stdout=subprocess.DEVNULL)
        elif name == "ignore_sigint":
            signal.signal(signal.SIGINT, signal.SIG_IGN)
        elif name == "exit":
            return value
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
