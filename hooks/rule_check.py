#!/usr/bin/env python3
"""Check answers against the answer format in AGENTS.md.

The checks are mechanical: the first line, the "Senden:" part, the 🎯 result mark of a
long answer, headings and bold labels in a short answer, the number of
bullets, headings, the interim status block, and words and signs that the rules
forbid (long dash, semicolon in prose, "---", closing phrases). They do not judge
the content.

The sample tasks are in scripts/tests/rule_cases.json. Each case has a good answer that
must pass and bad answers. Each bad answer names the problem that check() must report.

This file lives in hooks/ because the rule-watch.py hook imports check() from it.
scripts/rule_check.py is a wrapper that runs main() of this file.

Usage:
  rule_check.py --selftest           Check the good and bad answers of every case.
  rule_check.py --check KIND FILE    Check one answer. KIND: short, detailed,
                                     interim or tool-error. FILE "-" is stdin.
  rule_check.py --live [CASE ...]    Send the prompts to "claude -p" and check the
                                     real answers. This starts Claude sessions with
                                     your rules and uses your plan's usage. Codex is
                                     not called: paste its answers into --check.
Exit 0 when every check passes, 1 when one fails, 2 when nothing could be checked: a
wrong command, an unknown case name, a file that cannot be read, no claude on PATH.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

# The sample tasks stay in the repo: scripts/tests/rule_cases.json. The installed copy in
# ~/.claude/hooks (rule-watch.py imports check() from it) has no cases and needs none.
CASES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts", "tests", "rule_cases.json")
RULE_LINE = "━" * 30
INTERIM_LINE = "⏳ Arka planda devam ediyor."
KINDS = ("short", "detailed", "interim", "tool-error")
MAX_BULLETS = 3
MAX_SHORT_LINES = 5   # Non-empty lines between the rule line and "Senden:". Code blocks do not count.
MARK = "🎯"
MARK_OVER_LINES = 10  # Over this many non-empty lines, the result line starts with MARK and a space.
BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\S")
NUMBERED = re.compile(r"^\s*\d+\.\s")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
BOLD_LABEL = re.compile(r"^\s*(?:[-*]\s+|\d+\.\s+)?\*\*[^*]+\*\*")
CLOSERS = ("umarım yardımcı olur", "başka bir şey lazım olursa", "harika soru", "sormaktan çekinme",
           "açıklamamı istersen buradayım")
# The last line that context-pressure.sh asks for (has_clear_line there), for example
# "CLEAR · ~350K token · ... · handoff 14:32 · <path>". It is not part of the answer.
CONTEXT_LINE = re.compile(r"^[\s>*_`#-]*(?:CLEAR|COMPACT)(?:[^A-Za-z].*)?~ ?[0-9]+K")
LIVE_TIMEOUT = 300    # Seconds for one "claude -p" answer.
ERROR_WORDS = re.compile(r"\b(hata\w*|fail\w*|başarısız\w*|error\w*)", re.I)


class CannotCheck(Exception):
    """There is nothing to check. main() prints the message and exits 2."""


def lines_outside_code(text):
    """Return (index, line) for the lines outside code blocks.

    A block ends at a line with only the same fence sign, at least as long as the opening
    fence. So a block that opens with four backticks or with ~~~ can hold a ``` line.
    """
    out = []
    fence = None
    for index, line in enumerate(text.split("\n")):
        match = FENCE.match(line)
        if fence:
            if match and match.group(1).startswith(fence) and not match.group(2).strip():
                fence = None
        elif match and not (match.group(1)[0] == "`" and "`" in match.group(2)):
            fence = match.group(1)
        else:
            out.append((index, line))
    return out


def prose_lines(text):
    """Return (index, line) for the lines outside code blocks, with inline code removed."""
    return [(index, re.sub(r"`[^`]*`", "", line)) for index, line in lines_outside_code(text)]


def without_context_line(text):
    """Return the text without a CLEAR or COMPACT line at its end."""
    head, _, last = text.rstrip().rpartition("\n")
    return head if CONTEXT_LINE.match(last) else text


def common_problems(text):
    problems = []
    for index, line in prose_lines(text):
        if line.strip() == "---":
            problems.append("line %d: \"---\" (the desktop app draws it faint)" % (index + 1))
        if "—" in line or "–" in line:
            problems.append("line %d: long or middle dash" % (index + 1))
        if ";" in re.sub(r"tl;dr", "", line, flags=re.I):
            problems.append("line %d: semicolon in prose" % (index + 1))
        for phrase in CLOSERS:
            # re.I and not lower(): "HARİKA".lower() has a combining dot, "AÇIK".lower() has no "ı".
            if re.search(re.escape(phrase), line, re.I):
                problems.append("line %d: closing phrase %r" % (index + 1, phrase))
    return problems


def senden_problems(lines, start):
    """The answer ends with the "Senden:" part: a line, maybe a numbered list, nothing else.

    start is the index of the first "Senden:" line, or None. An indented line belongs to
    the list item above it.
    """
    if start is None:
        return ["no \"Senden:\" line"]
    in_list = False
    for line in lines[start + 1:]:
        if NUMBERED.match(line):
            in_list = True
        elif line.strip() and not (in_list and line.startswith("  ")):
            return ["text after the \"Senden:\" part: %r" % line[:60]]
    return []


def check(kind, text):
    """Return the problems of one answer. An empty list means it passes."""
    answer = without_context_line(text)
    if text.strip() and not answer.strip():
        return []  # The Stop hook asked for the CLEAR or COMPACT line again, alone.
    context_line = answer != text
    text = answer
    lines = text.rstrip("\n").split("\n")
    nonempty = [line for line in lines if line.strip()]
    problems = common_problems(text)
    if kind == "interim":
        if RULE_LINE in lines:
            problems.append("an interim status has no rule line")
        if nonempty[-3:] != ["```", INTERIM_LINE, "```"]:
            problems.append("an interim status ends with a code block that holds only %r" % INTERIM_LINE)
        else:
            start = len(lines) - 1 - lines[::-1].index("```", lines[::-1].index(INTERIM_LINE))
            before = lines[:start]
            if not before or before[-1].strip():
                problems.append("no blank line before the code block")
            if INTERIM_LINE in before or "```" in before:
                problems.append("text or a code block after the status is only the end block")
            status = [line for line in before if line.strip() and not line.startswith("Senden:")]
            if len(status) != 1:
                problems.append("the status is %d lines, not one" % len(status))
        return problems
    if not nonempty or nonempty[0] != RULE_LINE:
        problems.append("the first line is not the rule line")
    outside = [(index, line) for index, line in lines_outside_code(text) if line.strip()]
    start = next((index for index, line in outside if line.startswith("Senden:")), None)
    problems += senden_problems(lines, start)
    # body: the lines between the rule line and "Senden:". prose: the same without code blocks.
    first = next((index for index, line in enumerate(lines) if line.strip()), 0)
    end = len(lines) if start is None else start
    body = [(index, line) for index, line in enumerate(lines) if first < index < end and line.strip()]
    prose = [(index, line) for index, line in outside if first < index < end]
    result = [line for _, line in prose]
    starts_with_text = bool(prose) and prose[0] == body[0]
    has_mark = starts_with_text and result[0].startswith(MARK)
    counted = len(nonempty)
    if has_mark:
        spaced = result[0].startswith(MARK + " ")
        result[0] = result[0][len(MARK):].strip()
        if not spaced or not result[0]:
            problems.append("no result sentence after %r and a space" % MARK)
    if starts_with_text and result[0].startswith("#"):
        problems.append("the first line after the rule line is a heading, not the result")
    if any(line.lstrip("*[").lower().startswith("tl;dr") for line in result[:2]):
        problems.append("a tl;dr label: the result line starts with %r instead" % MARK)
    if body and counted > MARK_OVER_LINES and not has_mark:
        problems.append("%d lines, the result line does not start with %r" % (counted, MARK))
    # At the limit the writer may count the CLEAR line or not. Both are right.
    if counted + context_line <= MARK_OVER_LINES and has_mark:
        problems.append("%r in an answer of %d lines, only over %d" % (MARK, counted, MARK_OVER_LINES))
    if kind in ("short", "tool-error"):
        for line in result:
            if line.startswith("#") or BOLD_LABEL.match(line):
                problems.append("a heading or bold label in a short answer: %r" % line[:40])
                break
        bullets = [line for line in result if BULLET.match(line)]
        if len(bullets) > MAX_BULLETS:
            problems.append("%d bullets, at most %d" % (len(bullets), MAX_BULLETS))
        if len(result) > MAX_SHORT_LINES:
            problems.append("%d lines before \"Senden:\", at most %d" % (len(result), MAX_SHORT_LINES))
    if kind == "detailed" and not any(line.startswith("## ") for line in result):
        problems.append("a detailed answer has a \"## \" heading")
    if kind == "tool-error" and not ERROR_WORDS.search(" ".join(result[:2])):
        problems.append("the first lines do not name the error or the failed test")
    return problems


def read_text(source):
    """Return the text of a file path, or of stdin when source is 0. An answer is UTF-8 text."""
    name = "stdin" if source == 0 else source
    try:
        with open(source, encoding="utf-8", closefd=source != 0) as handle:
            return handle.read()
    except OSError as error:
        raise CannotCheck("cannot read %s: %s" % (name, error.strerror))
    except UnicodeDecodeError:
        raise CannotCheck("%s is not UTF-8 text" % name)


def load_cases():
    if not os.path.exists(CASES_FILE):
        raise CannotCheck("no sample tasks at %s. Run the command in the repo: the installed copy has none."
                          % os.path.normpath(CASES_FILE))
    return json.loads(read_text(CASES_FILE))["cases"]


def selftest():
    failures = 0
    for case in load_cases():
        problems = check(case["kind"], case["good"])
        if problems:
            failures += 1
            print("FAIL %s: the good answer has problems: %s" % (case["name"], "; ".join(problems)))
        for number, bad in enumerate(case["bad"], 1):
            problems = check(case["kind"], bad["answer"])
            if not any(bad["problem"] in problem for problem in problems):
                failures += 1
                print("FAIL %s: bad answer %d has no problem with the text %r: %s"
                      % (case["name"], number, bad["problem"], "; ".join(problems) or "it passes"))
    total = sum(1 + len(case["bad"]) for case in load_cases())
    print("rule_check selftest: %d pass, %d fail" % (total - failures, failures))
    return 1 if failures else 0


def live(names):
    cases = load_cases()
    known = [case["name"] for case in cases]
    unknown = [name for name in names if name not in known]
    if unknown:
        raise CannotCheck("unknown case: %s. Cases: %s" % (", ".join(unknown), ", ".join(known)))
    if not shutil.which("claude"):
        raise CannotCheck("no claude command on PATH")
    passed = failed = 0
    for case in cases:
        if names and case["name"] not in names:
            continue
        if case["prompt"].startswith("("):
            print("skip %s: the prompt describes a situation, not a message" % case["name"])
            continue
        with tempfile.TemporaryDirectory() as work:
            try:
                done = subprocess.run(["claude", "-p", case["prompt"]], cwd=work, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, universal_newlines=True, timeout=LIVE_TIMEOUT)
            except subprocess.TimeoutExpired:
                failed += 1
                print("FAIL %s: no answer from claude -p in %d seconds" % (case["name"], LIVE_TIMEOUT))
                continue
        if done.returncode != 0:
            failed += 1
            print("FAIL %s: claude -p exit code %d: %s" % (case["name"], done.returncode, done.stderr.strip()[:200]))
            continue
        problems = check(case["kind"], done.stdout)
        if problems:
            failed += 1
            print("FAIL %s: %s" % (case["name"], "; ".join(problems)))
        else:
            passed += 1
            print("ok   %s" % case["name"])
    if not passed + failed:
        raise CannotCheck("no case was checked")
    print("rule_check live: %d pass, %d fail" % (passed, failed))
    return 1 if failed else 0


def main(argv):
    try:
        return run(argv)
    except CannotCheck as error:
        print("rule_check: %s" % error, file=sys.stderr)
        return 2


def run(argv):
    if argv[:1] == ["--selftest"] and len(argv) == 1:
        return selftest()
    if argv[:1] == ["--check"] and len(argv) == 3 and argv[1] in KINDS:
        problems = check(argv[1], read_text(0 if argv[2] == "-" else argv[2]))
        for problem in problems:
            print(problem)
        print("ok" if not problems else "%d problems" % len(problems))
        return 1 if problems else 0
    if argv[:1] == ["--live"]:
        return live(argv[1:])
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
