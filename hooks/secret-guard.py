#!/usr/bin/env python3
"""PreToolUse guard: keep secret file contents and process environments out of agent transcripts.

Blocks Bash commands that name a secret path (unless the verb only touches metadata or uses the
file without printing it) or that dump an environment. Blocks Read/Grep/Glob on secret paths as a
second layer behind permissions.deny. Pattern list only: a script that opens a secret path, or
prints the environment, itself is not caught.

A block gives Claude one command for the user. The user runs it in a terminal outside Claude and
sees the secret there. The secret never reaches the transcript.

The built-in list holds only common secret paths. Secret paths of one machine (company services,
private tools) go in <this directory>/secret-guard.local.json, which is not in the repo. Format:
{"paths": [{"name": "etc-myapp", "regex": "/etc/myapp(/|\\b)"}]}. A broken file or entry is
skipped and logged as rule "local-config-error". The built-in rules still apply.
"secret-guard.py --check-local [FILE]" checks the local file and prints each problem. It writes
nothing. Exit 0 when the file is missing or valid, 1 when it has a problem. The installer runs it.

The log is <this directory>/state/secret-guard.log. It records the time, tool and rule name only,
never the command. secret-guard-codex.py loads this file and uses the same rules for Codex.
Source: the hooks/ folder of the ai_agent_rules repo. Install with install.sh.
"""
import json
import os
import re
import shlex
import sys
import time

HOME = os.path.expanduser("~")
HOOKS_DIR = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HOOKS_DIR, "state", "secret-guard.log")
LOCAL_FILE = os.path.join(HOOKS_DIR, "secret-guard.local.json")
RULE_NAME_RX = re.compile(r"^[a-z][a-z0-9-]*$")
# The Grep command for the user has this text in place of the search pattern. The pattern can be
# the sensitive value itself, so the deny reason does not repeat it.
SEARCH_PLACEHOLDER = "<search text>"


def log(tool, rule):
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')}\t{tool}\t{rule}\n")
    except OSError:
        pass


# The end of a path. A "*", "{", "/" or a further suffix after a public name is not an end, so
# "config*", "config/../id_rsa" and "config.bak" stay secret.
PATH_END = r"(?=$|[\s'\"`;|&)<>])"
# Common secret paths. Machine-specific paths go in the local file (see load_local_paths).
# The files that hold no key are not secret: the ssh config, known_hosts, authorized_keys, public
# keys and the AWS config. Their folders are.
SECRET_PATHS = [
    ("pgpass", r"\.pgpass"),
    ("hcloud", r"/\.hcloud(/|\b)"),
    ("gh-config", r"/\.config/gh(/|\b)"),
    ("ssh", r"/\.ssh(?!/(?:config|known_hosts(?:\.old)?|authorized_keys2?|[\w.*-]+\.pub)" + PATH_END + r")(/|\b)"),
    ("aws", r"/\.aws(?!/config" + PATH_END + r")(/|\b)"),
    ("claude-json", r"/\.claude\.json\b"),
    ("agent-credentials", r"/\.claude/\.credentials\.json\b"),
    ("codex-auth", r"/\.codex/auth\.json\b"),
    ("dotenv", r"(^|[\s/'\"=:])\.env(\.(?!example|sample|template|dist)[\w-]+)?(?=$|[\s'\"`;|&)<>])"),
]


def parse_local_paths(path):
    """Return (rules, problems) for the local file. A missing file gives ([], []).

    rules holds the compiled (name, regex) pairs of the valid entries. problems holds one short
    text for the file when it cannot be read or parsed, else one text for each bad entry. A text
    names the entry by its number and name, never by its regex.
    """
    if not os.path.exists(path):
        return [], []
    try:
        with open(path, encoding="utf-8") as f:
            entries = json.load(f)["paths"]
        if not isinstance(entries, list):
            raise ValueError("paths is not a list")
    except OSError as e:
        return [], ["the file cannot be read ({})".format(e.strerror or type(e).__name__)]
    except (ValueError, KeyError, TypeError, RecursionError):
        return [], ['the file is not JSON of the form {"paths": [{"name": ..., "regex": ...}]}']
    rules, problems = [], []
    for number, entry in enumerate(entries, 1):
        label = "entry {}".format(number)
        try:
            name, regex = entry["name"], entry["regex"]
            if isinstance(name, str):
                label = "entry {} ({})".format(number, name[:40])
            if not isinstance(name, str) or not RULE_NAME_RX.match(name):
                raise ValueError("the name must match [a-z][a-z0-9-]*")
            if not isinstance(regex, str):
                raise ValueError("the regex is not a string")
            rules.append((name, re.compile(regex)))
        except re.error as e:
            problems.append("{}: the regex does not compile ({})".format(label, e.msg))
        except (OverflowError, RecursionError):
            # A loaded hook must not crash on import: with "onFailure": "block" a crash blocks every call.
            problems.append("{}: the regex does not compile (a repeat count is too large or it is nested too deep)".format(label))
        except ValueError as e:
            problems.append("{}: {}".format(label, e))
        except (KeyError, TypeError):
            problems.append('{}: not an object with "name" and "regex"'.format(label))
    return rules, problems


def load_local_paths(path):
    """Return the compiled (name, regex) pairs of the local file. A missing file gives [].

    A file that cannot be read or parsed, and each entry with a bad name or regex, is skipped.
    Each skip writes one log line with the rule "local-config-error".
    """
    rules, problems = parse_local_paths(path)
    for _ in problems:
        log("config", "local-config-error")
    return rules


# "--check-local" only reads the local file, so it must not write log lines while loading.
CHECK_LOCAL_ONLY = __name__ == "__main__" and sys.argv[1:2] == ["--check-local"]
SECRET_RX = [(n, re.compile(p)) for n, p in SECRET_PATHS] + ([] if CHECK_LOCAL_ONLY else load_local_paths(LOCAL_FILE))

# Verbs that touch only metadata, or use a secret without printing it.
SAFE_VERBS = {
    "ls", "stat", "chmod", "chown", "chgrp", "test", "[", "[[", "file", "du", "wc",
    "sha256sum", "sha1sum", "md5sum", "ssh", "scp", "sftp", "ssh-keygen", "ssh-add",
    "source", ".", "mkdir", "touch", "realpath", "readlink", "dirname", "basename",
}
# Wrapper -> its flags that take a separate value.
WRAPPERS = {
    "sudo": {"-u", "-g", "-C", "-D", "-h", "-p", "-r", "-t", "-U"}, "doas": {"-u", "-C"},
    "nice": {"-n"}, "ionice": {"-c", "-n", "-p"}, "nohup": set(), "time": set(), "command": set(),
    "builtin": set(), "exec": set(), "stdbuf": set(),
}
# ssh-family flags whose value is a local file the tool uses without printing.
SSH_FILE_FLAGS = {"-i", "-F", "-o"}
# Env assignments that point a tool at a secret file without printing it.
SAFE_PATH_VARS = {"PGPASSFILE", "AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE", "GIT_SSH_COMMAND"}

SPLIT_RX = re.compile(r"(\|\||&&|[;&|\n`]|\$\(|<\(|>\(|[(){}])")
# "{}" in a command is a placeholder (find -exec, xargs -I), not a group. This word stands in for it.
BRACES = "@@"
FIND_ACTIONS = ("-exec", "-execdir", "-ok", "-okdir")
# Words before the verb of a command that tests or repeats.
SHELL_KEYWORDS = {"if", "then", "else", "elif", "do", "while", "until", "!"}
# Commands that only print, test or store the names that a substitution gives them.
QUIET_VERBS = SAFE_VERBS | {"echo", "printf", "=", "local", "export", "declare", "readonly"}
# Commands that read the files, or run the lines, that a pipe gives them.
NAME_READERS = {"sh", "bash", "zsh", "dash", "ksh", "fish", "while"}
XARGS_VALUE_FLAGS = {"-n", "-I", "-L", "-P", "-s", "-d", "-E", "-a", "-J", "-R", "-S"}
ASSIGN_RX = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=")
HEREDOC_RX = re.compile(r"(?<!<)<<(?!<)-?\s*\\?['\"]?[A-Za-z_]")
# A here-document operator with its delimiter: "-", a backslash, the quote and the word.
DOC_OPEN_RX = re.compile(r"(?<!<)<<(?!<)(-?)[ \t]*(\\?)(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\3")
# Commands that only store or print the here-document they get.
DOC_WRITERS = {"cat", "tee"}
# Commands that read, copy or measure a written file without running it. Any other command that
# names the file counts as running it.
FILE_READERS = (SAFE_VERBS - {"ssh", "source", "."}) | {
    "cat", "head", "tail", "grep", "rg", "sed", "awk", "cut", "sort", "uniq", "tr", "diff", "cmp", "less",
    "cp", "mv", "rm", "ln", "git", "echo", "printf", "tee", "jq", "shasum", "cd", "=",
}
REDIRECT_RX = re.compile(r"(?<![<>])>>?[ \t]*([^\s<>;&|]+)")
GROUP_OPENERS = ("$(", "<(", ">(", "(", "{")
HOME_DIR_RX = re.compile(r"^(/root|/(home|Users)/[^/]+)$")
GLOB_CHARS_RX = re.compile(r"[*?\[{]")


def normalize(cmd):
    cmd = cmd.replace("${HOME}", HOME).replace("$HOME", HOME)
    return re.sub(r"(^|[\s'\"=:])~(?=/)", lambda m: m.group(1) + HOME, cmd)


def words(segment):
    try:
        return shlex.split(segment, posix=True)
    except ValueError:
        return segment.split()


def strip_prefix(ws, strip_env):
    """Drop wrappers and leading assignments; return (verb_index, safe_assignments).

    With strip_env, `env [opts] [NAME=val]... cmd` is a wrapper too. Without it, `env` stays the
    verb so a bare `env` can be seen as an environment dump.
    """
    i, dropped = 0, []
    while i < len(ws):
        w = ws[i]
        m = ASSIGN_RX.match(w)
        if m:
            if m.group(1) in SAFE_PATH_VARS:
                dropped.append(w)
            i += 1
        elif w in WRAPPERS:
            i += 1
            while i < len(ws) and ws[i].startswith("-"):
                i += 2 if ws[i] in WRAPPERS[w] else 1
        elif w == "env" and strip_env:
            i += 1
            while i < len(ws) and ws[i].startswith("-"):
                i += 2 if ws[i] in ("-u", "--unset", "-C", "--chdir") else 1
        elif w == "timeout":
            i += 1
            while i < len(ws) and (ws[i].startswith("-") or re.match(r"^\d", ws[i])):
                i += 1
        else:
            break
    return i, dropped


def env_dump(ws, i):
    if i >= len(ws):
        return None
    verb, rest = os.path.basename(ws[i]), ws[i + 1:]
    if verb == "printenv":
        return "printenv"
    if verb == "env":
        j = 0
        while j < len(rest):
            if rest[j] in ("-u", "--unset", "-C", "--chdir", "-S", "--split-string"):
                j += 2
            elif rest[j].startswith("-") or ASSIGN_RX.match(rest[j]):
                j += 1
            else:
                return None
        return "bare-env"
    if verb in ("export", "declare", "typeset") and all(a.startswith("-") for a in rest) and (not rest or any("p" in a or "x" in a for a in rest)):
        return "export-dump"
    if verb == "set" and not rest:
        return "set-dump"
    if verb == "ps" and rest and re.fullmatch(r"[a-zA-Z]+", rest[0]) and "e" in rest[0]:
        return "ps-environ"
    if verb == "systemctl" and "show" in rest and any("Environment" in a for a in rest):
        return "systemctl-environment"
    if verb in ("docker", "kubectl", "podman") and "exec" in rest and rest and rest[-1] in ("env", "printenv"):
        return "container-env"
    return None


def in_group(text):
    """True when text ends inside a substitution, a subshell, a group or backticks."""
    depth, tick = 0, False
    for d in SPLIT_RX.findall(text.replace("{}", BRACES)):
        if d in GROUP_OPENERS:
            depth += 1
        elif d in (")", "}"):
            depth = max(0, depth - 1)
        elif d == "`":
            tick = not tick
    return depth > 0 or tick


def stores_document(before, tail):
    """True when the command that owns a here-document only stores or prints the body.

    before is the command text up to the operator, tail the rest of the operator line. The owner
    is cat or tee, outside any group or substitution, and its output does not go into a pipe or a
    process substitution. A body that reaches a shell that way is a command.
    """
    if in_group(before):
        return False
    ws = words(SPLIT_RX.split(before.replace("{}", BRACES))[-1])
    i = strip_prefix(ws, strip_env=True)[0]
    if i >= len(ws) or os.path.basename(ws[i]) not in DOC_WRITERS:
        return False
    delims = SPLIT_RX.findall(tail.replace("{}", BRACES))
    return not delims or delims[0] not in ("|", "`") + GROUP_OPENERS


def written_names(before, tail):
    """The base names of the files that the command around a here-document operator writes."""
    owner = SPLIT_RX.split(before)[-1] + " " + SPLIT_RX.split(tail)[0]
    ws = words(REDIRECT_RX.sub(" ", owner))
    i = strip_prefix(ws, strip_env=True)[0]
    paths = REDIRECT_RX.findall(owner)
    if i < len(ws) and os.path.basename(ws[i]) == "tee":
        paths += [w for w in ws[i + 1:] if not w.startswith("-")]
    return {os.path.basename(p.strip("\"'")) for p in paths} - {"", "null"}


def runs_file(names, rest):
    """True when a command in rest names one of the files and can run it (see FILE_READERS)."""
    named = False
    for seg in split_segments(rest)[0]:
        ws = words(seg)
        i = strip_prefix(ws, strip_env=True)[0]
        verb = plain_verb(ws, i) or "="
        if any(n in seg for n in names):
            named = True
            if verb not in FILE_READERS:
                return True
        elif named and verb in NAME_READERS and len(ws) == i + 1:
            # cat FILE | sh
            return True
    return False


def drop_document_data(text, memo=None):
    """Return text without the here-document bodies that are data.

    A note that cat or tee writes can name commands and secret paths: "set", "printenv",
    "cat ~/.ssh/id_rsa". Read as commands, these lines blocked the write (most false alarms in the
    30 days before 2026-12-22). A body is data when stores_document() is true, the end line is
    there, and the delimiter is quoted or the body has no "$(" and no backtick: an unquoted
    delimiter runs these. Every other body stays and is read as commands, as before: the body of
    bash, sh or python3, a body that goes into a pipe, and the body of a file that the same command
    runs. The operator line always stays.
    Limit: a script written this way and run by a later tool call is not read, the same as a script
    written with the Write tool.
    memo holds the results for the ends of the text, by length: each document looks at the text
    after it, and without memo the time doubles with each document.
    """
    memo = {} if memo is None else memo
    if len(text) in memo:
        return memo[len(text)]
    out, pos = [], 0
    while True:
        m = DOC_OPEN_RX.search(text, pos)
        if not m:
            break
        line_end = text.find("\n", m.end())
        if line_end < 0:
            break
        dash, slash, quote, word = m.groups()
        end_rx = re.compile(r"^{}{}[ \t]*$".format(r"\t*" if dash else "", re.escape(word)), re.M)
        end = end_rx.search(text, line_end + 1)
        if not end:
            break
        body = text[line_end + 1:end.start()]
        expands = not (slash or quote) and ("$(" in body or "`" in body)
        before, tail = "".join(out) + text[pos:m.start()], text[m.end():line_end]
        is_data = not expands and stores_document(before, tail)
        if is_data:
            # The rest of the operator line after the owner, and what follows the document. Notes
            # in there are data too, so a note that names the file does not run it.
            after = "".join(SPLIT_RX.split(tail, maxsplit=1)[1:]) + drop_document_data(text[end.end():], memo)
            is_data = not runs_file(written_names(before, tail), after)
        if is_data:
            # The body and its end line go. The operator line stays.
            out.append(text[pos:line_end + 1])
        else:
            out.append(text[pos:end.end()])
        pos = end.end()
    memo[len(text)] = "".join(out) + text[pos:]
    return memo[len(text)]


def split_segments(text):
    """Return the command segments and the delimiters between them. "{}" stays inside its segment."""
    parts = SPLIT_RX.split(text.replace("{}", BRACES))
    return parts[0::2], parts[1::2]


def rule_below(path, root):
    """The first rule that a relative path matches when it is taken below root, else None.

    The match must start inside root, or right after root when root is a home directory or "/".
    So a relative word in a project folder (docs/etc/app/env, .config/gh) is not read as a system
    path or a home path.
    """
    if not path or not root or not os.path.isabs(root) or path[0] in "-/~$" or "://" in path:
        return None
    root = os.path.normpath(root)
    full = os.path.normpath(os.path.join(root, path))
    base = os.path.commonpath([root, full])
    edge = 0 if base == "/" else len(base)
    at_home = base in ("/", HOME) or bool(HOME_DIR_RX.match(base))
    for n, rx in SECRET_RX:
        m = rx.search(full)
        if m and (m.start() < edge or (m.start() == edge and at_home)):
            return n
    return None


def path_word(w):
    """The path part of a command word: without KEY=, --option=, @, < and quotes."""
    if "=" in w and (w.startswith("-") or ASSIGN_RX.match(w)):
        w = w.split("=", 1)[1]
    return w.lstrip("@<>").strip("\"'")


def secret_names(kept, cwd):
    """The rules that the words match as written, else the rules that they match as paths below cwd."""
    text = " ".join(kept)
    names = [n for n, rx in SECRET_RX if rx.search(text)]
    if not names and cwd:
        names = [n for n in (rule_below(path_word(w), cwd) for w in kept) if n]
    return names


def plain_verb(ws, i):
    while i < len(ws) and ws[i] in SHELL_KEYWORDS:
        i += 1
    return os.path.basename(ws[i]) if i < len(ws) else ""


def reads_names(ws, i):
    """True when the segment reads the files, or runs the lines, that a pipe gives it."""
    verb = os.path.basename(ws[i]) if i < len(ws) else ""
    if verb in NAME_READERS:
        return True
    if verb not in ("xargs", "parallel"):
        return False
    j = i + 1
    while j < len(ws) and ws[j].startswith("-"):
        j += 2 if ws[j] in XARGS_VALUE_FLAGS else 1
    return j < len(ws) and os.path.basename(ws[j]) not in QUIET_VERBS


def find_action_ahead(segs, delims, k):
    """True when a find action follows the segment across "(" and ")", as in find DIR \\( ... \\) -exec."""
    while k < len(delims) and delims[k] in ("(", ")"):
        k += 1
        if any(w in FIND_ACTIONS for w in words(segs[k])):
            return True
    return False


# Programs that read code or text of their own and never run their arguments or input as shell
# commands. With FILE_READERS they are the only commands whose quoted text counts as data. Any
# other command (ssh, bash, eval, find -exec, an unknown tool) can give the text to a shell.
CODE_VERB_RX = re.compile(r"^(python[\d.]*|node|psql|gh|curl|egrep|fgrep|gawk)$")
# FILE_READERS that are not data readers here: ssh options run commands, and jq has an "env" filter.
NOT_DATA_VERBS = {"scp", "sftp", "jq", "="}
GIT_DATA = {"commit", "log", "grep", "show", "diff", "tag", "notes", "merge", "stash", "status", "blame", "add"}
GH_DATA = {"pr", "issue", "release", "api", "repo", "run", "search", "workflow", "gist", "label"}
SHELLS = (NAME_READERS - {"while"}) | {"$SHELL", "${SHELL}", "$BASH", "${BASH}"}
CODE_FILE_RX = re.compile(r"\.(py|js|mjs|cjs|jsx|ts|tsx|sql|md|json|html|css)$")
# The strings that program code gives to a shell: system("..."), run(["sh", "-c", "..."]),
# "..." | getline and print | "..." in awk, and "\\! ..." or "\\o |..." in psql.
# The lengths are limited so that a long text cannot make the search slow.
CODE_CALL_RX = re.compile(
    r"\b\w{0,30}(?:system|popen|run|call|output|exec|spawn|shell|bash|ssh|cmd|remote)\w{0,30}\(\s*(?:\w{1,30}=)?"
    r"(?:(\[[^\]]{0,2000}\])|[rbfu]{0,2}(\"\"\"|'''|\"|'|`)(.{0,4000}?)\2)", re.S | re.I)
CODE_STRING_RX = re.compile(r"\"((?:[^\"\\]|\\.)*)\"|'((?:[^'\\]|\\.)*)'", re.S)
CODE_PIPE_RX = re.compile(
    r"\"([^\"\n]*)\"\s*\|\s*getline|\bprint\b[^|\n}]*\|\s*\"([^\"\n]*)\""
    r"|\\(?:!|(?:o|g|gx|w)[ \t]*\|)[ \t]*([^\n]*)")
# The characters without a meaning for the shell, outside and inside a double quote.
PLAIN_RX = re.compile(r"[^\\'\"`$#(){}\n;&|<>]+")
QUOTED_PLAIN_RX = re.compile(r"[^\\\"`$]+")


class Command:
    """One simple command, or a group, of a shell text.

    parent is the command around it, via the opener that starts it ("$(", "<(", ">(" or "("), and
    pipe the list of the commands in its pipeline. raw holds its text without here-documents and
    comments; "X" stands for a substitution. quotes holds (start, end, whole) of each quoted
    string, docs (start, end, expands) of each here-document body.
    """

    def __init__(self, parent=None, via="", pipe=None):
        self.parent, self.via = parent, via
        self.pipe = pipe if pipe is not None else []
        self.pipe.append(self)
        self.raw, self.quotes, self.docs, self.feeds, self.prefix = [], [], [], False, []
        self._ws = None
        self.known = {}  # the answers of args_are_data, input_is_data and written_files

    def text(self):
        if len(self.raw) > 1:
            self.raw = ["".join(self.raw)]
        return self.raw[0] if self.raw else ""

    def words(self):
        """The words from the verb on, without keywords, wrappers, xargs and assignments.

        prefix gets the words before the verb. A wrapper without a command stays: "sudo -i" is a shell.
        """
        if self._ws is None:
            ws, before = words(self.text()), None
            full = ws
            while ws and ws != before:
                before = ws
                while ws and ws[0] in SHELL_KEYWORDS:
                    ws = ws[1:]
                ws = ws[strip_prefix(ws, strip_env=True)[0]:]
                if ws and ws[0] == "xargs":
                    j = 1
                    while j < len(ws) and ws[j].startswith("-"):
                        j += 2 if ws[j] in XARGS_VALUE_FLAGS else 1
                    ws = ws[j:] or ["echo"]
            self.prefix = full[:len(full) - len(ws)]
            self._ws = ws or [w for w in full if not ASSIGN_RX.match(w)][:1]
        return self._ws

    def verb(self):
        """The base name of the verb. "" when the command only assigns, or is empty."""
        ws = self.words()
        return os.path.basename(ws[0]) if ws else ""


def parse_commands(text):
    """Return the Command list of a shell text, or None when the text cannot be parsed for sure.

    None covers an open quote or group, a here-document without an end, "case" patterns, and a
    substitution inside "${...}".
    """
    commands, pending, stack, i = [], [], [], 0

    def start(parent, via, pipe=None):
        commands.append(Command(parent, via, pipe))
        return commands[-1]

    cur = start(None, "")
    while i < len(text):
        c, two = text[i], text[i:i + 2]
        closer = stack[-1][0] if stack else ""
        if closer == '"':
            chunk = stack[-1][2]
            m = QUOTED_PLAIN_RX.match(text, i)
            if m:
                i = m.end()
            elif c == "\\":
                i += 2
            elif c == '"':
                cur.quotes.append((chunk, i, not stack[-1][3]))
                cur.raw.append(text[chunk:i] + '"')
                stack.pop()
                i += 1
            elif c == "`" or two == "$(":
                cur.quotes.append((chunk, i, False))
                cur.raw.append(text[chunk:i] + "X")
                stack[-1][3] = True
                stack.append(["`" if c == "`" else ")", cur, 0, False])
                cur = start(cur, "$(")
                i += 1 if c == "`" else 2
            else:
                i += 1
            continue
        m = PLAIN_RX.match(text, i)
        if m:
            cur.raw.append(m.group(0))
            i = m.end()
        elif c == "\\":
            cur.raw.append(" " if two == "\\\n" else two)
            i += 2
        elif c == "'" or two == "$'":
            begin = i + (1 if c == "'" else 2)
            m = re.compile(r"[^']*'" if c == "'" else r"(?:[^'\\]|\\.)*'", re.S).match(text, begin)
            if not m:
                return None
            cur.quotes.append((begin, m.end() - 1, True))
            cur.raw.append("'" + m.group(0))
            i = m.end()
        elif c == '"':
            stack.append(['"', cur, i + 1, False])
            cur.raw.append('"')
            i += 1
        elif c == "#" and (i == 0 or text[i - 1] in " \t\n;|&("):
            end = text.find("\n", i)
            i = end if end >= 0 else len(text)
        elif two == "${":
            end = text.find("}", i)
            if end < 0 or "$(" in text[i:end] or "`" in text[i:end]:
                return None
            cur.raw.append(text[i:end + 1])
            i = end + 1
        elif c == "`" and closer == "`":
            cur = stack.pop()[1]
            # The rest of a double quote continues after the substitution.
            if stack and stack[-1][0] == '"':
                stack[-1][2] = i + 1
            i += 1
        elif c in "(`" or two in ("$(", "<(", ">("):
            cur.feeds = cur.feeds or two == ">("
            cur.raw.append("X")
            stack.append(["`" if c == "`" else ")", cur, 0, False])
            cur = start(cur, "$(" if c == "`" else "(" if c == "(" else two)
            i += 1 if c in "(`" else 2
        elif c == ")":
            if closer != ")":
                return None
            cur = stack.pop()[1]
            if stack and stack[-1][0] == '"':
                stack[-1][2] = i + 1
            i += 1
        elif c == "{" and not cur.text().strip() and text[i + 1:i + 2].isspace():
            stack.append(["}", cur, 0, False])
            cur = start(cur, "(")
            i += 1
        elif c == "}" and closer == "}" and not cur.text().strip():
            cur = stack.pop()[1]
            i += 1
        elif c == "\n":
            i += 1
            for owner, m in pending:
                dash, slash, quote, word = m.groups()
                end = re.compile(r"^{}{}[ \t]*$".format(r"\t*" if dash else "", re.escape(word)), re.M).search(text, i)
                if not end:
                    return None
                body = text[i:end.start()]
                owner.docs.append((i, end.start(), not (slash or quote) and ("$(" in body or "`" in body)))
                i = end.end()
            if not pending:
                cur = start(cur.parent, cur.via)
            pending = []
        elif two == "<<" and text[i:i + 3] != "<<<":
            m = DOC_OPEN_RX.match(text, i)
            if not m:
                return None
            pending.append((cur, m))
            cur.raw.append(" ")
            i = m.end()
        elif two == "<<":
            cur.raw.append(" ")
            i += 3
        elif c in ";&|" and not (c in "&|" and text[i - 1:i] in ("<", ">")) and two != "&>":
            cur = start(cur.parent, cur.via, cur.pipe if c == "|" and two != "||" else None)
            i += 2 if two in ("&&", "||", ";;", "|&") else 1
        else:
            cur.raw.append(c)
            i += 1
    return None if stack or pending else commands


def once(func):
    """Keep the answer of a function in its Command. Call it only after the text is parsed."""
    def answer(command):
        if func.__name__ not in command.known:
            command.known[func.__name__] = func(command)
        return command.known[func.__name__]
    return answer


@once
def args_are_data(command):
    """True when the command never runs the text of its arguments as shell commands."""
    ws, verb = command.words(), command.verb()
    if any(ASSIGN_RX.match(w) and SPLIT_RX.search(w) for w in command.prefix):
        return False  # PAGER="..." git log
    if verb == "git":
        rest = ws[1:]
        while rest and rest[0].startswith("-") and rest[0] != "-c":
            rest = rest[2 if rest[0] == "-C" else 1:]
        return bool(rest) and rest[0] in GIT_DATA and not any(w.startswith(("-O", "--open")) for w in rest)
    if verb == "gh":
        return len(ws) > 1 and ws[1] in GH_DATA
    if verb == "find":
        after = [os.path.basename(b) for a, b in zip(ws, ws[1:]) if a in FIND_ACTIONS]
        return all(v in FILE_READERS - NOT_DATA_VERBS - {"git"} or v in ("egrep", "fgrep") for v in after)
    return verb in FILE_READERS - NOT_DATA_VERBS or bool(CODE_VERB_RX.match(verb))


@once
def names_shell(command):
    """True when a word of the command, or a word inside a quoted word, is a shell."""
    return any(os.path.basename(t) in SHELLS for w in command.words() for t in words(w))


@once
def input_is_data(command):
    """True when the command never runs its input as shell commands."""
    ws, verb = command.words(), command.verb()
    if verb == "ssh":
        j = 1
        while j < len(ws) and ws[j].startswith("-"):
            j += 2 if len(ws[j]) == 2 and ws[j][1] in "BbcDEeFIiJLlmOoPpQRSWw" else 1
        remote = parse_commands(" ".join(ws[j + 1:]))
        # Without a remote command the login shell reads the input.
        return bool(ws[j + 1:]) and remote is not None and all(not r.verb() or input_is_data(r) for r in remote)
    if verb in ("docker", "podman", "kubectl", "su"):
        return not names_shell(command) and any(CODE_VERB_RX.match(os.path.basename(t)) for w in ws for t in words(w))
    return args_are_data(command)


@once
def written_files(command):
    """The base names of the files that the command, or its remote command, writes."""
    flat = [t for w in command.words() for t in words(w)]
    paths = REDIRECT_RX.findall(command.text())
    if "tee" in flat:
        paths += [w for w in flat[flat.index("tee") + 1:] if not w.startswith("-")]
    return {os.path.basename(p.strip("\"'")) for p in paths} - {"", "null"}


def pipe_is_data(command):
    """True when no later command of the pipeline runs its input as shell commands."""
    return all(input_is_data(c) for c in command.pipe[command.pipe.index(command) + 1:])


def output_is_data(command, commands, content):
    """True when no shell gets the output of the command through a pipe or a file.

    A file can be run by a name that the text does not show (make, a copy, a login shell). So a
    written file is data only when each other command is a known data reader. A file with the name
    of program code is a command only when a shell runs it, or when it is started directly without
    a "#!" line of its program. content is the text that the file can hold.
    """
    if not pipe_is_data(command):
        return False
    top = content.lstrip().split("\n", 1)[0]
    program_top = top.startswith("#!") and not any(os.path.basename(t) in SHELLS for t in top[2:].split())
    for writer in command.pipe[command.pipe.index(command):]:
        for name in written_files(writer):
            code = bool(CODE_FILE_RX.search(name)) and (program_top or not top.startswith("#!"))
            for other in commands:
                if other is writer:
                    continue
                if not code:
                    if other.verb() not in ASSIGNERS and not args_are_data(other):
                        return False
                elif name in other.text() and (names_shell(other) or other.verb() in ("eval", "source", ".")
                                               or not pipe_is_data(other) or (other.verb() == name and not program_top)):
                    return False
    return True


def stays_data(command, commands, content):
    """True when no shell gets the text that the command prints, at any level around it."""
    while True:
        if not output_is_data(command, commands, content):
            return False
        parent, via = command.parent, command.via
        if parent is None:
            return True
        if via == "$(" and parent.verb() in ASSIGNERS:
            if any_runner(commands):
                return False
        elif (via == "$(" and not args_are_data(parent)) or (via == "<(" and not input_is_data(parent)):
            return False
        command = parent


# Commands that only keep text in a variable. A later command can run it.
ASSIGNERS = {"", "for", "export", "local", "declare", "readonly"}


def any_runner(commands):
    """True when a command of the text can run what a variable or a function gives it."""
    return any(c.verb() not in ASSIGNERS and not args_are_data(c) for c in commands)


def code_commands(code):
    """The strings that program code gives to a shell, one on each line."""
    found = []
    for m in CODE_CALL_RX.finditer(code):
        if m.group(1):
            parts = ["".join(p) for p in CODE_STRING_RX.findall(m.group(1))]
            found += [p for p in parts if re.search(r"\s", p)]
        else:
            found.append(m.group(3))
    found += ["".join(m) for m in CODE_PIPE_RX.findall(code)]
    return "".join("\n" + f for f in found)


def drop_code_text(text, depth=0):
    """Return text without the parts that no shell reads. Only the environment rules use the result.

    "set" and "env" are common words in program code, in search patterns and in commit messages.
    Read as commands they caused about half of the blocks in the 30 days before 2026-12-26. Two
    kinds of text go: a here-document body and a quoted string, each one only when the command
    that gets it is a known data reader (args_are_data, input_is_data) and no shell gets its
    output (stays_data). In a string that a shell does run, the same is done one level down.
    The strings that program code gives to a shell stay, as lines at the end.
    When the text cannot be parsed it comes back as it is, so the rules read all of it.
    """
    commands = parse_commands(text) if depth < 4 else None
    if commands is None:
        return text
    runners = any_runner(commands)
    if any(c.feeds for c in commands) or (runners and re.search(r"\(\)\s*\{|\b(?:function|coproc)\s", text)):
        return text  # ">(...)", a function or a coprocess can give the text to a shell
    for c in commands:
        # The output of a loop or an "if" leaves at its last word.
        if c.verb() in ("done", "fi", "esac") and not output_is_data(c, commands, ""):
            return text
    edits, extra = [], ""
    for c in commands:
        for begin, end, expands in c.docs:
            body = text[begin:end]
            if not expands and input_is_data(c) and stays_data(c, commands, body):
                edits.append((begin, end, ""))
                names = written_files(c) if c.verb() in DOC_WRITERS else ()
                if c.verb() not in DOC_WRITERS or any(n in o.text() for n in names for o in commands if o is not c):
                    extra += code_commands(body)  # a program can run it: a note cannot
        for begin, end, whole in c.quotes:
            body = text[begin:end]
            if not SPLIT_RX.search(re.sub(r"\$\{[^}]*\}", "", body)):
                continue  # it cannot look like a command of its own
            assigns = c.verb() in ASSIGNERS and not runners
            if (assigns or args_are_data(c)) and stays_data(c, commands, body):
                edits.append((begin, end, "Q"))
                extra += code_commands(body)
            elif whole and c.verb() not in ASSIGNERS and stays_data(c, commands, body):
                inner = re.sub(r"\\([\"\\$`])", r"\1", body) if text[begin - 1] == '"' else body
                shorter = drop_code_text(inner, depth + 1)
                if shorter != inner:
                    edits.append((begin, end, shorter))
    out, pos = [], 0
    for begin, end, new in sorted(edits):
        out += [text[pos:begin], new]
        pos = end
    return "".join(out) + text[pos:] + extra


def env_hit(cmd):
    """Return (rule, words, verb index) of the first command that dumps an environment, or None."""
    try:
        text = drop_code_text(cmd)
    except Exception:
        text = cmd  # the parser must never open the guard
    for seg in split_segments(drop_document_data(text))[0]:
        ws = words(seg)
        i = strip_prefix(ws, strip_env=False)[0]
        rule = env_dump(ws, i)
        if rule:
            return rule, ws, i
    return None


def bash_hit(cmd, cwd=None):
    """Return (rule, kept words, verb index, cwd, all words) of the first blocked segment, or None.

    The verb index points into all words. Kept words leave out the words that only point a tool
    at a file (KEY=path assignments, ssh -i/-F/-o values). Both word lists are empty for
    proc-environ. cwd follows plain `cd DIR` segments before the blocked one. It becomes None
    (unknown) after any other directory change, or when the command has a subshell.

    A relative word is also checked as a path below cwd. A segment that only lists a secret path
    (a safe verb, or find without an action) is blocked when another command reads the names it
    prints: $(...) or backticks inside a command that is not quiet, or a pipe into xargs, a shell
    or a while loop.

    The environment rules read only the text that a shell reads (see drop_code_text). The path
    rules read all text except the here-documents that are only stored.
    """
    text = drop_document_data(normalize(cmd))
    if "/proc/" in text and "environ" in text:
        return "proc-environ", [], 0, cwd, []
    cwd = cwd or None
    hit = env_hit(normalize(cmd))
    if hit:
        return hit[0], hit[1], hit[2], cwd, hit[1]
    subshell = "(" in text or "`" in text
    segs, delims = split_segments(text)
    # Backticks are text, not a substitution, after a here-document operator (Markdown in a note),
    # and everywhere when the command has a Markdown fence or an odd number of them.
    m = HEREDOC_RX.search(text)
    doc_at, pos = (m.start() if m else len(text) + 1), 0
    if "``" in text or text.count("`") % 2:
        doc_at = -1
    # stack: one (kind, the outer command is quiet) pair for each open group.
    # verbs: the verb of the current command at each nesting level.
    stack, verbs, listing = [], [""], None
    for k, seg in enumerate(segs):
        if k and delims[k - 1] != "|":
            listing = None
        if seg.strip():
            ws = words(seg)
            i, safe_assign = strip_prefix(ws, strip_env=True)
            verb = os.path.basename(ws[i]) if i < len(ws) else ""
            kept = [w for w in ws if w not in safe_assign]
            if verb in ("ssh", "scp", "sftp"):
                # A key or config path is used, not printed. A remote command naming a secret path is not safe.
                kept = [w for j, w in enumerate(kept) if not (j and kept[j - 1] in SSH_FILE_FLAGS)
                        and not re.match(r"^-[iFo].", w)]
            names = secret_names(kept, cwd)
            blocked = bool(names)
            if verb in SAFE_VERBS and verb not in ("ssh", "scp", "sftp"):
                blocked = False
            if verb == "find" and not any(w in FIND_ACTIONS for w in ws) and not find_action_ahead(segs, delims, k):
                blocked = False
            if blocked:
                return names[0], kept, i, cwd, ws
            if names:
                hit = names[0], kept, i, cwd, ws
                if any(kind in ("$(", "`") and not quiet for kind, quiet in stack):
                    return hit
                listing = listing or hit
            elif listing and reads_names(ws, i):
                return listing
            if verb in ("cd", "pushd", "popd"):
                cwd = next_cwd(ws[i + 1:], cwd) if verb in ("cd", "pushd") and not subshell else None
            if not verbs[-1]:
                verbs[-1] = plain_verb(ws, i) or "="
        d = delims[k] if k < len(delims) else ""
        pos += len(seg) + len(d)
        if d == "`" and pos > doc_at:
            d = ";"
        if d in ("$(", "<(", ">(", "(", "{") or (d == "`" and not (stack and stack[-1][0] == "`")):
            stack.append((d, verbs[-1] in QUIET_VERBS))
            verbs.append("")
        elif d in (")", "}", "`"):
            if stack:
                stack.pop()
            if len(verbs) > 1:
                verbs.pop()
        elif d:
            verbs[-1] = ""
    return None


def next_cwd(args, cwd):
    """The directory after `cd ARGS`, or None when it is not known."""
    if not args or args == ["~"]:
        return HOME
    if len(args) != 1 or args[0].startswith("-"):
        return None
    if os.path.isabs(args[0]):
        return args[0]
    return os.path.join(cwd, args[0]) if cwd else None


def check_bash(cmd, cwd=None):
    hit = bash_hit(cmd, cwd)
    return hit[0] if hit else None


def below(path, root):
    """The path in absolute form. A relative path is taken below root. "" when it is not known."""
    if path == "~":
        return HOME
    if os.path.isabs(path):
        return path
    return os.path.normpath(os.path.join(root, path)) if path and root and os.path.isabs(root) else ""


def check_path_tool(tool, inp, cwd=None):
    # Grep's `pattern` is the content regex, not a path, so it is not checked.
    keys = ("path", "glob") if tool == "Grep" else ("file_path", "path", "pattern", "notebook_path")
    vals = [(k, normalize(str(inp.get(k) or ""))) for k in keys]
    # A relative path is below cwd. A relative glob is below the search path.
    base = below(dict(vals).get("path", ""), cwd) or cwd
    text = " ".join(v for _, v in vals)
    for n, rx in SECRET_RX:
        if rx.search(text):
            return n
    for k, v in vals:
        n = rule_below(v, base if k in ("glob", "pattern") else cwd)
        if n:
            return n
    if "/proc/" in text and "environ" in text:
        return "proc-environ"
    return None


# A path or host that a remote shell reads as one plain word.
REMOTE_WORD_RX = re.compile(r"^[A-Za-z0-9_@%+=:,./~-]+$")
HOST_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.@-]*$")
# Verbs whose secret path is usually a directory: the user gets `ls -la` for them.
DIR_VERBS = {"cd", "pushd", "find", "ls", "du", "tree"}


def quote_path(path):
    """Quote a local path for the shell. A leading "~/" stays outside the quotes, so the shell expands it."""
    if path == "~":
        return path
    if path.startswith("~/"):
        rest = path[2:]
        return "~/" + shlex.quote(rest) if rest else "~/"
    return shlex.quote(path)


def home_form(path):
    """Write a path below HOME as "~/...". The user's shell expands it again."""
    if path == HOME:
        return "~"
    if path.startswith(HOME + "/"):
        return "~" + path[len(HOME):]
    return path


def local_path(path, cwd):
    """Return the path in "~/" or absolute form, or None when it is relative and cwd is not known."""
    if path in ("~",) or path.startswith("~/"):
        return path
    if os.path.isabs(path):
        return home_form(path)
    if not cwd:
        return None
    while path.startswith("./"):
        path = path[2:]
    return home_form(cwd if path in ("", ".") else os.path.join(cwd, path))


def glob_base(pattern, path):
    """Return the directory part of a Glob call that has no wildcard. It can be relative."""
    match = GLOB_CHARS_RX.search(pattern)
    static = pattern[:match.start()] if match else pattern
    static = os.path.dirname(static) if match or not static.endswith("/") else static.rstrip("/")
    if os.path.isabs(static) or static == "~" or static.startswith("~/"):
        return static or "/"
    if not static:
        return path
    return os.path.join(path, static) if path else static


def secret_word(ws, rule, cwd=None):
    """Return the first word that names the secret path of the rule, without a prefix like KEY= or @.

    An option word with an attached value (-Ffile) is skipped: its path cannot be cut out safely.
    """
    rx = dict(SECRET_RX).get(rule)
    if rx is None:
        return None
    for w in ws:
        cand = w
        if ASSIGN_RX.match(cand) or (cand.startswith("-") and "=" in cand):
            cand = cand.split("=", 1)[1]
        elif cand.startswith("-"):
            continue
        # A word from a broken quote can keep a quote character at either end.
        cand = cand.lstrip("@<>").strip("\"'")
        if cand and rx.search(cand):
            return trim_trailing(cand, rx)
        full = below(cand, cwd) if cand and cand[0] not in "/~$" else ""
        if full and rx.search(full):
            return trim_trailing(full, rx)
    return None


# Punctuation that prose or a list leaves after a path: "~/.ssh," or "~/.ssh/config."
TRAILING_PUNCT = ",;:!?)]}>"


def trim_trailing(path, rx):
    """Remove trailing punctuation from a path. A "." stays when it ends "." or ".." after a slash.

    The original path comes back when the trimmed one no longer matches the rule.
    """
    out = path
    while out:
        if out[-1] in TRAILING_PUNCT:
            out = out[:-1]
        elif out[-1] == "." and len(out) > 1 and out[-2] not in "./":
            out = out[:-1]
        else:
            break
    return out if out and rx.search(out) else path


def remote_read_command(host, path, sudo, opts=()):
    """`ssh [opts] host [sudo] cat -- path`, or "" when the host or path is not one plain word.

    ssh joins its arguments and the remote shell parses them again. So the remote path must
    be a plain word: no space, redirect, quote or other shell character.
    """
    path = home_form(path)
    if not HOST_RX.match(host) or not REMOTE_WORD_RX.match(path):
        return ""
    # Quoted, so the local shell keeps "~" and the remote shell expands it to the remote home.
    return " ".join(["ssh"] + list(opts) + [host] + (["sudo"] if sudo else []) + ["cat", "--", shlex.quote(path)])


def ssh_read_command(ws, i, rule):
    """For `ssh [opts] host remote-command`: a command that prints the remote secret file.

    Only -p, -l and -i are kept. Other options can run a local command (-F, -o ProxyCommand)
    or route through another host (-J).
    """
    keep_flags = {"-p", "-l", "-i"}
    value_flags = set("-" + c for c in "BbcDEeFIiJLlmOoPpQRSWw")
    opts, j = [], i + 1
    while j < len(ws) and ws[j].startswith("-"):
        if ws[j] == "--":
            j += 1
            break
        if len(ws[j]) > 2 and ws[j] not in value_flags and "-" + ws[j][-1] in value_flags:
            # A bundle like -tp ends with a value flag: its value is the next word. Not parsed.
            return ""
        if ws[j] in value_flags and j + 1 < len(ws):
            if ws[j] in keep_flags:
                value = home_form(ws[j + 1])
                if not REMOTE_WORD_RX.match(value):
                    return ""
                opts += [ws[j], quote_path(value)]
            j += 2
        else:
            j += 1
    if j >= len(ws):
        return ""
    host = ws[j]
    # The remote shell splits the remote command again, so split it here too.
    remote = [t for w in ws[j + 1:] for t in words(w)]
    path = secret_word(remote, rule)
    if not path:
        return ""
    return remote_read_command(host, path, "sudo" in remote, opts)


def container_env_command(ws, i):
    """For `docker|podman|kubectl [compose] exec ... env`: the same exec with env as the only command."""
    verb = os.path.basename(ws[i])
    try:
        k = ws.index("exec", i + 1)
    except ValueError:
        return ""
    middle = ws[i + 1:k]
    if middle not in ([], ["compose"]):
        return ""
    value_flags = {"-u", "-w", "-e", "-n", "-c", "--user", "--workdir", "--env", "--namespace", "--container"}
    keep = {"-n", "-c", "--namespace", "--container"} if verb == "kubectl" else set()
    rest = ws[k + 1:]
    opts, j = [], 0
    while j < len(rest) and rest[j].startswith("-"):
        if rest[j] in value_flags and j + 1 < len(rest):
            if rest[j] in keep:
                opts += [rest[j], shlex.quote(rest[j + 1])]
            j += 2
        else:
            j += 1
    if j >= len(rest) or rest[j] == "--":
        return ""
    sep = ["--"] if verb == "kubectl" else []
    return " ".join([verb] + middle + ["exec"] + opts + [shlex.quote(rest[j])] + sep + ["env"])


def bash_user_command(cmd, cwd=None):
    """Return a read-only command that shows the user the secret of a blocked Bash call.

    The command is built from the secret path or the rule, never copied from the blocked
    command: a blocked command can come from a prompt injection and must not reach the user.
    Returns "" when no safe command can be built. Nothing here touches the file system.
    """
    hit = bash_hit(cmd, cwd)
    if not hit:
        return ""
    rule, kept, i, cwd, ws = hit
    if rule == "proc-environ":
        m = re.search(r"/proc/[0-9a-z]+/environ\b", normalize(cmd))
        return "tr '\\0' '\\n' < " + m.group(0) if m else ""
    if rule in ("bare-env", "export-dump", "set-dump"):
        return "printenv"
    if rule == "printenv":
        names = [w for w in ws[i + 1:] if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", w)]
        return " ".join(["printenv"] + names[:1])
    if rule == "ps-environ":
        return "ps eww"
    if rule == "systemctl-environment":
        units = [w for w in ws[ws.index("show") + 1:] if not w.startswith("-") and "Environment" not in w]
        user = ["--user"] if "--user" in ws else []
        return " ".join(["systemctl"] + user + ["show", shlex.quote(units[0]), "-p", "Environment"]) if units else ""
    if rule == "container-env":
        return container_env_command(ws, i)
    verb = os.path.basename(ws[i]) if i < len(ws) else ""
    sudo = "sudo" in ws[:i]
    if verb == "ssh":
        return ssh_read_command(ws, i, rule)
    rx = dict(SECRET_RX).get(rule)
    for w in kept:
        # scp/rsync form host:/path names a remote file.
        m = re.match(r"^([^:/\s]+):(/(?!/).*)$", w)
        if rx and m and rx.search(m.group(2)):
            return remote_read_command(m.group(1), m.group(2), False)
    path = secret_word(kept, rule, cwd)
    path = local_path(path, cwd) if path else None
    if not path:
        return ""
    as_dir = verb in DIR_VERBS or path.endswith("/")
    return "{}{} {}".format("sudo " if sudo else "", "ls -la --" if as_dir else "cat --", quote_path(path))


def user_command(tool, inp, cwd=None):
    """Return one read-only shell command that shows the user what the blocked call would show."""
    if tool == "Bash":
        return bash_user_command(str(inp.get("command", "")), cwd)
    if tool in ("Read", "NotebookRead"):
        raw = str(inp.get("file_path") or inp.get("notebook_path") or inp.get("path") or "")
        path = local_path(raw, cwd) if raw else None
        return "cat -- " + quote_path(path) if path else ""
    if tool == "Grep":
        path = local_path(str(inp.get("path") or ""), cwd)
        if not path:
            return ""
        cmd = "grep -rn"
        if inp.get("glob"):
            cmd += " --include=" + shlex.quote(str(inp["glob"]))
        return "{} -e {} -- {}".format(cmd, shlex.quote(SEARCH_PLACEHOLDER), quote_path(path))
    if tool == "Glob":
        path = local_path(glob_base(str(inp.get("pattern", "")), str(inp.get("path") or "")), cwd)
        return "ls -la -- " + quote_path(path) if path else ""
    return ""


def safe_user_command(tool, inp, cwd=None):
    """user_command that never raises. A failure gives no command; the block stays."""
    try:
        return user_command(tool, inp, cwd)
    except Exception:
        return ""


def deny_reason(rule, command):
    reason = ("secret-guard: blocked ({}). The output would put secret file contents or a process "
              "environment into the transcript. Do not look for another way to read it. When metadata, a "
              "masked value or a fingerprint is enough, use a command that prints only that.").format(rule)
    if command:
        reason += ("\nIf the user needs to see it, give them this command in a fenced bash code block. "
                   "Tell them to run it in a terminal outside Claude: not with \"!\" in Claude and not in "
                   "a terminal that Claude can read. Do not run it yourself.")
        if shlex.quote(SEARCH_PLACEHOLDER) in command:
            reason += (" The command has {} in place of the search pattern. Do not fill it in. Tell the user "
                       "to type their search text there.").format(shlex.quote(SEARCH_PLACEHOLDER))
        reason += "\n" + command
    else:
        reason += ("\nIf the user needs to see it, tell them which file or variable it is. They can look "
                   "at it in a terminal outside Claude.")
    return reason


def check_local(argv):
    """--check-local [FILE]: print the state of the local file. Exit 0 when it is missing or valid."""
    if len(argv) > 1:
        print("usage: secret-guard.py --check-local [FILE]", file=sys.stderr)
        return 2
    path = argv[0] if argv else LOCAL_FILE
    if not os.path.exists(path):
        print("missing: {} (optional; only the built-in rules apply)".format(path))
        return 0
    rules, problems = parse_local_paths(path)
    if not problems:
        print("ok: {} ({} local rules)".format(path, len(rules)))
        return 0
    print("PROBLEM: {} ({} local rules apply, {} problems)".format(path, len(rules), len(problems)))
    for problem in problems:
        print("  " + problem)
    print("  The hook skips what is broken and logs it as local-config-error. Fix the file.")
    return 1


def main():
    if sys.argv[1:2] == ["--check-local"]:
        return check_local(sys.argv[2:])
    data = json.load(sys.stdin)
    tool, inp = data.get("tool_name", ""), data.get("tool_input") or {}
    cwd = str(data.get("cwd") or "") or None
    if tool == "Bash":
        rule = check_bash(inp.get("command", ""), cwd)
    elif tool in ("Read", "Grep", "Glob", "NotebookRead"):
        rule = check_path_tool(tool, inp, cwd)
    else:
        rule = None
    if not rule:
        return
    log(tool, rule)
    command = safe_user_command(tool, inp, cwd)
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                             "permissionDecision": "deny",
                                             "permissionDecisionReason": deny_reason(rule, command)}}))


if __name__ == "__main__":
    sys.exit(main())
