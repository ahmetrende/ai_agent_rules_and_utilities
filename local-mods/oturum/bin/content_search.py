"""Content search in Claude transcripts, handoff notes and memory files.

This module finds matches in files. sessions.py links the matches to sessions and machines.
Python 3 standard library only.
"""

import calendar
import concurrent.futures
import json
import mmap
import multiprocessing
import os
import re
import time

MIN_WORD = 2
MAX_WORDS = 6
EXCERPT_CHARS = 160
EMPTY_QUERY = "Sorgu boş: en az 2 harfli bir sözcük yaz."

# A folded letter and the letters of the text it stands for.
VARIANTS = {"i": "iIıİ", "ş": "şŞ", "ç": "çÇ", "ö": "öÖ", "ü": "üÜ", "ğ": "ğĞ"}
# User records that are command output, not something the user typed.
COMMAND_PREFIXES = ("<command-name>", "<command-message>", "<local-command-")

TAIL_BYTES = 1 << 20
HEAD_BYTES = 65536
BOT_HEAD_LINES = 50
BOT_PREFIX = "sdk-"
MAX_WORKERS = 8

# The same patterns as in sessions.py.
CUSTOM_TITLE = re.compile(rb'"customTitle"\s*:\s*"((?:[^"\\]|\\.)*)"')
AI_TITLE = re.compile(rb'"aiTitle"\s*:\s*"((?:[^"\\]|\\.)*)"')
CWD = re.compile(rb'"cwd"\s*:\s*"((?:[^"\\]|\\.)*)"')
ORG = re.compile(rb'"credential_org"\s*,\s*"organizationUuid"\s*:\s*"([A-Za-z0-9-]{8,64})"')
ENTRYPOINT = re.compile(rb'"entrypoint"\s*:\s*"([^"\\]*)"')
# Records without searchable text. The raw line is checked before JSON decoding, so a large
# tool output is not decoded. Claude Code writes transcript JSON without spaces.
SKIP_MARKS = (b'"tool_result"', b'"type":"attachment"', b'"type":"api-request-blob"')

NOTE_DEPTH = 6
SKIP_DIRS = frozenset({"node_modules", ".git", "Library", ".Trash", ".cache", ".npm", "worktrees"})
# The session id follows the last "handoff-": the session name before it can hold the word too.
NOTE_NAME = re.compile(r".*handoff-([^./]+?)(\.detay)?\.md$")
DUMP_NAME = re.compile(r".*handoff-([^./]+?)\.transcript\.md$")
MEMORY_NAME = re.compile(r"^name:\s*(.+?)\s*$", re.MULTILINE)


def fold(text):
    """Lower case in which the four Turkish i letters are one letter: İ, I, ı and i become i."""
    return text.replace("İ", "i").replace("I", "i").replace("ı", "i").lower()


def parse_query(text):
    """The folded words of a query, at most MAX_WORDS. Quotes and backslashes are removed and
    words shorter than MIN_WORD are dropped. Raise ValueError(EMPTY_QUERY) when no word is left."""
    words = []
    for raw in (text or "").split():
        word = fold(raw.replace('"', "").replace("\\", ""))
        if len(word) >= MIN_WORD and word not in words:
            words.append(word)
    if not words:
        raise ValueError(EMPTY_QUERY)
    return words[:MAX_WORDS]


def word_regex(word):
    """A bytes regex that finds a folded word in UTF-8 text in any letter case."""
    parts = []
    for char in word:
        if char in VARIANTS:
            forms = list(VARIANTS[char])
        else:
            forms = sorted({char, char.upper()})
        encoded = [re.escape(form.encode("utf-8")) for form in forms]
        parts.append(encoded[0] if len(encoded) == 1 else b"(?:" + b"|".join(encoded) + b")")
    return re.compile(b"".join(parts))


def _strings(value):
    """The string values in a tool input, in order. Keys, numbers and booleans are left out:
    a search for "command" must not match every Bash call."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return [text for item in value for text in _strings(item)]
    return []


def record_texts(record):
    """The texts of one transcript record that the search reads: what the user typed, the
    assistant's text and the string values of its tool call inputs. Tool results, thinking, attachments,
    meta records and command output are not read."""
    if not isinstance(record, dict) or record.get("isMeta"):
        return []
    kind = record.get("type")
    if kind not in ("user", "assistant"):
        return []
    message = record.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        if kind == "user" and content.lstrip().startswith(COMMAND_PREFIXES):
            return []
        return [content]
    texts = []
    if isinstance(content, list):
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and isinstance(block.get("text"), str):
                if kind == "user" and block["text"].lstrip().startswith(COMMAND_PREFIXES):
                    continue
                texts.append(block["text"])
            elif kind == "assistant" and block.get("type") == "tool_use":
                values = _strings(block.get("input"))
                if values:
                    texts.append(" ".join(values))
    return texts


def record_time(record):
    """Epoch seconds of the record's timestamp (UTC), or None."""
    value = record.get("timestamp")
    if not isinstance(value, str):
        return None
    try:
        return calendar.timegm(time.strptime(value[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return None


# Secrets in an excerpt (2026-12-27, user decision): a command or SQL text of a transcript can hold
# one, and /oturum ara writes the excerpt into the transcript of the session that asks. The known
# forms are masked, any other secret still shows. A number limits each repeat, so that a long text
# takes no long time.
MASK = "***"
_VALUE = r"""(\\?"[^"]*"?|\\?'[^']*'?|[^\s"',;&)}\]]+)"""
_SEP = r"""[\w.-]{0,40}\\?["']?\s{0,3}[:=]\s{0,3}"""
# (pattern, what stays before the mask: a group number or 0, the group of the value or 0).
MASK_RULES = [
    (re.compile(pattern, re.IGNORECASE | re.DOTALL if ignore else re.DOTALL), keep, value)
    for pattern, keep, value, ignore in (
        # A private key, also when its end is missing.
        (r"-----BEGIN [A-Z ]{0,30}PRIVATE KEY-----.*?(?:-----END [A-Z ]{0,30}PRIVATE KEY-----|\Z)", 0, 0, False),
        # A password in a URL: scheme://user:password@host.
        (r"(://[^\s:/@]{0,100}:)[^\s@/]{1,200}(?=@)", 1, 0, False),
        (r"(\bbearer\s{1,3})[A-Za-z0-9._~+/=-]{16,}", 1, 0, True),
        (r"""(\bauthorization["']?\s{0,3}:\s{0,3}["']?basic\s{1,3})[A-Za-z0-9+/=]{6,}""", 1, 0, True),
        # name=value and name: value.
        (r"((?:pass(?:word|wd|phrase)|pwd|secret|(?:api|access|private)[_-]?key|şifre|parola)" + _SEP + ")" + _VALUE, 1, 2, True),
        # "token: 5000" is a count: a value of 8 characters with a digit is masked.
        (r"((?:token|credential)" + _SEP + r""")(?=[^\s"']{0,200}\d)([^\s"',;&)}\]]{8,})""", 1, 0, True),
        (r"((?:token|credential)" + _SEP + r""")(\\?"[^"]{8,}"?|\\?'[^']{8,}'?)""", 1, 2, True),
        # A command line option: --password value.
        (r"(--[\w-]{0,20}(?:password|passwd|secret|token|api-?key)[\w-]{0,20}\s{1,3})(?!-)" + _VALUE, 1, 2, True),
        # SQL: PASSWORD 'value', IDENTIFIED BY 'value'.
        (r"""(\b(?:password|identified\s[^'"]{0,60}?by)\s{1,3})('[^']*'?|"[^"]*"?)""", 1, 2, True),
        # Tokens known by their form: AWS, GitHub, Slack, sk-, GitLab, Google, JWT.
        (
            r"\b(?:(?:AKIA|ASIA)[0-9A-Z]{16}\b|gh[pousr]_\w{20,}|github_pat_\w{20,}|xox[abeprs]-[\w-]{10,}"
            r"|sk-[\w-]{20,}|glpat-[\w-]{20,}|AIza[\w-]{30,}|eyJ[\w-]{8,}\.[\w-]{8,}(?:\.[\w-]*)?)",
            0, 0, False,
        ),
    )
]


def mask(text):
    """text with the known forms of secrets replaced by MASK. A quoted value keeps its quotes."""
    for pattern, keep, value in MASK_RULES:

        def put(found):
            quote = ""
            if value:
                opening = re.match(r"""\\?["']""", found.group(value))
                quote = opening.group(0) if opening else ""
            return (found.group(keep) if keep else "") + quote + MASK + quote

        text = pattern.sub(put, text)
    return text


def excerpt(text, word, limit=EXCERPT_CHARS):
    """At most limit characters of text on one line, around the first place of word. Secrets are
    masked before the cut (mask): a cut could hide the name that shows a value is one.
    fold() keeps the length of almost every letter, so the place in the folded text is the
    place in the text."""
    flat = mask(" ".join(text.split()))
    if len(flat) <= limit:
        return flat
    at = max(0, fold(flat).find(word))
    start = max(0, min(at - limit // 3, len(flat) - limit))
    end = start + limit
    out = flat[start:end]
    if start > 0:
        out = "…" + out[1:]
    if end < len(flat):
        out = out[:-1] + "…"
    return out


def _decode(raw):
    """Decode the inside of a JSON string literal (bytes). Return None on failure."""
    try:
        value = json.loads(b'"' + raw + b'"')
    except ValueError:
        return None
    return value if isinstance(value, str) else None


def _last(pattern, data):
    last = None
    for found in pattern.finditer(data):
        last = found.group(1)
    return None if last is None else _decode(last)


def _is_bot(handle):
    """True when the first entrypoint in the first BOT_HEAD_LINES lines starts with BOT_PREFIX."""
    for number, line in enumerate(handle):
        if number >= BOT_HEAD_LINES:
            return False
        found = ENTRYPOINT.search(line)
        if found:
            return found.group(1).decode("utf-8", "replace").startswith(BOT_PREFIX)
    return False


def _meta(data):
    """Title, last cwd, first cwd and last account of a mapped transcript. Every record has a
    cwd, so the last one is read from the end of the file."""
    title = _last(CUSTOM_TITLE, data) or _last(AI_TITLE, data)
    cwd = _last(CWD, data[max(0, len(data) - TAIL_BYTES):]) or _last(CWD, data)
    first = CWD.search(data)
    orgs = ORG.findall(data)
    return {
        "title": title,
        "cwd": cwd,
        "startCwd": _decode(first.group(1)) if first else None,
        "orgId": orgs[-1].decode("ascii") if orgs else None,
    }


def _org_at(data, position):
    """The account of the last credential record before position, else the first one after it.
    A user can change the account in a session: this is the account of the moment of the match."""
    before = after = None
    for found in ORG.finditer(data):
        if found.start() < position:
            before = found.group(1)
        else:
            after = found.group(1)
            break
    value = before or after
    return value.decode("ascii") if value else None


def _scan(data, words):
    first = word_regex(words[0])
    others = [word_regex(word) for word in words[1:]]
    count = 0
    best = None  # (time, line start, text)
    pos = 0
    while True:
        # One search per line: after a match the search goes on after the end of its line.
        # A long tool output with many matches is not read again for each match.
        found = first.search(data, pos)
        if not found:
            break
        start = data.rfind(b"\n", 0, found.start()) + 1
        end = data.find(b"\n", found.end())
        if end < 0:
            end = len(data)
        pos = end + 1
        if any(data.find(mark, start, end) >= 0 for mark in SKIP_MARKS):
            continue
        line = data[start:end]
        if not all(rx.search(line) for rx in others):
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        for text in record_texts(record):
            folded = fold(text)
            if all(word in folded for word in words):
                count += 1
                when = record_time(record) or 0
                if best is None or when >= best[0]:
                    best = (when, start, text)
                break
    if not count:
        return None
    when, start, text = best
    hit = _meta(data)
    hit.update(matches=count, lastMatch=when or None, excerpt=excerpt(text, words[0]), orgId=_org_at(data, start))
    return hit


def scan_transcript_file(path, words):
    """Search one transcript. A record matches when one of its texts holds every word.
    Return None for no match, a bot session or an empty file, and {"unreadable": True}
    when the file cannot be read."""
    try:
        with open(path, "rb") as handle:
            if _is_bot(handle) or os.fstat(handle.fileno()).st_size == 0:
                return None
            with mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as data:
                return _scan(data, words)
    except (OSError, ValueError):
        return {"unreadable": True}


def transcript_meta(path):
    """{"bot", "title", "cwd", "startCwd", "orgId"} of a transcript, or None when it cannot be read."""
    empty = {"title": None, "cwd": None, "startCwd": None, "orgId": None}
    try:
        with open(path, "rb") as handle:
            if _is_bot(handle):
                return dict(empty, bot=True)
            if os.fstat(handle.fileno()).st_size == 0:
                return dict(empty, bot=False)
            with mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as data:
                meta = _meta(data)
    except (OSError, ValueError):
        return None
    meta["bot"] = False
    return meta


def first_cwd(path):
    """The first cwd in the head of a transcript, or None."""
    try:
        with open(path, "rb") as handle:
            found = CWD.search(handle.read(HEAD_BYTES))
    except OSError:
        return None
    return _decode(found.group(1)) if found else None


def _job(job):
    return scan_transcript_file(*job)


def scan_many(paths, words, workers=None):
    """scan_transcript_file() for each path, in path order. Worker processes share the work.
    When the pool cannot start or breaks, this process does all of it. The workers start with
    "spawn", also on Linux, where the default was a fork until Python 3.14: the SSH threads of the
    search run now, and a fork of a process with threads can lock."""
    jobs = [(path, words) for path in paths]
    count = workers if workers else min(MAX_WORKERS, os.cpu_count() or 1)
    if count > 1 and len(jobs) > 1:
        try:
            with concurrent.futures.ProcessPoolExecutor(
                max_workers=count, mp_context=multiprocessing.get_context("spawn")
            ) as pool:
                return list(pool.map(_job, jobs, chunksize=8))
        except Exception:
            pass
    return [_job(job) for job in jobs]


def scan_text_file(path, words):
    """Search a Markdown file line by line. A line matches when it holds every word.
    Return None when no line matches and {"unreadable": True} when the file cannot be read.
    lastMatch is the file time: a line has no time of its own."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            text = handle.read()
        written = int(os.stat(path).st_mtime)
    except OSError:
        return {"unreadable": True}
    count = 0
    first = None
    for line in text.splitlines():
        folded = fold(line)
        if all(word in folded for word in words):
            count += 1
            if first is None:
                first = line
    if not count:
        return None
    return {"matches": count, "lastMatch": written, "excerpt": excerpt(first, words[0])}


def memory_title(path):
    """The name: line of the front matter, or the file name without .md."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            found = MEMORY_NAME.search(handle.read(4096))
    except OSError:
        found = None
    if found:
        return found.group(1)
    name = os.path.basename(path)
    return name[:-3] if name.endswith(".md") else name


def find_notes(roots, cfg, extra_dirs=()):
    """Handoff notes as [(kind, path, session id)], sorted by path. kind is "not" or "detay".
    A note is a file named *handoff-<id>.md or *handoff-<id>.detay.md in a .claude folder or
    anywhere under <cfg>/handoff-archive. The walk goes NOTE_DEPTH folders down from each root,
    skips SKIP_DIRS and <cfg>/projects, <cfg>/plugins and <cfg>/handoff-dumps, does not follow
    links and goes on after a folder it cannot read. extra_dirs are read without a walk."""
    cfg = os.path.normpath(cfg)
    skip = {os.path.join(cfg, name) for name in ("projects", "plugins", "handoff-dumps")}
    archive = os.path.join(cfg, "handoff-archive")
    found = {}

    def take(folder, names):
        for name in names:
            match = NOTE_NAME.search(name)
            if match:
                path = os.path.join(folder, name)
                found[path] = ("detay" if match.group(2) else "not", path, match.group(1))

    for root in roots:
        root = os.path.normpath(root)
        base = root.count(os.sep)
        for folder, dirs, names in os.walk(root):
            depth = folder.count(os.sep) - base
            if depth >= NOTE_DEPTH:
                dirs[:] = []
            else:
                dirs[:] = [d for d in dirs if d not in SKIP_DIRS and os.path.join(folder, d) not in skip]
            if os.path.basename(folder) == ".claude" or folder == archive or folder.startswith(archive + os.sep):
                take(folder, names)
    for folder in extra_dirs:
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        take(folder, names)
    return sorted(found.values(), key=lambda item: item[1])


def find_dumps(cfg):
    """Session id -> the paths of its dumps in <cfg>/handoff-dumps."""
    folder = os.path.join(cfg, "handoff-dumps")
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return {}
    dumps = {}
    for name in names:
        match = DUMP_NAME.search(name)
        if match:
            dumps.setdefault(match.group(1), []).append(os.path.join(folder, name))
    return dumps
