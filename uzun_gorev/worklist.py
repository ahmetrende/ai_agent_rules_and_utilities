"""The work list of a long task (liste.md): parse it, count it, repair it.

One row is one job: "- [ ] 3. Check the backups → bulgular/03.md". Sections edit the
text of a row while they work, so a row is matched by its number and never by its text.
"""
import os
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

MARKS = (" ", "x", "-", "?", "!")
OPEN, DONE, DROPPED, QUESTION, FAILED = MARKS

# Any bullet and any single mark. An unknown mark ("[~]", "[]") counts as open: a job that
# nobody can read must not disappear from the counts.
_ROW = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])\s+\[(.?)\]\s+(.*)$")
# "3. text", "3.1. text" and "3.1 text". "2 files" is text: one number needs its dot.
_NUMBER = re.compile(r"^(?:(\d+(?:\.\d+)+)\.?|(\d+)\.)\s+")
_FINDINGS = re.compile(r"bulgular/[^\s)`\]]+\.md")


@dataclass(frozen=True)
class Row:
    line: int
    mark: str
    key: str
    text: str


def _number(text: str) -> Optional[str]:
    match = _NUMBER.match(text)
    return (match.group(1) or match.group(2)) if match else None


def row_key(text: str) -> str:
    return _number(text) or text.split(" → ")[0].split(" (")[0].strip()


def parse(text: str) -> List[Row]:
    rows = []
    for index, line in enumerate(text.split("\n")):
        match = _ROW.match(line.rstrip("\r"))
        if match:
            body = match.group(3).strip()
            mark = match.group(2).lower()
            rows.append(Row(index, mark if mark in MARKS else OPEN, row_key(body), body))
    return rows


def counts(text: str) -> Dict[str, int]:
    found = {mark: 0 for mark in MARKS}
    for row in parse(text):
        found[row.mark] += 1
    return found


def _set_mark(line: str, mark: str) -> str:
    return re.sub(r"\[.?\]", lambda _: "[%s]" % mark, line, count=1)


def number_rows(text: str) -> str:
    """Give every row a unique number. Rows that have one keep it, a repeated one changes."""
    lines = text.split("\n")
    used = set()  # numbers given so far, and the ones that later rows hold
    for row in parse(text):
        number = _number(row.text)
        if number:
            used.add(number)
    seen = set()
    parents: List[Tuple[int, str]] = []  # (indent, number) of the rows above this one
    for row in parse(text):
        match = _ROW.match(lines[row.line].rstrip("\r"))
        indent = len(match.group(1).expandtabs(4))
        while parents and parents[-1][0] >= indent:
            parents.pop()
        number = _number(row.text)
        if number is None or number in seen:
            prefix = parents[-1][1] + "." if parents else ""
            depth = prefix.count(".")
            last = [int(n.split(".")[-1]) for n in used if n.startswith(prefix) and n.count(".") == depth]
            body = _NUMBER.sub("", row.text, count=1) if number else row.text
            number = prefix + str(max(last, default=0) + 1)
            lines[row.line] = "%s- [%s] %s. %s" % (match.group(1), row.mark, number, body)
        used.add(number)
        seen.add(number)
        parents.append((indent, number))
    return "\n".join(lines)


def closed_between(before: str, after: str) -> int:
    """Rows that left the open state. A row that was added and closed counts too, and so does
    a question that was answered and done within the section."""
    old = {row.key: row.mark for row in parse(before)}
    return sum(1 for row in parse(after)
               if (row.mark != OPEN and old.get(row.key, OPEN) == OPEN)
               or (row.mark in (DONE, FAILED) and old.get(row.key) == QUESTION))


def restore_lost(before: str, after: str) -> Tuple[str, List[str]]:
    """Add the rows of "before" that "after" no longer has. They come back open."""
    keys = {row.key for row in parse(after)}
    lost = [row.text for row in parse(before) if row.key not in keys]
    if not lost:
        return after, []
    if after and not after.endswith("\n"):
        after += "\n"
    return after + "".join("- [ ] %s\n" % text for text in lost), lost


def findings_path(row: Row) -> Optional[str]:
    """The findings file of a row, relative to the task folder. Never a path outside it."""
    match = _FINDINGS.search(row.text)
    if not match or ".." in match.group(0).split("/"):
        return None
    return match.group(0)


def _has_findings(row: Row, folder: str) -> bool:
    path = findings_path(row)
    if not path:
        return False
    try:
        return os.path.getsize(os.path.join(folder, path)) > 0
    except OSError:
        return False


def reopen_without_findings(text: str, folder: str) -> Tuple[str, List[str]]:
    """Open the closed rows ([x], [!]) whose findings file is missing or empty."""
    lines = text.split("\n")
    opened = []
    for row in parse(text):
        if row.mark in (DONE, FAILED) and not _has_findings(row, folder):
            lines[row.line] = _set_mark(lines[row.line], OPEN)
            opened.append(row.text)
    return "\n".join(lines), opened


def reopen_dropped(before: str, after: str) -> Tuple[str, List[str]]:
    """Open the rows that became [-] without a decision of the user in the row."""
    old = {row.key: row.mark for row in parse(before)}
    lines = after.split("\n")
    opened = []
    for row in parse(after):
        if row.mark == DROPPED and old.get(row.key) != DROPPED and " Karar: " not in row.text:
            lines[row.line] = _set_mark(lines[row.line], OPEN)
            opened.append(row.text)
    return "\n".join(lines), opened


def answer(text: str, key: str, decision: str) -> str:
    """Write a decision to a [?] row and open the row again."""
    lines = text.split("\n")
    for row in parse(text):
        if row.key == key.strip().rstrip(".") and row.mark == QUESTION:
            line = _set_mark(lines[row.line].rstrip(), OPEN)
            lines[row.line] = "%s Karar: %s" % (line, " ".join(decision.split()))
            return "\n".join(lines)
    raise ValueError(key)
