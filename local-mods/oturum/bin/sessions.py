#!/usr/bin/env python3
"""List Claude sessions and the metadata of their last handoff notes.

Python 3 standard library only. It changes no session, note or setting. It writes one file: the
scan results of the transcripts, <config>/oturum-cache.json (see load_cache).

Usage:
  sessions.py --json [--days N]        This machine as JSON (default 3 days).
  sessions.py --text [--days N]        This machine as Markdown tables.
  sessions.py --all [--json] [--days N]
  sessions.py --all --text [--days N]  This machine and each machine in
                                       <repo>/local/machines.md (SSH).

--all runs "sessions.py --json" on the other machines over SSH, in parallel.
It uses BatchMode, so a machine that needs a password shows up as an error.
Exit code is 0 even when one machine fails. The failure is in the output.
"""

import argparse
import calendar
import collections
import concurrent.futures
import datetime
import glob
import hashlib
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import tempfile
import time

try:
    import content_search
except ImportError:  # an install without the search module: only --search fails
    content_search = None

SCRIPT = os.path.abspath(__file__)
# Turkey time is UTC+3 all year.
TR_OFFSET = 10800
DEFAULT_DAYS = 3
READ_FIRST_JSON = 200
# Seconds for one machine. The pane stops a search after 150 s and the list after 90 s
# (register.tsx SEARCH_TIMEOUT_MS and TIMEOUT_MS). The list limit is lower, so that one slow
# machine is an error row: before 2026-12-27 it was 120 s and the pane lost every machine.
SSH_TIMEOUT = 120
LIST_SSH_TIMEOUT = 75
# Seconds to wait for the connection to a machine. A machine that is off holds up every /oturum
# this long (10 s before 2026-12-27, user decision). A machine that is on answered in 0.1 s.
CONNECT_TIMEOUT = 3
MACHINE_PATTERN = re.compile(r"^- (.+): `ssh ([^`]+)`, repo yolu `([^`]+)`")

CUSTOM_TITLE = re.compile(rb'"customTitle"\s*:\s*"((?:[^"\\]|\\.)*)"')
AI_TITLE = re.compile(rb'"aiTitle"\s*:\s*"((?:[^"\\]|\\.)*)"')
CWD = re.compile(rb'"cwd"\s*:\s*"((?:[^"\\]|\\.)*)"')
# The UTC time of a record, to the second. The first one is the start of the transcript.
TIMESTAMP = re.compile(rb'"timestamp"\s*:\s*"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)')
BRANCH = re.compile(rb'"gitBranch"\s*:\s*"((?:[^"\\]|\\.)*)"')
# The organization (Claude account) the session was started with.
ORG = re.compile(rb'"credential_org"\s*,\s*"organizationUuid"\s*:\s*"([A-Za-z0-9-]{8,64})"')
# Subagent and teammate sessions: "agent-a9" and the like. They are not shown.
AGENT_TITLE = re.compile(r"^agent-[0-9a-f]+$")
# How the session was started: "claude-desktop", "cli", "sdk-py", "sdk-cli" (claude -p) ...
ENTRYPOINT = re.compile(rb'"entrypoint"\s*:\s*"([^"\\]*)"')
# A program started these sessions with the Agent SDK or claude -p (for example a Slack bot).
# They are not shown, only counted. On 2026-12-01 a machine had 259 of them in 7 days, none
# with a handoff.
BOT_PREFIX = "sdk-"
# The entrypoint is in the first records: by line 7 in 1,000 transcripts (2026-12-01). A file
# without it in this many lines counts as not a bot.
BOT_HEAD_LINES = 50
ACCOUNT_LINE = re.compile(r"^- ([A-Za-z0-9-]{8,64}):\s*(.+?)\s*$")
# At most this many sessions in the text for the slash command. The pane shows all.
MAX_TEXT = 15
# A session that went on this long after its handoff was written gets a warning.
STALE_AFTER = 600

# Content search: at most this many rows in the pane, newest match first.
SEARCH_LIMIT = 30
SOURCE_ORDER = ("transcript", "not", "detay", "döküm", "memory")
SEARCH_TEXT_LIMIT = 15
OLD_SCRIPT = "sessions.py eski, --search yok. Kurulumu güncelle."
NO_SEARCH_MODULE = "content_search.py yok. Kurulumu güncelle."


# ---------------------------------------------------------------- paths


def config_dir():
    value = os.environ.get("CLAUDE_CONFIG_DIR")
    if value:
        return os.path.expanduser(value)
    return os.path.join(os.path.expanduser("~"), ".claude")


def repo_dir(cfg):
    """Repo folder: env, then the @.../AGENTS.md line in CLAUDE.md, then the script's place."""
    value = os.environ.get("AI_AGENT_RULES_DIR")
    if value:
        return os.path.expanduser(value)
    try:
        with open(os.path.join(cfg, "CLAUDE.md"), encoding="utf-8", errors="replace") as handle:
            for line in handle:
                match = re.match(r"^\s*@(.+)/AGENTS\.md\s*$", line)
                if match:
                    return os.path.expanduser(match.group(1).strip())
    except OSError:
        pass
    guess = SCRIPT
    for _ in range(4):
        guess = os.path.dirname(guess)
    if os.path.isfile(os.path.join(guess, "AGENTS.md")):
        return guess
    return None


def short_host():
    return socket.gethostname().split(".")[0] or "unknown"


# ---------------------------------------------------------------- transcripts


def decode(raw):
    """Decode the inside of a JSON string literal. Return None on failure."""
    try:
        return json.loads('"' + raw.decode("utf-8", "replace") + '"')
    except ValueError:
        return None


# What scan_transcript answers for a file it cannot read, and for one without records.
EMPTY_SCAN = [None, None, None, None, None, None, False, None, None, []]


def scan_transcript(path):
    """Return (customTitle, aiTitle, cwd, gitBranch, organization id, first activity, has prompt,
    start cwd, last record, last prompts). The first five are the newest value or None. Last record is the
    epoch of the newest record time: a session end or /clear appends a cost record without a time,
    so the file time can be minutes or days later than the last real activity. Start cwd is the first cwd: the
    folder the session was opened in. A session can move to a subfolder (for example .claude),
    and the handoff is still in the start folder. First activity is the epoch of the first
    record time or None. After /clear the Desktop app goes on in a new transcript: the panel
    pairs the old one with the new one by this time. Has prompt is True when the user typed at
    least one prompt: a session without one has nothing to write a handoff about. Last prompts
    is the list of the last PROMPT_KEEP prompts the user typed, oldest first, each cut."""
    custom = ai = cwd = branch = org = first = start = last = None
    prompt = False
    typed = collections.deque(maxlen=PROMPT_KEEP)
    try:
        with open(path, "rb") as handle:
            for line in handle:
                if b'"user"' in line and b'"tool_result"' not in line:
                    record = user_record(line.decode("utf-8", "replace"))
                    prompt = prompt or is_prompt(record)
                    text = typed_text(record)
                    if text:
                        typed.append(text)
                if b'"timestamp"' in line:
                    match = TIMESTAMP.search(line)
                    if match:
                        try:
                            stamp = calendar.timegm(time.strptime(match.group(1).decode(), "%Y-%m-%dT%H:%M:%S"))
                        except ValueError:
                            stamp = None
                        if stamp is not None:
                            first = first if first is not None else stamp
                            last = stamp if last is None else max(last, stamp)
                if b'"customTitle"' in line:
                    match = CUSTOM_TITLE.search(line)
                    if match:
                        custom = decode(match.group(1)) or custom
                if b'"aiTitle"' in line:
                    match = AI_TITLE.search(line)
                    if match:
                        ai = decode(match.group(1)) or ai
                if b'"cwd"' in line:
                    match = CWD.search(line)
                    if match:
                        cwd = decode(match.group(1)) or cwd
                        start = start or cwd
                if b'"gitBranch"' in line:
                    match = BRANCH.search(line)
                    if match:
                        branch = decode(match.group(1)) or branch
                if b'credential_org' in line:
                    match = ORG.search(line)
                    if match:
                        org = decode(match.group(1)) or org
    except OSError:
        return tuple(EMPTY_SCAN[:-1]) + ([],)
    return custom, ai, cwd, branch, org, first, prompt, start, last, list(typed)


def is_bot(path):
    """True when the first entrypoint in the head of the transcript starts with BOT_PREFIX.
    Only the head is read, so a bot costs much less than a full scan."""
    try:
        with open(path, "rb") as handle:
            for number, line in enumerate(handle):
                if number >= BOT_HEAD_LINES:
                    return False
                if b'"entrypoint"' in line:
                    match = ENTRYPOINT.search(line)
                    if match:
                        return match.group(1).decode("utf-8", "replace").startswith(BOT_PREFIX)
    except OSError:
        pass
    return False


# User records that are not something the user typed: command output and caveats.
COMMAND_PREFIXES = ("<command-name>", "<command-message>", "<local-command-")


def user_record(line):
    """The user record of a transcript line, or None (not JSON, another type, meta)."""
    try:
        record = json.loads(line)
    except ValueError:
        return None
    if not isinstance(record, dict) or record.get("type") != "user" or record.get("isMeta"):
        return None
    return record


def text_blocks(record):
    """The text blocks of a user record: the content itself, or the text parts of its list."""
    content = (record.get("message") or {}).get("content")
    if isinstance(content, list):
        content = [b.get("text") for b in content if isinstance(b, dict) and b.get("type") == "text"]
    else:
        content = [content]
    return [text for text in content if isinstance(text, str)]


def is_prompt(record):
    """True when a user record (user_record) is a prompt the user typed (not a command, a tool
    result or meta)."""
    if record is None:
        return False
    texts = text_blocks(record)
    if not texts or not texts[0].strip():
        return False
    return not texts[0].lstrip().startswith(COMMAND_PREFIXES)


# How many of the last prompts a session row carries, and the length each is cut to. The pane
# compares them with the name of a Remote Control peer that no session title matches, and shows
# the last one in a candidate line. A prompt can hold a secret: it is cut, it is not in the
# Markdown of the slash command, and the pane shows it nowhere else.
PROMPT_KEEP = 3
PROMPT_CHARS = 200
REMINDER = re.compile(r"\A\s*<system-reminder>.*?</system-reminder>", re.S)


def clip(text, limit):
    """text on one line, at most limit characters. A cut text ends with an ellipsis."""
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def typed_text(record):
    """What the user typed in a user record (user_record), cut, or None. A subagent prompt, a
    summary after a compaction and a record of another origin (a task note) are not typed. The
    first text block that is left after the reminders at its start counts. A block that starts
    with a tag (a command, a task note, pasted content) or an interrupt mark does not count.
    On 2026-12-22, 150 transcripts had 1,452 user records: 808 plain, 326 with a reminder first,
    193 task notes, 68 commands, 19 pasted."""
    if record is None or record.get("isSidechain") or record.get("isCompactSummary"):
        return None
    origin = record.get("origin")
    if isinstance(origin, dict) and origin.get("kind") != "human":
        return None
    for text in text_blocks(record):
        while True:
            rest = REMINDER.sub("", text, count=1)
            if rest == text:
                break
            text = rest
        text = text.strip()
        if text and not text.startswith(("<", "[Request interrupted")):
            return clip(text, PROMPT_CHARS)
    return None


# ---------------------------------------------------------------- handoffs


_DIR_CACHE = {}


def is_dir(path):
    """os.path.isdir with a cache. A missing folder makes every path under it missing
    without another file system call. On macOS each check of a /home/... path costs
    about 20 ms (automount), and the Mac keeps the transcripts of SSH sessions whose
    folders are on another machine: without the cache /oturum spent ~9 s on such checks."""
    path = os.path.normpath(path)
    if path in _DIR_CACHE:
        return _DIR_CACHE[path]
    parent = os.path.dirname(path)
    if parent != path and not is_dir(parent):
        _DIR_CACHE[path] = False
        return False
    result = os.path.isdir(path)
    _DIR_CACHE[path] = result
    return result


def handoff_dirs(cwd):
    dirs = [os.path.join(cwd, ".claude")]
    marker = "/.claude/worktrees/"
    index = cwd.find(marker)
    if index >= 0:
        dirs.append(cwd[:index] + "/.claude")
    return dirs


def read_head(path, limit=65536):
    with open(path, encoding="utf-8", errors="replace") as handle:
        return handle.read(limit)


def parse_handoff(text):
    """Return (title, readFirst). Either can be None."""
    lines = text.splitlines()
    title = None
    for line in lines:
        if line.strip():
            title = line.strip()
            if title.startswith("# "):
                title = title[2:].strip()
            break
    read_first = None
    for index, line in enumerate(lines):
        if re.match(r"^##\s+READ FIRST\b", line.strip(), re.IGNORECASE):
            for follow in lines[index + 1:]:
                if follow.strip():
                    read_first = follow.strip()[:READ_FIRST_JSON]
                    break
            break
    return title, read_first


def find_handoff(cfg, cwd, session_id, start=None):
    if not cwd and not start:
        return None
    found = []
    safe = glob.escape(session_id)
    dirs = []
    for base in (cwd, start):
        for folder in handoff_dirs(base) if base else []:
            if folder not in dirs:
                dirs.append(folder)
    for folder in dirs:
        if not is_dir(folder):
            continue
        patterns = [
            os.path.join(glob.escape(folder), "*-handoff-%s.md" % safe),
            os.path.join(glob.escape(folder), "handoff-%s.md" % safe),
        ]
        for pattern in patterns:
            for path in glob.glob(pattern):
                try:
                    found.append((os.stat(path).st_mtime, path))
                except OSError:
                    continue
    if not found:
        return None
    found.sort(reverse=True)
    written, path = found[0]
    title = read_first = None
    try:
        title, read_first = parse_handoff(read_head(path))
    except OSError:
        pass
    detail = path[:-3] + ".detay.md"
    dump = os.path.join(
        cfg, "handoff-dumps", os.path.basename(path)[:-3] + ".transcript.md"
    )
    return {
        "path": path,
        "prompt": handoff_prompt(path),
        "writtenAt": int(written),
        "title": title,
        "readFirst": read_first,
        "detail": {"path": detail, "exists": os.path.isfile(detail)},
        "dump": {"path": dump, "exists": os.path.isfile(dump)},
    }


def session_folder(cwd):
    """The folder to open a new session in: the main repo for a worktree session."""
    if not cwd:
        return None
    marker = "/.claude/worktrees/"
    index = cwd.find(marker)
    return cwd[:index] if index > 0 else cwd


def handoff_prompt(path):
    """The prompt the user gives another session to go on with this handoff."""
    return (
        "Önceki oturumun işine devam ediyorum. %s devir notunu ve bağlı detay notunu "
        "tamamen oku. Açık görünen her işin bitmediğini git log ve dosyalarla doğrula. "
        "READ FIRST bölümünü özetle ve onayımı bekle." % path
    )


# ---------------------------------------------------------------- live sessions


def process_starts(pids):
    """The start mark of each running pid, in the form the live-session registry writes it as
    procStart: on Linux the start time in clock ticks (field 22 of /proc/<pid>/stat), on macOS
    the `ps -o lstart=` time in UTC. Return {pid: mark} for the pids that run, or None when this
    machine cannot say. Verified 2026-12-14 on the Mac and on Platform."""
    pids = sorted({pid for pid in pids if isinstance(pid, int) and pid > 0})
    starts = {}
    if os.path.isfile("/proc/self/stat"):
        for pid in pids:
            try:
                with open("/proc/%d/stat" % pid, encoding="utf-8", errors="replace") as handle:
                    mark = stat_start(handle.read())
            except OSError:
                continue
            if mark:
                starts[pid] = mark
        return starts
    if not pids:
        return starts
    try:
        done = subprocess.run(
            ["ps", "-o", "pid=", "-o", "lstart=", "-p", ",".join(str(pid) for pid in pids)],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=10,
            env=dict(os.environ, TZ="UTC", LC_ALL="C"),
        )
    except Exception:
        return None
    # ps exits 1 when one of the pids does not run, and still prints the others. Nothing
    # printed and an error: the caller checks each pid with kill(0) instead.
    starts = ps_starts(done.stdout)
    if not starts and done.returncode != 0:
        return None
    return starts


def stat_start(text):
    """The start time in clock ticks from the text of /proc/<pid>/stat (field 22), or None.
    The command name in field 2 can hold spaces and ")", so the fields after the last ")" count."""
    fields = text[text.rfind(")") + 2:].split()
    return fields[19] if len(fields) > 19 else None


def ps_starts(stdout):
    """{pid: start} from the output of `ps -o pid= -o lstart=`, spaces made single."""
    starts = {}
    for line in stdout.splitlines():
        parts = line.split()
        if len(parts) > 1 and parts[0].isdigit():
            starts[int(parts[0])] = " ".join(parts[1:])
    return starts


# The start marks process_starts can compare: clock ticks (Linux) or a C locale lstart (macOS).
KNOWN_MARK = re.compile(
    r"^(\d+|(Mon|Tue|Wed|Thu|Fri|Sat|Sun) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) "
    r"\d{1,2} \d\d:\d\d:\d\d \d{4})$"
)
# A registry write this long after the last write of its transcript means that the process
# writes another transcript now (for example after /clear, if the registry still names the old
# one: not verified). Such a mark is not trusted (seen 2026-12-14: write and file time match).
LIVE_TRUST_S = 600


def live_sessions(cfg):
    """The transcripts that a running Claude Code process holds now, from the live-session
    registry <config>/sessions/<pid>.json (the file of a killed process stays, so the pid must
    run and its start mark must match). Return {sessionId: {"name", "host", "updatedAt"}}: name
    is the session name, host the Desktop app's session id (local_...), updatedAt the epoch
    seconds of the last registry write. The panel pairs a live peer with this transcript."""
    entries = []
    for path in glob.glob(os.path.join(glob.escape(cfg), "sessions", "*.json")):
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        sid, pid = data.get("sessionId"), data.get("pid")
        if isinstance(sid, str) and sid and isinstance(pid, int) and not isinstance(pid, bool) and pid > 0:
            entries.append(data)
    starts = process_starts([data["pid"] for data in entries])
    live = {}
    for data in entries:
        pid = data["pid"]
        mark = data.get("procStart")
        mark = " ".join(str(mark).split()) if mark is not None else None
        if starts is None:
            try:
                os.kill(pid, 0)
            except PermissionError:
                pass
            except OSError:
                continue
        elif mark is None or not KNOWN_MARK.match(mark) or starts.get(pid) != mark:
            # The pid does not run, another program got it, or the mark cannot be compared (no
            # mark, another locale, a new Claude Code). The pane then pairs by title as before
            # this check. All 15 running entries had a known mark (2026-12-14, Mac and Platform).
            continue
        name, host, updated = data.get("name"), data.get("hostSessionId"), data.get("updatedAt")
        item = {
            "name": name if isinstance(name, str) and name else None,
            "host": host if isinstance(host, str) and host else None,
            "updatedAt": int(updated / 1000) if isinstance(updated, (int, float)) and not isinstance(updated, bool) else None,
        }
        old = live.get(data["sessionId"])
        if old is None or (item["updatedAt"] or 0) > (old["updatedAt"] or 0):
            live[data["sessionId"]] = item
    return live


def trusted_live(item, mtime):
    """item, or None when its registry write is more than LIVE_TRUST_S after the file time."""
    if item and item.get("updatedAt") and item["updatedAt"] > mtime + LIVE_TRUST_S:
        return None
    return item


# ---------------------------------------------------------------- scan cache

# The pane reads the list every 10 s after a bulk request, and a read of 7 days took 7 s
# (2026-12-27, 122 sessions), most of it for transcripts that did not change. So the scan result
# of a transcript is kept with the size and time of its file. The file holds titles, folders and
# the last prompts (cut), all copied from the transcripts: only the user can read it, and an entry
# leaves it when its transcript is deleted or older than CACHE_KEEP_S.
CACHE_NAME = "oturum-cache.json"
# The widest window of the pane (register.tsx DAY_OPTIONS).
CACHE_KEEP_S = 30 * 86400
# The result kept for a bot session (is_bot).
BOT_MARK = "bot"


def script_mark():
    """A mark of this script's text, or None. A cache of another version is not used: a change of
    the scan makes the old results wrong."""
    try:
        with open(SCRIPT, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def load_cache(cfg, mark):
    """{transcript path: [size, time in ns, scan result or BOT_MARK]} from <config>/CACHE_NAME.
    Empty when there is no such file, it is broken or another version of the script wrote it."""
    try:
        with open(os.path.join(cfg, CACHE_NAME), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    if not mark or not isinstance(data, dict) or data.get("script") != mark:
        return {}
    files = data.get("files")
    if not isinstance(files, dict):
        return {}
    return {path: entry for path, entry in files.items() if is_cache_entry(entry)}


def is_cache_entry(entry):
    if not isinstance(entry, list) or len(entry) != 3:
        return False
    result = entry[2]
    return result == BOT_MARK or (isinstance(result, list) and len(result) == len(EMPTY_SCAN))


def save_cache(cfg, mark, files):
    """Replace the cache file in one step. A failure costs only the time of the next scan."""
    if not mark:
        return
    temp = None
    try:
        # mkstemp makes the file with mode 600.
        handle, temp = tempfile.mkstemp(prefix=CACHE_NAME + ".", dir=cfg)
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump({"script": mark, "files": files}, out)
        os.replace(temp, os.path.join(cfg, CACHE_NAME))
    except OSError:
        if temp:
            try:
                os.unlink(temp)
            except OSError:
                pass


def scan_entry(path, info, old):
    """The cache entry of a transcript: old when the file did not change since, else a new scan."""
    if old and old[0] == info.st_size and old[1] == info.st_mtime_ns:
        return old
    result = BOT_MARK if is_bot(path) else list(scan_transcript(path))
    return [info.st_size, info.st_mtime_ns, result]


# ---------------------------------------------------------------- collect


def collect_local(days):
    cfg = config_dir()
    now = time.time()
    cutoff = now - days * 86400
    mark = script_mark()
    cached = load_cache(cfg, mark)
    keep = {}
    try:
        live = live_sessions(cfg)
    except Exception:
        live = {}
    sessions = []
    # Bots in the window by file time. The last record is not read for them.
    bots = 0
    for path in glob.glob(os.path.join(glob.escape(cfg), "projects", "*", "*.jsonl")):
        try:
            info = os.stat(path)
            entry = cached.get(path)
            if info.st_mtime >= cutoff:
                entry = scan_entry(path, info, entry)
            # An empty result can be a file that could not be read this time.
            if entry and entry[2] != EMPTY_SCAN and info.st_mtime >= now - CACHE_KEEP_S:
                keep[path] = entry
            if info.st_mtime < cutoff:
                continue
            if entry[2] == BOT_MARK:
                bots += 1
                continue
            session_id = os.path.basename(path)[: -len(".jsonl")]
            custom, ai, cwd, branch, org, first, prompt, start, last, typed = entry[2]
            # The window counts the last real activity, not a later cost record.
            if last is not None and last < cutoff:
                continue
            if AGENT_TITLE.match(custom or ai or ""):
                continue
            handoff = None
            try:
                handoff = find_handoff(cfg, cwd, session_id, start)
            except Exception:
                handoff = None
            sessions.append(
                {
                    "sessionId": session_id,
                    "title": custom or ai,
                    "cwd": cwd,
                    "startCwd": start,
                    "folder": session_folder(start or cwd),
                    "project": os.path.basename((cwd or "").rstrip("/")) or None,
                    "gitBranch": branch,
                    "orgId": org,
                    "lastActivity": int(info.st_mtime),
                    "firstActivity": first,
                    "lastRecord": last,
                    "hasPrompt": prompt,
                    # The last prompts the user typed, oldest first, each cut (typed_text).
                    "lastPrompts": typed,
                    "sizeBytes": info.st_size,
                    # The transcript file on this machine: a transfer text names it when the
                    # session has no handoff.
                    "transcript": path,
                    "handoff": handoff,
                    # The running process of this transcript (live_sessions), or None.
                    "live": trusted_live(live.get(session_id), info.st_mtime),
                    # False for a remote session whose transcript the app keeps here too.
                    "cwdExists": bool(cwd) and is_dir(cwd),
                }
            )
        except Exception:
            continue
    if keep != cached:
        save_cache(cfg, mark, keep)
    sessions.sort(key=lambda item: item["lastActivity"], reverse=True)
    return {"host": short_host(), "generated": int(time.time()), "sessions": sessions, "botsHidden": bots}


# ---------------------------------------------------------------- machines


def parse_machines(text):
    """Return (machines, notes). A machine is (name, ssh_args, repo_path)."""
    machines = []
    notes = []
    for line in text.splitlines():
        match = MACHINE_PATTERN.match(line)
        if match:
            machines.append((match.group(1), match.group(2), match.group(3)))
        elif line.startswith("- "):
            notes.append("local/machines.md: bu satır makine satırı değil: " + line)
    return machines, notes


def remote_cd_path(path):
    if path == "~":
        return '"$HOME"'
    if path.startswith("~/"):
        return '"$HOME"/' + shlex.quote(path[2:])
    return shlex.quote(path)


def run_remote(machine, args, timeout=SSH_TIMEOUT):
    """Run sessions.py with args on a machine over SSH. Return (data, error): data is the
    last output line that starts with "{", decoded, or None with a short error."""
    name, ssh_args, repo_path = machine
    command = "cd %s && python3 local-mods/oturum/bin/sessions.py %s" % (remote_cd_path(repo_path), args)
    argv = ["ssh", "-n", "-o", "BatchMode=yes", "-o", "ConnectTimeout=%d" % CONNECT_TIMEOUT]
    argv += shlex.split(ssh_args)
    argv.append(command)
    try:
        done = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return None, "ssh timeout (%d s)" % timeout
    except Exception as error:
        return None, str(error).splitlines()[0] if str(error) else type(error).__name__
    if done.returncode != 0:
        if "unrecognized arguments" in done.stderr and "--search" in done.stderr:
            return None, OLD_SCRIPT
        lines = [line for line in done.stderr.splitlines() if line.strip()]
        return None, lines[0].strip() if lines else "exit code %d" % done.returncode
    data = None
    for line in reversed(done.stdout.splitlines()):
        if line.startswith("{"):
            try:
                data = json.loads(line)
            except ValueError:
                data = None
            break
    if not isinstance(data, dict):
        return None, "çıktı JSON değil"
    return data, None


def fetch_remote(machine, days):
    result = {"name": machine[0], "host": None, "ok": False, "error": None, "sessions": [], "botsHidden": 0}
    data, error = run_remote(machine, "--json --days %d" % days, LIST_SSH_TIMEOUT)
    if error is None and not isinstance(data.get("sessions"), list):
        error = "çıktı JSON değil"
    if error:
        result["error"] = error
        return result
    result["ok"] = True
    result["host"] = data.get("host")
    result["sessions"] = data["sessions"]
    # An older script on that machine sends no count.
    result["botsHidden"] = int_or_none(data.get("botsHidden")) or 0
    return result


def local_name(host):
    """The name of this machine in the output: "Mac (bu makine)" on macOS."""
    return "%s (bu makine)" % ("Mac" if sys.platform == "darwin" else host)


def load_accounts(repo):
    """Read <repo>/local/accounts.md: lines "- <organization id>: <name>"."""
    names = {}
    if not repo:
        return names
    try:
        with open(os.path.join(repo, "local", "accounts.md"), encoding="utf-8", errors="replace") as handle:
            for line in handle:
                match = ACCOUNT_LINE.match(line.strip())
                if match:
                    names[match.group(1)] = match.group(2)
    except OSError:
        pass
    return names


def add_accounts(machines, names):
    """Give each session the account name of its organization id, or None."""
    for machine in machines:
        for item in machine.get("sessions") or []:
            item["account"] = names.get(item.get("orgId") or "")


def load_machines():
    """The machines of local/machines.md and notes about the file. Return (machines, notes)."""
    notes = []
    repo = repo_dir(config_dir())
    machines_file = os.path.join(repo, "local", "machines.md") if repo else None
    machines = []
    if machines_file and os.path.isfile(machines_file):
        try:
            with open(machines_file, encoding="utf-8", errors="replace") as handle:
                machines, notes = parse_machines(handle.read())
        except OSError as error:
            notes.append("local/machines.md okunamadı: %s" % error)
    else:
        notes.append(
            "local/machines.md yok, yalnız bu makine gösteriliyor. Örnek: local.example/machines.md"
        )
    return machines, notes


def collect_all(days):
    """This machine and the machines of local/machines.md, at the same time."""
    machines, notes = load_machines()
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(8, len(machines)))) as pool:
        futures = [pool.submit(fetch_remote, machine, days) for machine in machines]
        local = collect_local(days)
        remote = [future.result() for future in futures]
    machines_out = [
        {
            "name": local_name(local["host"]),
            "host": local["host"],
            "ok": True,
            "error": None,
            "sessions": local["sessions"],
            "botsHidden": local["botsHidden"],
        }
    ]
    machines_out.extend(remote)
    drop_copies(machines_out)
    return {"generated": local["generated"], "machines": machines_out, "notes": notes}


def drop_copies(machines_out, field="sessions"):
    """Keep one row per session: the machine whose disk holds the session's folder.

    The Desktop app keeps the transcript of an SSH session on this machine too, so the
    same session id can come from two machines. A row whose cwd does not exist on its
    machine goes when another machine has the same session with an existing cwd. field is
    "sessions" for the session list and "results" for the content search. Rows without a
    session id (memory files) always stay.
    """
    owned = set()
    for machine in machines_out:
        for item in machine.get(field) or []:
            if item.get("cwdExists") and item.get("sessionId"):
                owned.add(item.get("sessionId"))
    for machine in machines_out:
        rows = machine.get(field) or []
        machine[field] = [
            item
            for item in rows
            if item.get("cwdExists", True) or item.get("sessionId") not in owned
        ]


# ---------------------------------------------------------------- search


def under(path, folder):
    """True when path is folder or inside it."""
    folder = folder.rstrip("/")
    return path == (folder or "/") or path.startswith(folder + "/")


def note_folder(path):
    """The project folder of a note in <project>/.claude, else None."""
    parent = os.path.dirname(path)
    return os.path.dirname(parent) if os.path.basename(parent) == ".claude" else None


def note_folders_outside(cfg, home):
    """handoff_dirs() of each project folder that is not under home: the walk of home does not
    see them. One transcript head per project is read: its first cwd is the start folder."""
    dirs = []
    for project in sorted(glob.glob(os.path.join(glob.escape(cfg), "projects", "*"))):
        paths = sorted(glob.glob(os.path.join(glob.escape(project), "*.jsonl")))
        cwd = content_search.first_cwd(paths[-1]) if paths else None
        if not cwd or under(cwd, home):
            continue
        for folder in handoff_dirs(cwd):
            if folder not in dirs and is_dir(folder):
                dirs.append(folder)
    return dirs


def new_search_row(session_id):
    return {
        "kind": "session",
        "sessionId": session_id,
        "title": None,
        "cwd": None,
        "folder": None,
        "orgId": None,
        "lastMatch": None,
        "matches": 0,
        "sources": [],
        "excerpt": None,
        "handoff": None,
        "cwdExists": True,
    }


def add_hit(row, source, hit):
    """Add the hit of one source to a row. The newest hit gives the excerpt. The transcript
    comes first, so on a tie a note wins over it."""
    row["matches"] += hit["matches"]
    if source not in row["sources"]:
        row["sources"].append(source)
        row["sources"].sort(key=SOURCE_ORDER.index)
    when = hit.get("lastMatch") or 0
    best = row["lastMatch"] or 0
    if row["excerpt"] is None or when > best or (when == best and source != "transcript"):
        row["excerpt"] = hit["excerpt"]
    row["lastMatch"] = max(best, when) or None


def search_local(words, workers=None):
    """Search this machine: transcripts, handoff notes, dumps and memory files. Return
    {"host", "results", "count", "unreadable"}: the newest SEARCH_LIMIT rows and the number
    of all rows. Bot sessions and their notes are skipped. A dump is read only when its
    session has no transcript here."""
    cfg = config_dir()
    home = os.path.expanduser("~")
    transcripts = {}
    for path in glob.glob(os.path.join(glob.escape(cfg), "projects", "*", "*.jsonl")):
        session_id = os.path.basename(path)[: -len(".jsonl")]
        # Subagent transcripts (agent-<id>.jsonl) repeat work of their parent session.
        if not session_id.startswith("agent-"):
            transcripts[session_id] = path
    rows = {}
    skipped = set()
    unreadable = 0

    def take_meta(row, meta):
        row["title"] = meta["title"]
        row["cwd"] = meta["cwd"]
        row["folder"] = session_folder(meta["startCwd"] or meta["cwd"])
        row["orgId"] = meta["orgId"]

    paths = sorted(transcripts.values())
    for path, hit in zip(paths, content_search.scan_many(paths, words, workers)):
        if not hit:
            continue
        if hit.get("unreadable"):
            unreadable += 1
            continue
        session_id = os.path.basename(path)[: -len(".jsonl")]
        if AGENT_TITLE.match(hit["title"] or ""):
            skipped.add(session_id)
            continue
        row = rows.setdefault(session_id, new_search_row(session_id))
        take_meta(row, hit)
        add_hit(row, "transcript", hit)

    roots = [home] if under(cfg, home) else [home, cfg]
    notes = content_search.find_notes(roots, cfg, note_folders_outside(cfg, home))
    newest = {}
    for kind, path, session_id in notes:
        if kind != "not":
            continue
        try:
            written = os.stat(path).st_mtime
        except OSError:
            continue
        if session_id not in newest or written > newest[session_id][0]:
            newest[session_id] = (written, path)

    def text_hit(source, path, session_id):
        nonlocal unreadable
        hit = content_search.scan_text_file(path, words)
        if not hit:
            return
        if hit.get("unreadable"):
            unreadable += 1
            return
        if session_id not in rows:
            meta = None
            if session_id in transcripts:
                meta = content_search.transcript_meta(transcripts[session_id])
                if meta and (meta["bot"] or AGENT_TITLE.match(meta["title"] or "")):
                    skipped.add(session_id)
                    return
            row = rows.setdefault(session_id, new_search_row(session_id))
            if meta:
                take_meta(row, meta)
        row = rows[session_id]
        if row["folder"] is None:
            row["folder"] = note_folder(path)
        add_hit(row, source, hit)

    for kind, path, session_id in notes:
        if session_id not in skipped:
            text_hit(kind, path, session_id)
    for session_id, dump_paths in content_search.find_dumps(cfg).items():
        if session_id in transcripts or session_id in skipped:
            continue
        for path in dump_paths:
            text_hit("döküm", path, session_id)

    for session_id, row in rows.items():
        if session_id in newest:
            path = newest[session_id][1]
            row["handoff"] = {"path": path, "prompt": handoff_prompt(path)}
            if not row["title"]:
                try:
                    row["title"] = parse_handoff(read_head(path))[0]
                except OSError:
                    pass
        if not row["title"]:
            row["title"] = session_id[:8]
        row["cwdExists"] = is_dir(row["cwd"]) if row["cwd"] else True

    for path in sorted(glob.glob(os.path.join(glob.escape(cfg), "projects", "*", "memory", "*.md"))):
        hit = content_search.scan_text_file(path, words)
        if not hit:
            continue
        if hit.get("unreadable"):
            unreadable += 1
            continue
        rows[path] = {
            "kind": "memory",
            "path": path,
            "title": content_search.memory_title(path),
            "folder": None,
            "orgId": None,
            "lastMatch": hit["lastMatch"],
            "matches": hit["matches"],
            "sources": ["memory"],
            "excerpt": hit["excerpt"],
            "handoff": None,
            "cwdExists": True,
        }
    ordered = sorted(rows.values(), key=lambda r: (r["lastMatch"] or 0, r["title"] or ""), reverse=True)
    return {"host": short_host(), "results": ordered[:SEARCH_LIMIT], "count": len(ordered), "unreadable": unreadable}


def fetch_remote_search(machine, query):
    """Search one machine over SSH. The query goes as --search=<query>, so a query that starts
    with "-" is not read as an option."""
    result = {"name": machine[0], "host": None, "ok": False, "error": None, "results": [], "count": 0, "unreadable": 0}
    data, error = run_remote(machine, "--search=%s --json" % shlex.quote(query))
    if error is None and data.get("error"):
        error = str(data["error"])
    if error is None and not isinstance(data.get("results"), list):
        error = "çıktı JSON değil"
    if error:
        result["error"] = error
        return result
    machines = data.get("machines") if isinstance(data.get("machines"), list) else []
    own = machines[0] if machines and isinstance(machines[0], dict) else {}
    result["ok"] = True
    result["host"] = own.get("host")
    result["results"] = data["results"]
    result["count"] = int_or_none(own.get("count")) or len(data["results"])
    result["unreadable"] = int_or_none(own.get("unreadable")) or 0
    return result


def search_entry(local):
    """The search result of this machine in the shape of a remote one."""
    return {
        "name": local_name(local["host"]),
        "host": local["host"],
        "ok": True,
        "error": None,
        "results": local["results"],
        "count": local["count"],
        "unreadable": local["unreadable"],
    }


def merge_copies(machines_out):
    """Join a transcript copy into the note row of the same session on another machine.

    The Desktop app keeps the transcript of an SSH session on this machine too. When the
    transcript on the SSH machine is gone (Linux machines delete old transcripts), only the
    note row stays there: it has no cwd, account or session title. The copy has them, but
    its folder is not on its machine. The note row takes the copy's transcript matches,
    account, title and cwd. drop_copies() then removes the copy."""
    by_id = {}
    for machine in machines_out:
        for row in machine.get("results") or []:
            if row.get("kind") == "session" and row.get("sessionId"):
                by_id.setdefault(row["sessionId"], []).append(row)
    for rows in by_id.values():
        homes = [r for r in rows if not r.get("cwd") and r.get("cwdExists", True)]
        copies = [r for r in rows if r.get("cwd") and r.get("cwdExists") is False]
        if not homes or not copies:
            continue
        home = homes[0]
        for copy in copies:
            if "transcript" not in (copy.get("sources") or []) or "transcript" in home["sources"]:
                continue
            for source in copy["sources"]:
                add_hit(home, source, {"matches": 0, "lastMatch": copy.get("lastMatch"), "excerpt": copy.get("excerpt")})
            home["matches"] += copy.get("matches") or 0
            home["orgId"] = home.get("orgId") or copy.get("orgId")
            home["title"] = copy.get("title") or home.get("title")
            home["cwd"] = copy.get("cwd")
            break


def finish_search(machines_out, notes):
    """Merge the rows of all machines: one row per session, newest match first, at most
    SEARCH_LIMIT. more is True when a machine had more rows than it sent or the merge cut rows."""
    truncated = any(m["ok"] and m["count"] > len(m["results"]) for m in machines_out)
    merge_copies(machines_out)
    drop_copies(machines_out, "results")
    merged = []
    for machine in machines_out:
        for row in machine.pop("results"):
            row["machine"] = machine["name"]
            merged.append(row)
    merged.sort(key=lambda r: (r.get("lastMatch") or 0, r.get("title") or ""), reverse=True)
    return {
        "results": merged[:SEARCH_LIMIT],
        "more": truncated or len(merged) > SEARCH_LIMIT,
        "machines": machines_out,
        "notes": notes,
    }


def search_all(query, words, workers=None):
    """Search this machine and the machines of local/machines.md at the same time."""
    machines, notes = load_machines()
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(8, len(machines)))) as pool:
        futures = [pool.submit(fetch_remote_search, machine, query) for machine in machines]
        local = search_local(words, workers)
        remote = [future.result() for future in futures]
    return finish_search([search_entry(local)] + remote, notes)


def render_search_text(data):
    """Markdown for /oturum ara: a head line, then at most SEARCH_TEXT_LIMIT rows."""
    if data.get("error"):
        return data["error"] + "\n"
    rows = data.get("results") or []
    seconds = ("%.1f" % ((data.get("elapsedMs") or 0) / 1000.0)).replace(".", ",")
    if data.get("more"):
        count = "%d+ sonuç, ilk %d gösteriliyor" % (len(rows), len(rows))
    else:
        count = "%d sonuç" % len(rows)
    out = ['Arama "%s": %s · %s sn' % (data.get("query", ""), count, seconds), ""]
    if not rows:
        out.append("Sonuç yok.")
    for number, row in enumerate(rows[:SEARCH_TEXT_LIMIT], 1):
        parts = [row.get("machine") or "?"]
        if row.get("kind") == "session" and row.get("cwdExists") is False:
            parts.append("klasör bu makinede yok")
        if row.get("kind") == "session":
            parts.append(row.get("account") or "hesap bilinmiyor")
        if row.get("lastMatch"):
            parts.append("son eşleşme %s TR" % tr_datetime(row["lastMatch"]))
        else:
            parts.append("zaman bilinmiyor")
        parts.append("%d eşleşme" % (row.get("matches") or 0))
        parts.append(", ".join(row.get("sources") or []))
        out.append("%d. %s" % (number, row.get("title") or "adsız"))
        out.append("   " + " · ".join(parts))
        if row.get("excerpt"):
            out.append("   Alıntı: " + row["excerpt"])
        if row.get("kind") == "memory" and row.get("path"):
            out.append("   Yol: " + row["path"])
        elif row.get("folder"):
            out.append("   Klasör: " + row["folder"])
        if row.get("handoff"):
            out.append("   Prompt: " + row["handoff"]["prompt"])
    if len(rows) > SEARCH_TEXT_LIMIT:
        out.append("")
        out.append("Panelde %d sonuç var." % len(rows))
    for machine in data.get("machines") or []:
        if not machine.get("ok"):
            out.append("Hata: %s: %s" % (machine.get("name"), machine.get("error") or "bilinmiyor"))
    unreadable = sum(machine.get("unreadable") or 0 for machine in data.get("machines") or [])
    if unreadable:
        out.append("Okunamayan %d dosya." % unreadable)
    for note in data.get("notes") or []:
        out.append("Not: " + note)
    return "\n".join(out) + "\n"


def run_search(query, everywhere, as_text, workers=None):
    """--search: search, then print JSON or the text. Exit code 0 also on a bad query."""
    started = time.time()
    words = []
    data = {"results": [], "more": False, "machines": [], "notes": []}
    if content_search is None:
        data["error"] = NO_SEARCH_MODULE
    else:
        try:
            words = content_search.parse_query(query)
        except ValueError as error:
            data["error"] = str(error)
    if not data.get("error"):
        if everywhere:
            data = search_all(query, words, workers)
        else:
            data = finish_search([search_entry(search_local(words, workers))], [])
    names = load_accounts(repo_dir(config_dir()))
    for row in data["results"]:
        if row.get("kind") == "session":
            row["account"] = names.get(row.get("orgId") or "")
    data.update(generated=int(started), query=query, words=words, elapsedMs=int((time.time() - started) * 1000))
    data["text"] = render_search_text(data)
    if as_text:
        sys.stdout.write(data["text"])
    else:
        print(json.dumps(data, ensure_ascii=False))
    return 0


# ---------------------------------------------------------------- usage


def int_or_none(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def usage_summary(config, names):
    """The last usage reading of each account on this machine, newest first.

    The usage mod writes <config>/usage-feed/feed-<org id>_<account id>.json.
    A file that cannot be read is skipped.
    """
    out = []
    for path in glob.glob(os.path.join(config, "usage-feed", "feed-*.json")):
        org = os.path.basename(path)[len("feed-"):-len(".json")].split("_", 1)[0]
        try:
            with open(path, encoding="utf-8") as handle:
                reading = json.load(handle)
        except (OSError, ValueError):
            continue
        if not isinstance(reading, dict):
            continue
        five = reading.get("five") if isinstance(reading.get("five"), dict) else {}
        week = reading.get("week") if isinstance(reading.get("week"), dict) else {}
        out.append({
            "orgId": org,
            "account": names.get(org),
            "fivePct": int_or_none(five.get("pct")),
            "fiveReset": int_or_none(five.get("reset")),
            "weekPct": int_or_none(week.get("pct")),
            "weekReset": int_or_none(week.get("reset")),
            "measuredAt": int_or_none(reading.get("mts")) or int_or_none(reading.get("ts")),
        })
    out.sort(key=lambda item: item["measuredAt"] or 0, reverse=True)
    return out


def usage_line(item, now):
    """One line for one account. A window whose reset time has passed shows "sıfırlandı"."""
    def window(label, pct, reset, fmt):
        if pct is None:
            return "%s -" % label
        if reset and reset <= now:
            return "%s sıfırlandı" % label
        return "%s %d%%%s" % (label, pct, " (%s)" % fmt(reset) if reset else "")
    parts = [
        item.get("account") or "hesap bilinmiyor",
        window("5-hour limit", item.get("fivePct"), item.get("fiveReset"), lambda e: tr_datetime(e)[11:]),
        window("Weekly", item.get("weekPct"), item.get("weekReset"), tr_datetime),
    ]
    if item.get("measuredAt"):
        parts.append("ölçüm %s" % tr_datetime(item["measuredAt"]))
    return " · ".join(parts)


# ---------------------------------------------------------------- text


def tr_datetime(epoch):
    """Turkey time as "YYYY-MM-DD HH:MM"."""
    moment = datetime.datetime.fromtimestamp(int(epoch) + TR_OFFSET, datetime.timezone.utc)
    return moment.strftime("%Y-%m-%d %H:%M")


def tr_time(epoch):
    moment = datetime.datetime.fromtimestamp(int(epoch) + TR_OFFSET, datetime.timezone.utc)
    return moment.strftime("%m-%d %H:%M")


def duration(seconds):
    """A duration in Turkish: "40 dk", "2 sa 10 dk", "3 gün 4 sa"."""
    minutes = int(seconds // 60)
    if minutes < 60:
        return "%d dk" % minutes
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return "%d sa %d dk" % (hours, minutes) if minutes else "%d sa" % hours
    days, hours = divmod(hours, 24)
    return "%d gün %d sa" % (days, hours) if hours else "%d gün" % days


def warnings_of(session):
    """Warnings for one session with a handoff: an old handoff, a missing detail note."""
    handoff = session.get("handoff") or {}
    out = []
    gap = (session.get("lastRecord") or session.get("lastActivity", 0)) - handoff.get("writtenAt", 0)
    if handoff.get("writtenAt") and gap > STALE_AFTER:
        out.append("⚠ nottan sonra %s daha çalıştı" % duration(gap))
    if not (handoff.get("detail") or {}).get("exists"):
        out.append("⚠ detay notu yok")
    return out


def fence(text):
    """A text code block whose fence is longer than any backtick run in the text."""
    longest = max([len(run) for run in re.findall(r"`+", text)] or [0])
    mark = "`" * max(3, longest + 1)
    return "%stext\n%s\n%s" % (mark, text, mark)


def handoff_rows(machines):
    """(machine name, session) for every session with a handoff, newest handoff first,
    the number of sessions without one, and the machine errors."""
    rows, without, errors = [], 0, []
    for machine in machines:
        if not machine.get("ok"):
            errors.append("%s: %s" % (machine.get("name"), machine.get("error") or "bilinmiyor"))
            continue
        for session in machine.get("sessions") or []:
            if (session.get("handoff") or {}).get("path"):
                rows.append((machine.get("name"), session))
            else:
                without += 1
    rows.sort(key=lambda row: row[1]["handoff"].get("writtenAt", 0), reverse=True)
    return rows, without, errors


def render_text(machines, notes, days, generated=None, usage=None, blocks=True):
    """Markdown for the slash command: the usage of each account, then one block per session with a handoff.
    blocks=False leaves the session blocks out: the mod's pane lists them (the user asked on 2026-12-14
    for only the summary in the chat)."""
    rows, without, errors = handoff_rows(machines)
    out = [
        "Oturumlar · %s TR · son %d gün · devir notu olan %d oturum · saatler TR"
        % (tr_datetime(generated or time.time()), days, len(rows)),
        "",
    ]
    if usage:
        now = time.time()
        out.append("Kullanım (son ölçüm, hesap başına):")
        out.extend("- " + usage_line(item, now) for item in usage)
        out.append("")
    for number, (name, session) in enumerate(rows[:MAX_TEXT] if blocks else [], 1):
        handoff = session["handoff"]
        title = session.get("title") or str(session.get("sessionId", ""))[:8]
        # A blank line between sessions, no separator line (easier on the eyes).
        if number > 1:
            out.append("")
        out.append(
            "**%d. %s** · %s · %s · %s"
            % (number, title, name, session.get("account") or "hesap bilinmiyor", tr_datetime(handoff["writtenAt"]))
        )
        if session.get("folder"):
            out.append("Klasör: `%s`" % session["folder"])
        out.extend(warnings_of(session))
        # The prompt holds the handoff path: no separate path block.
        out.append(fence(handoff.get("prompt") or handoff_prompt(handoff["path"])))
    if not rows:
        out.append("Son %d günde devir notu olan oturum yok." % days)
    elif not blocks:
        out.append("Oturumların listesi yan panelde.")
    else:
        out.append("")
    if blocks and len(rows) > MAX_TEXT:
        out.append("%d oturum daha var. Tamamı yan panelde." % (len(rows) - MAX_TEXT))
    if without:
        out.append("Devir notu olmayan %d oturum gösterilmedi." % without)
    bots = sum(machine.get("botsHidden") or 0 for machine in machines)
    if bots:
        out.append("SDK ile açılan %d bot oturumu gösterilmedi." % bots)
    for error in errors:
        out.append("Hata: %s" % error)
    for note in notes:
        out.append("Not: %s" % note)
    return "\n".join(out).rstrip() + "\n"


# ---------------------------------------------------------------- main


def main(argv=None):
    parser = argparse.ArgumentParser(description="List Claude sessions and handoff metadata.")
    parser.add_argument("--json", action="store_true", help="print JSON (default)")
    parser.add_argument("--text", action="store_true", help="print Markdown tables")
    parser.add_argument("--all", action="store_true", help="include the machines in local/machines.md")
    parser.add_argument("--days", type=int, default=DEFAULT_DAYS)
    parser.add_argument("--search", metavar="SORGU", help="search transcripts, handoff notes and memory files")
    args = parser.parse_args(argv)
    days = max(1, args.days)
    if args.search is not None:
        return run_search(args.search, args.all, args.text)

    if args.all:
        data = collect_all(days)
    else:
        local = collect_local(days)
        if not args.text:
            print(json.dumps(local, ensure_ascii=False))
            return 0
        data = {
            "generated": local["generated"],
            "machines": [
                {
                    "name": local_name(local["host"]),
                    "host": local["host"],
                    "ok": True,
                    "error": None,
                    "sessions": local["sessions"],
                    "botsHidden": local["botsHidden"],
                }
            ],
            "notes": [],
        }
    names = load_accounts(repo_dir(config_dir()))
    add_accounts(data["machines"], names)
    data["usage"] = usage_summary(config_dir(), names)
    # The mod's chat answer is the summary alone; --text keeps the session blocks.
    text = render_text(data["machines"], data["notes"], days, data.get("generated"), data["usage"], blocks=args.text)
    if args.text:
        sys.stdout.write(text)
    else:
        # The mod shows this text for the slash command and draws the pane from the rest.
        data["text"] = text
        print(json.dumps(data, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as error:  # last resort: still exit 0 with valid JSON
        print(json.dumps({"host": short_host(), "generated": 0, "sessions": [], "error": str(error)}))
        sys.exit(0)
