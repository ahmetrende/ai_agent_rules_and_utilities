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

The rules text includes the local/ files of the machine that runs the script,
for example local/override.md.

Usage:
  bot_rules.py --print      Print the rules text.
  bot_rules.py --manifest   Print a JSON manifest: the source commit, the sha256
                            of the rules text and the sha256 of each skill file.
  bot_rules.py --check      Check that each section and skill in exports/bot.json
                            exists once. Exit 1 when one does not.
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
SKIP_PARTS = ("__pycache__",)


def load_config():
    with open(CONFIG_FILE, encoding="utf-8") as handle:
        data = json.load(handle)
    return list(data.get("sections", [])), list(data.get("skills", []))


def split_sections(text):
    """Return (sections, counts). sections maps a "## " heading to its lines.

    Headings inside code blocks do not start a section. A "# " heading ends one.
    """
    sections, counts, current, in_fence = {}, {}, None, False
    for line in text.split("\n"):
        if codex_rules.FENCE.match(line):
            in_fence = not in_fence
        elif not in_fence:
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


def expand_lines(lines, base_dir):
    out, in_fence = [], False
    for line in lines:
        if codex_rules.FENCE.match(line):
            in_fence = not in_fence
            out.append(line)
            continue
        match = None if in_fence else codex_rules.IMPORT_LINE.match(line)
        if not match:
            out.append(line)
            continue
        target = codex_rules.resolve(match.group(1), base_dir)
        if os.path.isfile(target):
            out.append(codex_rules.expand(target, 1).rstrip("\n"))
        else:
            out.append("<!-- %s: not found on this machine -->" % match.group(1))
    return out


def render(names):
    sections, _ = split_sections(codex_rules.read_text(AGENTS_FILE))
    parts = [HEADER]
    for name in names:
        lines = expand_lines(sections[name], os.path.dirname(AGENTS_FILE))
        parts.append("\n".join(lines).strip("\n"))
    return "\n\n".join(parts) + "\n"


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def skill_files(skill):
    base = os.path.join(REPO_DIR, "skills", skill)
    found = []
    for root, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_PARTS)
        for name in sorted(files):
            if name.endswith(".pyc"):
                continue
            path = os.path.join(root, name)
            found.append({"path": os.path.relpath(path, REPO_DIR), "sha256": sha256_file(path)})
    return found


def git_state():
    """Return (commit, dirty) of the repo, or (None, None) without git."""
    try:
        commit = subprocess.run(["git", "-C", REPO_DIR, "rev-parse", "HEAD"], capture_output=True,
                                text=True, check=True).stdout.strip()
        status = subprocess.run(["git", "-C", REPO_DIR, "status", "--porcelain", "--", "AGENTS.md",
                                 "generated", "skills", "exports"], capture_output=True, text=True,
                                check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None, None
    return commit, bool(status)


def manifest(names, skills):
    commit, dirty = git_state()
    return {
        "source": "ai_agent_rules",
        "commit": commit,
        "dirty": dirty,
        "sections": names,
        "rules_sha256": sha256_text(render(names)),
        "skills": [{"name": skill, "files": skill_files(skill)} for skill in skills],
    }


def problems(names, skills):
    _, counts = split_sections(codex_rules.read_text(AGENTS_FILE))
    found = []
    for name in names:
        if counts.get(name, 0) == 0:
            found.append("no \"## %s\" section in AGENTS.md" % name)
        elif counts[name] > 1:
            found.append("%d \"## %s\" sections in AGENTS.md" % (counts[name], name))
    for skill in skills:
        if not codex_rules.SKILL_NAME.match(skill) or \
                not os.path.isfile(os.path.join(REPO_DIR, "skills", skill, "SKILL.md")):
            found.append("no skill %r in skills/" % skill)
    return found


def main(argv):
    if len(argv) != 1 or argv[0] not in ("--print", "--manifest", "--check"):
        print("usage: bot_rules.py --print|--manifest|--check", file=sys.stderr)
        return 2
    names, skills = load_config()
    found = problems(names, skills)
    if argv[0] == "--check":
        for problem in found:
            print("bot_rules: %s (exports/bot.json)" % problem)
        if found:
            return 1
        print("bot_rules check: %d sections, %d skills, ok" % (len(names), len(skills)))
        return 0
    if found:
        for problem in found:
            print("bot_rules: %s (exports/bot.json)" % problem, file=sys.stderr)
        return 1
    if argv[0] == "--print":
        sys.stdout.write(render(names))
    else:
        json.dump(manifest(names, skills), sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
