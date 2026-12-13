"""Generate Codex guidance from the shared rules and personal settings."""

import re
import sys
from pathlib import Path

from common import ROOT, data_dir, read_text


sys.path.insert(0, str(ROOT / "scripts"))
import codex_rules as shared


START = "<!-- ai-agent-rules:codex -->"
END = "<!-- /ai-agent-rules:codex -->"
IMPORTS = {
    "@local/ben.md": "personal",
    "@local/override.md": "override",
    "@generated/term_profile.md": "profile",
}
DESKTOP_SECTIONS = (
    "### Soru kartı", "### Sonraki adım kutusu", "## Desktop'a ulaşılamayınca",
)


def render(current, personal_dir, profile):
    contents = {
        "personal": read_text(personal_dir / "ben.md"),
        "override": read_text(personal_dir / "override.md", read_text(ROOT / "terms/override.md")),
        "profile": profile,
    }
    parts = []
    skipping = None
    fenced = False
    for line in read_text(ROOT / "AGENTS.md").splitlines():
        if shared.FENCE.match(line):
            fenced = not fenced
        heading = re.match(r"^(#{1,6}) ", line) if not fenced else None
        if heading:
            if skipping is not None and len(heading[1]) <= skipping:
                skipping = None
            if line in DESKTOP_SECTIONS:
                skipping = len(heading[1])
        if skipping is None:
            parts.append(contents.get(IMPORTS.get(line), line).rstrip())
    rules = "\n".join(parts).strip()
    rules = rules.replace(
        'Claude\'a sohbette "bundan sonra X yaz" dersen Claude bu dosyayı günceller.',
        'Sohbette "bundan sonra X yaz" dersen agent terimi bu dosyaya ekler.',
    )
    skill = shared.FRONTMATTER.sub("", read_text(ROOT / "skills/adhd-tr/SKILL.md"), count=1)
    codex = read_text(ROOT / "codex/rules.md").strip()
    personal = f"Bu kurulumun kişisel klasörü {personal_dir}."
    block = "\n\n".join((START, rules, skill.strip(), codex, personal, END)) + "\n"

    if current.count(START) or current.count(END):
        if current.count(START) != 1 or current.count(END) != 1 or current.index(START) >= current.index(END):
            raise ValueError("The Codex guidance markers do not form one block.")
        before, _, rest = current.partition(START)
        _, _, after = rest.partition(END)
        return before + block.rstrip("\n") + after
    legacy = shared.MARKER.match(current)
    if legacy:
        if Path(legacy[1]).resolve() == personal_dir.parent.resolve():
            return block
        raise ValueError(
            "AGENTS.md başka bir repo klasörü tarafından yazılmış. Dosyayı taşı ve kurulumu yeniden çalıştır."
        )
    return (current.rstrip() + "\n\n" if current.strip() else "") + block


def target(home):
    override = home / "AGENTS.override.md"
    if read_text(override).strip():
        return override
    return home / "AGENTS.md"


def profile_path(home):
    return data_dir(home) / "term_profile.md"


def existing_profile(home, personal_dir):
    return read_text(profile_path(home), read_text(personal_dir.parent / "generated/term_profile.md"))
