#!/usr/bin/env python3
"""rule-watch: four small hooks around the rule files of this repo.

1. Rule change note (SessionStart, UserPromptSubmit). Claude Code reads CLAUDE.md and the
   files it imports once, when the session starts. A session that is already open does not
   see a later change (for example after "git pull"). At SessionStart this hook saves a copy
   of those files for the session. At each UserPromptSubmit it compares them with the files
   on disk. When a file changed, it adds a unified diff to the prompt (additionalContext)
   and saves the new copy, so each change is sent one time.
   Files: <config dir>/CLAUDE.md, and CLAUDE.md, .claude/CLAUDE.md and CLAUDE.local.md in
   the session's directory and in each parent directory, plus every file they import with
   an "@path" token (outside code), up to 5 levels deep. .claude/rules/ files are not read.
   A session that started before this hook was installed has no copy: its first prompt
   only saves one. A change of generated/term_profile.md gives no note (install.sh rebuilds it).

2. Skill usage log (PreToolUse, matcher "Skill"). Each Skill tool call appends one line to
   state/skill-usage.jsonl: time, session, skill name, and whether a subagent made the call.
   A skill the user starts with "/name" does not use the Skill tool and is not logged.

3. Answer format log (Stop). Each final answer of the main thread is checked with
   check() of rule_check.py (next to this file) and one line goes to
   state/reply-format.jsonl: time, session, kind, line count and the problems. The answer
   text is not stored, only the problem texts of rule_check.py (some quote up to 60
   characters of the answer).

4. Short answer note (UserPromptSubmit). Each prompt gets a short note that asks for a short
   first answer, unless the prompt asks for details (DETAIL_RX). A turn that the report of a
   session this one started begins gets a different note: one status line, no bullets. The
   prompt of that turn, without its reminders, starts with <side-sessions-event>. A Stop
   check that sent long answers back ran on 2026-12-28 only: the long answer stayed on the
   screen, so the user saw two answers and turned it off.

"rule-watch.py --report [DAYS]" prints the counts of both logs for the last DAYS days
(default 7). It writes nothing.

Every path exits 0, also on errors, and never blocks a tool call or an answer. Errors go to
state/rule-watch.log. Snapshots older than 14 days are removed at SessionStart. A log
over RULE_WATCH_MAX_LOG_BYTES (default 524288) keeps its newer half.
Source: the hooks/ folder of the ai_agent_rules repo. Install with install.sh.
Works with Python 3.9 and newer.
"""
import difflib
import json
import os
import re
import sys
import tempfile
import time

HOOKS_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.path.join(HOOKS_DIR, "state")
SNAP_DIR = os.path.join(STATE_DIR, "rule-watch")
ERROR_LOG = os.path.join(STATE_DIR, "rule-watch.log")
SKILL_LOG = os.path.join(STATE_DIR, "skill-usage.jsonl")
REPLY_LOG = os.path.join(STATE_DIR, "reply-format.jsonl")

SESSION_RX = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
# An import is "@" at the start of a line or after a space, then a path.
IMPORT_RX = re.compile(r"(?:^|(?<=\s))@((?:~/|/|\./|\.\./)?[A-Za-z0-9_][^\s`'\"<>()]*)")
MAX_DEPTH = 5
MAX_FILE_BYTES = 200 * 1024
MAX_NOTE_CHARS = 8000
MAX_FILE_DIFF_CHARS = 3000
SNAPSHOT_DAYS = 14
PROJECT_FILES = ("CLAUDE.md", os.path.join(".claude", "CLAUDE.md"), "CLAUDE.local.md")
INTERIM_LINE = "⏳ Arka planda devam ediyor."
# Files whose change gives no note. generated/term_profile.md is rebuilt by every install.sh
# run and by the weekly SessionStart job: on 2026-12-21 three notes in a row held only its
# message count (the user chose to leave it out).
NOTE_SKIP_SUFFIXES = (os.sep + os.path.join("generated", "term_profile.md"),)

LONG_ANSWER_LINES = 10  # The report counts short answers with more lines before "Senden:".
LENGTH_RX = re.compile(r'^(\d+) lines before "Senden:"')
# The words of AGENTS.md that ask for a detailed answer. [ıi]: re.I does not pair "I" with "ı".
DETAIL_RX = re.compile(r"detay|aç[ıi]kla|ad[ıi]m ad[ıi]m|anlat", re.I)
SHORT_NOTE = (
    "Answer length (rule-watch hook): write the final answer of this turn as a TL;DR from the start. One result "
    "sentence, then at most 3 bullets of one short sentence each, then \"Senden:\". No second list, no column or "
    "file inventory: name the main point and leave the rest out, the user asks for more. Still keep every error, "
    "risk, unverified fact, user task and limiting condition. Requested content (code, text, a script) stays "
    "complete. Do not mention this note."
)
# The turn that the app starts when a session this one started ends a turn. Its prompt holds
# reminders with the report of that session, then the event text. AGENTS.md asks for one
# status line there (section "Alt oturumların soruları"). Before 2026-12-30 this turn got
# SHORT_NOTE, which asks for up to 3 bullets. The prompt holds the reminders too: in 66 such
# turns of 3 days, none of the 6 with a detail word in the report got SHORT_NOTE.
REMINDER_RX = re.compile(r"<system-reminder>[\s\S]*?</system-reminder>")
SIDE_EVENT_TAG = "<side-sessions-event>"
SIDE_NOTE = (
    "Answer length (rule-watch hook): a session that you started began this turn. The user sent no message. Write "
    "the body of the answer as one status line: the name of that session and its result in a few words. Do not "
    "write bullets. Do not write the answer, the approval or the task that the session wants from the user. You "
    "can write a second short line in two cases only. Case 1: the result unblocks a step of your own work. Case "
    "2: your own work has an error or a risk. The other format rules stay. Do not mention this note."
)

NOTE_HEAD = (
    "Rule files changed after this session loaded them (rule-watch hook). The diff below "
    "is in force now: where it differs from the rules you loaded at the start, follow the "
    "new text. Lines starting with \"-\" are gone, lines starting with \"+\" are new."
)


def now():
    return time.time()


def log_error(message):
    try:
        os.makedirs(STATE_DIR, mode=0o700, exist_ok=True)
        with open(ERROR_LOG, "a", encoding="utf-8") as handle:
            handle.write("%s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%S"), message[:500]))
    except OSError:
        pass


def config_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")


def short_path(path):
    home = os.path.expanduser("~")
    if path == home or path.startswith(home + os.sep):
        return "~" + path[len(home):]
    return path


def read_text(path):
    """Return the text of a regular file, or None when it cannot be read."""
    try:
        if not os.path.isfile(path):
            return None
        with open(path, "rb") as handle:
            data = handle.read(MAX_FILE_BYTES + 1)
    except OSError:
        return None
    return data[:MAX_FILE_BYTES].decode("utf-8", errors="replace")


def imports_of(text, base_dir):
    """Return the absolute paths that "@path" tokens outside code point to."""
    found = []
    in_fence = False
    for line in text.split("\n"):
        if line.strip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        line = re.sub(r"`[^`]*`", "", line)
        for match in IMPORT_RX.finditer(line):
            token = match.group(1).rstrip(".,:")
            if token.startswith("~/"):
                path = os.path.join(os.path.expanduser("~"), token[2:])
            elif token.startswith("/"):
                path = token
            else:
                path = os.path.join(base_dir, token)
            found.append(os.path.normpath(path))
    return found


def root_files(cwd):
    roots = [os.path.join(config_dir(), "CLAUDE.md")]
    if cwd and os.path.isabs(cwd):
        directory = os.path.normpath(cwd)
        while True:
            for name in PROJECT_FILES:
                roots.append(os.path.join(directory, name))
            parent = os.path.dirname(directory)
            if parent == directory:
                break
            directory = parent
    return roots


def collect(cwd):
    """Return {path: text} for the rule files that exist now, imports followed."""
    texts = {}
    queue = [(path, 0) for path in root_files(cwd)]
    seen = set()
    while queue:
        path, depth = queue.pop(0)
        if path in seen:
            continue
        seen.add(path)
        text = read_text(path)
        if text is None:
            continue
        texts[path] = text
        if depth < MAX_DEPTH:
            for target in imports_of(text, os.path.dirname(path)):
                if target not in seen:
                    queue.append((target, depth + 1))
    return texts


def snapshot_path(session):
    return os.path.join(SNAP_DIR, session + ".json")


def write_json_atomic(path, data):
    directory = os.path.dirname(path)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=directory, prefix=".tmp-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(data, out, ensure_ascii=False)
        os.chmod(temp, 0o600)
        os.replace(temp, path)
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise


def save_snapshot(session, texts):
    write_json_atomic(snapshot_path(session), {"saved": int(now()), "files": texts})


def load_snapshot(session):
    try:
        with open(snapshot_path(session), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, dict):
        return None
    return {key: value for key, value in files.items() if isinstance(key, str) and isinstance(value, str)}


def remove_old_snapshots():
    limit = now() - SNAPSHOT_DAYS * 86400
    try:
        entries = list(os.scandir(SNAP_DIR))
    except OSError:
        return
    for entry in entries:
        try:
            if entry.name.endswith(".json") and entry.stat().st_mtime < limit:
                os.unlink(entry.path)
        except OSError:
            pass


def file_diff(path, old, new):
    name = short_path(path)
    lines = list(difflib.unified_diff(
        (old or "").splitlines(), (new or "").splitlines(),
        fromfile=name + (" (at session start)" if old is not None else " (new file)"),
        tofile=name + (" (now)" if new is not None else " (removed)"),
        n=1, lineterm=""))
    text = "\n".join(lines)
    if len(text) > MAX_FILE_DIFF_CHARS:
        text = text[:MAX_FILE_DIFF_CHARS] + "\n[diff cut here: read %s for the full text]" % name
    return text


def change_note(old_files, new_files):
    parts = []
    for path in sorted(set(old_files) | set(new_files)):
        if path.endswith(NOTE_SKIP_SUFFIXES):
            continue
        old, new = old_files.get(path), new_files.get(path)
        if old != new:
            parts.append(file_diff(path, old, new))
    if not parts:
        return None
    note = NOTE_HEAD + "\n\n" + "\n\n".join(parts)
    if len(note) > MAX_NOTE_CHARS:
        note = note[:MAX_NOTE_CHARS] + "\n[note cut here: read the changed files for the rest]"
    return note


def on_session_start(payload, session):
    save_snapshot(session, collect(payload.get("cwd")))
    remove_old_snapshots()


def rule_change(payload, session):
    """Return the note about changed rule files, or None. Save the new copy."""
    current = collect(payload.get("cwd"))
    old = load_snapshot(session)
    if old is None:
        save_snapshot(session, current)
        return None
    note = change_note(old, current)
    if note is not None:
        save_snapshot(session, current)
    return note


def on_prompt(payload, session):
    notes = [rule_change(payload, session)]
    prompt = payload.get("prompt")
    if isinstance(prompt, str) and prompt.strip():
        if REMINDER_RX.sub("", prompt).lstrip().startswith(SIDE_EVENT_TAG):
            notes.append(SIDE_NOTE)
        elif not DETAIL_RX.search(prompt):
            notes.append(SHORT_NOTE)
    text = "\n\n".join(note for note in notes if note)
    if text:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": text}},
                         ensure_ascii=False))


def max_log_bytes():
    try:
        return max(1024, int(os.environ.get("RULE_WATCH_MAX_LOG_BYTES", "524288")))
    except ValueError:
        return 524288


def append_line(path, record):
    os.makedirs(STATE_DIR, mode=0o700, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False) + "\n"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, line.encode("utf-8"))
    finally:
        os.close(fd)
    if os.path.getsize(path) > max_log_bytes():
        with open(path, encoding="utf-8", errors="replace") as handle:
            lines = handle.readlines()
        keep = lines[len(lines) // 2:]
        directory = os.path.dirname(path)
        handle, temp = tempfile.mkstemp(dir=directory, prefix=".tmp-")
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.writelines(keep)
        os.chmod(temp, 0o600)
        os.replace(temp, path)


def on_skill(payload, session):
    if payload.get("tool_name") != "Skill":
        return
    tool_input = payload.get("tool_input")
    skill = tool_input.get("skill") if isinstance(tool_input, dict) else None
    if not isinstance(skill, str) or not skill.strip():
        return
    append_line(SKILL_LOG, {"ts": int(now()), "session": session, "skill": skill.strip()[:100],
                            "subagent": bool(payload.get("agent_id"))})


def reply_kind(text, prose):
    """prose: the (index, line) pairs of the lines outside code blocks."""
    lines = [line for line in text.rstrip().split("\n") if line.strip()]
    if INTERIM_LINE in lines[-3:]:
        return "interim"
    if any(line.startswith("## ") for _, line in prose):
        return "detailed"
    return "short"


def is_long(problems):
    """True for a short answer with more than LONG_ANSWER_LINES lines before "Senden:"."""
    matches = [LENGTH_RX.match(problem) for problem in problems or [] if isinstance(problem, str)]
    return any(match and int(match.group(1)) > LONG_ANSWER_LINES for match in matches)


def on_stop(payload, session):
    text = payload.get("last_assistant_message")
    if not isinstance(text, str) or not text.strip():
        return
    sys.path.insert(0, HOOKS_DIR)
    from rule_check import check, prose_lines
    kind = reply_kind(text, prose_lines(text))
    problems = check(kind, text)
    append_line(REPLY_LOG, {"ts": int(now()), "session": session, "kind": kind,
                            "lines": len([line for line in text.split("\n") if line.strip()]),
                            "problems": problems})


def problem_type(problem):
    """Group problem texts: drop line numbers, quoted parts of the answer and other numbers."""
    text = re.sub(r"^line \d+: ", "", problem)
    # %r quotes answer text in '...' (or "..." when it holds a '). "Senden:" is fixed text.
    text = re.sub(r"'[^']*'|\"[^\"]*\"", lambda m: m.group(0) if m.group(0) == '"Senden:"' else "'…'", text)
    return re.sub(r"\d+", "N", text)


def read_log(path, since):
    records = []
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict) and isinstance(record.get("ts"), int) and record["ts"] >= since:
                    records.append(record)
    except OSError:
        pass
    return records


def report(days):
    since = int(now()) - days * 86400
    replies = read_log(REPLY_LOG, since)
    print("Answer format, last %d days: %d answers" % (days, len(replies)))
    if replies:
        bad = [r for r in replies if r.get("problems")]
        print("  with a problem: %d (%d%%)" % (len(bad), round(100.0 * len(bad) / len(replies))))
        long = [r for r in replies if is_long(r.get("problems"))]
        print("  short answers over %d lines: %d (%d%%)" % (LONG_ANSWER_LINES, len(long),
                                                            round(100.0 * len(long) / len(replies))))
        kinds = {}
        for record in replies:
            kinds[record.get("kind")] = kinds.get(record.get("kind"), 0) + 1
        print("  kinds: " + ", ".join("%s %d" % (k, v) for k, v in sorted(kinds.items(), key=lambda x: -x[1])))
        counts = {}
        for record in bad:
            for kind in {problem_type(p) for p in record["problems"] if isinstance(p, str)}:
                counts[kind] = counts.get(kind, 0) + 1
        for kind, count in sorted(counts.items(), key=lambda x: (-x[1], x[0]))[:10]:
            print("  %4d  %s" % (count, kind))
    skills = read_log(SKILL_LOG, since)
    print("Skill calls, last %d days: %d" % (days, len(skills)))
    counts = {}
    for record in skills:
        name = record.get("skill")
        if isinstance(name, str):
            main, sub = counts.get(name, (0, 0))
            counts[name] = (main, sub + 1) if record.get("subagent") else (main + 1, sub)
    for name, (main, sub) in sorted(counts.items(), key=lambda x: (-(x[1][0] + x[1][1]), x[0])):
        print("  %4d  %s%s" % (main + sub, name, " (%d in subagents)" % sub if sub else ""))
    return 0


HANDLERS = {
    "SessionStart": on_session_start,
    "UserPromptSubmit": on_prompt,
    "PreToolUse": on_skill,
    "Stop": on_stop,
}


def main(argv):
    if argv[:1] == ["--report"]:
        days = 7
        if len(argv) == 2 and argv[1].isdigit() and int(argv[1]) > 0:
            days = int(argv[1])
        elif len(argv) != 1:
            print("usage: rule-watch.py --report [DAYS]", file=sys.stderr)
            return 2
        return report(days)
    if os.environ.get("UZUN_GOREV") == "1":  # a section of the long-task CLI: nobody reads its answers
        return 0
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        log_error("stdin is not JSON")
        return 0
    if not isinstance(payload, dict):
        return 0
    handler = HANDLERS.get(payload.get("hook_event_name"))
    session = payload.get("session_id")
    if handler is None or not isinstance(session, str) or not SESSION_RX.match(session):
        return 0
    try:
        handler(payload, session)
    except Exception as error:  # A hook must never fail the session.
        log_error("%s: %s: %s" % (payload.get("hook_event_name"), type(error).__name__, error))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
