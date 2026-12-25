#!/usr/bin/env python3
"""Export the part of the rules that a bot can use.

A bot that does not read CLAUDE.md keeps a copy of these rules in its own repo.
Example: a Claude Agent SDK bot that runs with setting_sources=[]. This script
gives the text of that copy and a manifest. The bot's repo compares the manifest
with the one it stored, to see when its copy is out of date.

exports/bot.json names what goes out:
  sections  "## " sections of AGENTS.md, by heading text, in this order. An
            import line in a section is replaced by the text of its file.
  skills    folders in skills/. The bot copies their files.
  line_edits  changes to single lines of the listed sections, for lines that do
            not fit a bot. Each edit has "section", "old" (the whole line, as in
            AGENTS.md) and "new" (the new line, or null to delete the line).
            Edits run before import lines are replaced, so an edit can delete an
            import line. After the edits, runs of empty lines outside code
            blocks become one empty line.

The rules text includes the local/ files of the machine that runs the script,
for example local/override.md.

Usage:
  bot_rules.py --print      Print the rules text.
  bot_rules.py --manifest   Print a JSON manifest: the source commit, the sha256
                            of the rules text and the sha256 of each skill file.
                            "dirty" is true when a file that makes the export
                            differs from the commit. "untracked_imports" gives
                            the path and sha256 of each imported file that git
                            does not track, for example a local/ file. The key
                            is there only when there is such a file.
  bot_rules.py --check      Check that each section and skill in exports/bot.json
                            exists once and is listed once, that the "old" line of
                            each edit is in its section once and is edited once,
                            and that "new" is a line or null. Exit 1 on a problem.
"""

import hashlib
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import codex_rules  # noqa: E402  (same folder: import handling is shared)

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AGENTS_FILE = os.path.join(REPO_DIR, "AGENTS.md")
CONFIG_FILE = os.path.join(REPO_DIR, "exports", "bot.json")
HEADING = re.compile(r"^## (.+?)\s*$")
HEADER = ("<!-- Exported by ai_agent_rules scripts/bot_rules.py. Do not edit this copy. "
          "Sync it from the source repo. -->")
SOURCES = ("AGENTS.md", "generated", "skills", "exports", "scripts/bot_rules.py", "scripts/codex_rules.py")
EDIT_KEYS = ("section", "old", "new")


def load_config():
    with open(CONFIG_FILE, encoding="utf-8") as handle:
        data = json.load(handle)
    return (list(data.get("sections", [])), list(data.get("skills", [])),
            list(data.get("line_edits", [])))


def split_sections(text):
    """Return (sections, counts). sections maps a "## " heading to its lines.

    Headings inside code blocks do not start a section. A "# " heading ends one.
    """
    sections, counts, current = {}, {}, None
    for line, in_code in codex_rules.mark_code(text.split("\n")):
        if not in_code:
            match = HEADING.match(line)
            if match:
                current = match.group(1)
                counts[current] = counts.get(current, 0) + 1
                sections[current] = []
            elif line.startswith("# "):
                current = None
        if current is not None:
            sections[current].append(line)
    return sections, counts


def apply_edits(lines, edits):
    out = list(lines)
    for edit in edits:
        index = out.index(edit["old"])
        if edit["new"] is None:
            del out[index]
        else:
            out[index] = edit["new"]
    return out


def collapse_empty_lines(lines):
    out = []
    for line, in_code in codex_rules.mark_code(lines):
        if not in_code and not line.strip() and out and not out[-1].strip():
            continue
        out.append(line)
    return out


def render(names, edits, used=None):
    """Return the rules text. When used is a list, the path of each imported file is added to it."""
    sections, _ = split_sections(codex_rules.read_text(AGENTS_FILE))
    parts = [HEADER]
    for name in names:
        lines = apply_edits(sections[name], [e for e in edits if e.get("section") == name])
        lines = codex_rules.expand_lines(collapse_empty_lines(lines), os.path.dirname(AGENTS_FILE), used=used)
        parts.append("\n".join(lines).strip("\n"))
    return "\n\n".join(parts) + "\n"


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def file_entry(path):
    return {"path": path, "sha256": sha256_file(os.path.join(REPO_DIR, path))}


def git(*args):
    """Return the output of a git command in the repo, or None when it fails."""
    try:
        return subprocess.run(["git", "-C", REPO_DIR, *args], capture_output=True, encoding="utf-8",
                              errors="surrogateescape", check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None


def git_files(*args):
    """Return the paths that "git ls-files" prints, relative to the repo."""
    return [path for path in (git("ls-files", "-z", *args) or "").split("\0") if path]


def walk_files(base):
    return [os.path.relpath(os.path.join(root, name), REPO_DIR)
            for root, _, files in os.walk(os.path.join(REPO_DIR, base)) for name in files]


def file_order(path):
    """Return a sort key that puts the files of a folder before its subfolders."""
    folder, name = os.path.split(path)
    return [(1, part) for part in folder.split(os.sep)] + [(0, name)]


def skill_files(skill):
    """Return the entries of the skill files. Files that git ignores are not in the list."""
    base = os.path.join("skills", skill)
    paths = git_files("--cached", "--others", "--exclude-standard", "--", base) or walk_files(base)
    return [file_entry(path) for path in sorted(paths, key=file_order)
            if os.path.isfile(os.path.join(REPO_DIR, path)) and "__pycache__" not in path.split(os.sep)
            and not path.endswith((".pyc", ".DS_Store"))]


def import_state(used):
    """Return (tracked paths, entries of the files that git does not track) for the imported files."""
    paths = sorted({os.path.relpath(path, REPO_DIR) for path in used})
    # git fails for a path outside the repo.
    inside = [path for path in paths if path.split(os.sep)[0] != os.pardir]
    tracked = git_files("--", *inside) if inside else []
    return tracked, [file_entry(path) for path in paths if path not in tracked]


def manifest(names, skills, edits):
    used = []
    rules = render(names, edits, used)
    tracked, untracked = import_state(used)
    commit = git("rev-parse", "HEAD")
    status = git("status", "--porcelain", "--", *SOURCES, *tracked)
    known = commit is not None and status is not None
    data = {
        "source": "ai_agent_rules",
        "commit": commit.strip() if known else None,
        "dirty": bool(status.strip()) if known else None,
        "sections": names,
        "rules_sha256": sha256_text(rules),
        "skills": [{"name": skill, "files": skill_files(skill)} for skill in skills],
    }
    if untracked:
        data["untracked_imports"] = untracked
    return data


def repeated(items):
    return sorted({item for item in items if items.count(item) > 1})


def edit_problems(edit):
    """Return the problems of the keys and values of one line edit."""
    where = "line edit in \"## %s\"" % edit["section"]
    found = ["%s has an unknown key %r" % (where, key) for key in edit if key not in EDIT_KEYS]
    if not isinstance(edit.get("old"), str):
        found.append("%s has no \"old\" line" % where)
    if "new" not in edit:
        found.append("%s has no \"new\" key. Use null to delete the line" % where)
    elif not isinstance(edit["new"], (str, type(None))):
        found.append("%s: \"new\" is not a line or null" % where)
    return found


def problems(names, skills, edits):
    sections, counts = split_sections(codex_rules.read_text(AGENTS_FILE))
    found = ["section listed twice: %r" % name for name in repeated(names)]
    found += ["skill listed twice: %r" % skill for skill in repeated(skills)]
    for name in names:
        if counts.get(name, 0) == 0:
            found.append("no \"## %s\" section in AGENTS.md" % name)
        elif counts[name] > 1:
            found.append("%d \"## %s\" sections in AGENTS.md" % (counts[name], name))
    for skill in skills:
        if not codex_rules.SKILL_NAME.match(skill) or \
                not os.path.isfile(os.path.join(REPO_DIR, "skills", skill, "SKILL.md")):
            found.append("no skill %r in skills/" % skill)
    edited = []
    for edit in edits:
        name, old = edit.get("section"), edit.get("old")
        if name not in names:
            found.append("line edit for a section that is not exported: %r" % name)
            continue
        found += edit_problems(edit)
        if name not in sections or not isinstance(old, str):
            continue
        edited.append((name, old))
        if sections[name].count(old) != 1:
            found.append("line edit: %d lines in \"## %s\" are %r"
                         % (sections[name].count(old), name, old[:60]))
    found += ["two line edits in \"## %s\" change %r" % (name, old[:60]) for name, old in repeated(edited)]
    return found


def main(argv):
    if len(argv) != 1 or argv[0] not in ("--print", "--manifest", "--check"):
        print("usage: bot_rules.py --print|--manifest|--check", file=sys.stderr)
        return 2
    names, skills, edits = load_config()
    found = problems(names, skills, edits)
    if argv[0] == "--check":
        for problem in found:
            print("bot_rules: %s (exports/bot.json)" % problem)
        if found:
            return 1
        print("bot_rules check: %d sections, %d skills, %d line edits, ok"
              % (len(names), len(skills), len(edits)))
        return 0
    if found:
        for problem in found:
            print("bot_rules: %s (exports/bot.json)" % problem, file=sys.stderr)
        return 1
    if argv[0] == "--print":
        sys.stdout.write(render(names, edits))
    else:
        json.dump(manifest(names, skills, edits), sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
