#!/usr/bin/env python3
"""Install the Codex adapter for the shared rules."""

import argparse
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from common import ROOT, codex_home, data_dir, json_bytes, lock, read_json, read_text, write_file
from guidance import START, existing_profile, render, target


CONFIG_EVENT = {
    "PreToolUse": ("", "Araç çağrısı denetleniyor"),
    "PostToolUse": ("", "Bağlam ve kullanım limiti kontrol ediliyor"),
    "UserPromptSubmit": ("", "Oturum kuralları kontrol ediliyor"),
    "SessionStart": ("startup|resume|clear|compact|fork", "Oturum bilgisi yükleniyor"),
    "PreCompact": ("", "Sıkıştırma öncesi devir kaydediliyor"),
    "Stop": ("", "Devir durumu kontrol ediliyor"),
    "Interrupt": ("", "Oturum durumu kaydediliyor"),
    "SessionEnd": ("", "Oturum sonu kaydediliyor"),
}

SHARED_ASSETS = (
    "AGENTS.md", "LICENSE", "scripts/codex_rules.py", "scripts/term_profile.py",
    "terms/pairs.tsv", "terms/override.md", "skills/adhd-tr/SKILL.md",
    "hooks/secret-guard.py", "hooks/secret-guard-codex.py", "hooks/usage-limit.conf",
    "hooks/handoff-dump.py", "local-mods/oturum/bin/content_search.py",
    "local-mods/oturum/bin/sessions.py",
)
SHARED_SKILLS = ("humanizer-tr", "sade-teknik-turkce", "humanizer", "ai-writing-signs", "i-have-adhd", "asd-ste100")
OWNER = "<!-- Managed by ai-agent-rules for Codex. -->"
AGENT_OWNER = "# Managed by ai-agent-rules for Codex."
KEEP_BACKUPS = 10
SIZE_LIMIT = 32 * 1024    # Codex project_doc_max_bytes default: the rest is not read
SYSTEM_PYTHON = "/usr/bin/python3"


@dataclass(frozen=True)
class File:
    data: bytes
    mode: int = 0o600

    def digest(self):
        return hashlib.sha256(self.data).hexdigest()


def snapshot(path):
    if path.is_symlink():
        raise ValueError(f"Sembolik bağlantının hedefi değiştirilemez: {path}")
    if not path.exists():
        return None
    if not path.is_file():
        raise ValueError(f"Dosya bekleniyordu: {path}")
    return File(path.read_bytes(), path.stat().st_mode & 0o777)


def apply(path, record):
    if record is None:
        path.unlink(missing_ok=True)
    else:
        write_file(path, record.data, record.mode)


def runtime(home):
    return data_dir(home) / "app"


def registered_python(home):
    """The interpreter of our hook in hooks.json, when that file still runs."""
    settings = read_json(home / "hooks.json", {})
    groups = settings.get("hooks", {}).get("PreToolUse", []) if isinstance(settings.get("hooks", {}), dict) else []
    for group in groups:
        for entry in group.get("hooks", []):
            if known_hook(entry, runtime(home) / "codex/hooks.py"):
                binary = shlex.split(entry["command"])[0]
                if "secret-guard-codex.py" not in entry["command"] and os.access(binary, os.X_OK):
                    return binary
    return None


def system_python():
    """/usr/bin/python3 when it is Python 3.9 or later. A Python upgrade does not remove that path."""
    try:
        code = "import sys; sys.exit(sys.version_info < (3, 9))"
        done = subprocess.run([SYSTEM_PYTHON, "-c", code], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return SYSTEM_PYTHON if done.returncode == 0 else None


def interpreter(home):
    """Codex trusts the exact hook command: a new path needs a new approval, so a path that runs stays."""
    return registered_python(home) or system_python() or sys.executable


def command(python, script, *args):
    return shlex.join((python, "-EsB", str(script), *(str(arg) for arg in args)))


def known_hook(handler, hook):
    if not isinstance(handler, dict) or handler.get("type") != "command":
        return False
    try:
        words = shlex.split(handler.get("command", ""))
    except (TypeError, ValueError):
        return False
    for word in words[1:]:
        path = Path(word).expanduser()
        if path == hook:
            return True
        if path.name == "secret-guard-codex.py" and path.parent == Path.home() / ".claude/hooks":
            return True
    return False


def hook_settings(home, python):
    path = home / "hooks.json"
    existing = read_json(path, {})
    if not isinstance(existing, dict) or not isinstance(existing.get("hooks", {}), dict):
        raise ValueError(f"Hook ayarı geçerli bir JSON object olmalı: {path}")
    events = existing.setdefault("hooks", {})
    script = runtime(home) / "codex/hooks.py"
    for event, (matcher, label) in CONFIG_EVENT.items():
        new = []
        handler = {"type": "command", "command": command(python, script, "--codex-home", home),
                   "timeout": 3 if event in ("Interrupt", "SessionEnd") else 8, "statusMessage": label}
        ours = {"hooks": [handler]}
        if matcher:
            ours["matcher"] = matcher
        inserted = False
        for group in events.get(event, []):
            handlers = group.get("hooks", [])
            remaining = [entry for entry in handlers if not known_hook(entry, script)]
            if len(remaining) != len(handlers) and not inserted:
                new.append(ours)
                inserted = True
            if remaining or not handlers:
                new.append({**group, "hooks": remaining})
        if not inserted:
            new.append(ours)
        events[event] = new
    return json_bytes(existing)


def skill_files(root, name, skills_dir, home, python):
    destination = skills_dir / name
    main = destination / "SKILL.md"
    if destination.is_symlink() or (destination.exists() and OWNER not in read_text(main)):
        if not main.is_file():
            raise ValueError(f"Skill klasörü başka bir kaynağa ait: {destination}")
        print(f"  mevcut     {name}")
        return
    for source in sorted(root.rglob("*")):
        if not source.is_file() or "__pycache__" in source.parts:
            continue
        data = source.read_bytes()
        if source.name == "SKILL.md":
            text = data.decode()
            text = text.replace("__SESSION_COMMAND__", command(python, runtime(home) / "codex/oturum.py", "--codex-home", home))
            if text.startswith("---\n"):
                front, separator, body = text[4:].partition("\n---\n")
                if separator:
                    text = f"---\n{front}\n---\n\n{OWNER}\n{body}"
            data = text.encode()
        yield destination / source.relative_to(root), File(data)
    for path in destination.rglob("*"):    # a file that left the repo leaves this copy too
        if path.is_file() and "__pycache__" not in path.parts and not (root / path.relative_to(destination)).is_file():
            yield path, None


def stale_files(home, desired):
    """The files of an earlier install that the repo does not have now."""
    app = runtime(home)
    for folder in ("codex", "hooks", "local-mods", "scripts", "skills", "terms"):
        for path in (app / folder).rglob("*"):
            parts = path.relative_to(app).parts
            if path.is_file() and path not in desired and "__pycache__" not in parts and parts[:2] != ("hooks", "state"):
                yield path
    for path in (home / "agents").glob("*.toml"):
        if path not in desired and not path.is_symlink() and read_text(path).startswith(AGENT_OWNER):
            yield path


def foreign_skill_differences(skills_dir, names=SHARED_SKILLS):
    """Return skills installed by someone else whose files differ from the repo copy.

    Such copies are never overwritten. A copy marked with OWNER is ours and is
    handled by the normal plan.
    """
    different = []
    for name in names:
        root = ROOT / "skills" / name
        destination = skills_dir / name
        if not root.is_dir() or not (destination.exists() or destination.is_symlink()):
            continue
        if OWNER in read_text(destination / "SKILL.md"):
            continue
        for source in sorted(root.rglob("*")):
            if not source.is_file() or "__pycache__" in source.parts:
                continue
            target = destination / source.relative_to(root)
            try:
                same = target.is_file() and target.read_bytes() == source.read_bytes()
            except OSError:
                same = False
            if not same:
                different.append(name)
                break
    return different


def plan(home, skills_dir, personal_dir):
    installed = runtime(home)
    python = interpreter(home)
    desired = {}
    for entry in SHARED_ASSETS:
        desired[installed / entry] = File((ROOT / entry).read_bytes())
    for source in sorted((ROOT / "codex").iterdir()):
        if source.suffix == ".py" or source.name == "rules.md":
            desired[installed / "codex" / source.name] = File(source.read_bytes())
    meta = {"personal_dir": str(personal_dir), "skills_dir": str(skills_dir)}
    desired[data_dir(home) / "settings.json"] = File(json_bytes(meta))

    local_guard = personal_dir / "secret-guard.local.json"
    if not local_guard.is_file():
        legacy_guard = Path.home() / ".claude/hooks/secret-guard.local.json"
        if legacy_guard.is_file():
            local_guard = legacy_guard
    guard_target = installed / "hooks/secret-guard.local.json"
    desired[guard_target] = File(local_guard.read_bytes()) if local_guard.is_file() else None
    for source in sorted((ROOT / "codex/agents").glob("*.toml")):
        destination = home / "agents" / source.name
        current = read_text(destination)
        if current and not current.startswith(AGENT_OWNER):
            raise ValueError(f"Agent dosyası başka bir kaynağa ait: {destination}")
        desired[destination] = File(source.read_bytes())
    for name in SHARED_SKILLS:
        desired.update(skill_files(ROOT / "skills" / name, name, skills_dir, home, python))
    for root in sorted((ROOT / "codex/skills").iterdir()):
        desired.update(skill_files(root, root.name, skills_dir, home, python))
    desired.update((path, None) for path in list(stale_files(home, desired)))

    guidance = target(home)
    previous = read_text(guidance)
    updated = render(previous, personal_dir, existing_profile(home, personal_dir))
    desired[guidance] = File(updated.encode())
    desired[home / "hooks.json"] = File(hook_settings(home, python))
    return desired


def warn_size(home, desired):
    size = len(desired[target(home)].data)
    if size > SIZE_LIMIT:
        print(f"  uyarı: Codex kural dosyası {size} bayt. Codex varsayılan olarak ilk {SIZE_LIMIT} baytı okur "
              "(project_doc_max_bytes).")


def prune_backups(base):
    """Keep the newest KEEP_BACKUPS backups, and the first one: it holds the files from before the install."""
    found = sorted((path for path in base.glob("install-*") if path.is_dir() and not path.is_symlink()),
                   key=lambda path: path.stat().st_mtime)
    for path in found[1:-KEEP_BACKUPS]:
        shutil.rmtree(path, ignore_errors=True)


def update(home, desired):
    changes = []
    for path, want in desired.items():
        old = snapshot(path)
        if old != want:
            changes.append((path, old, want))
    if not changes:
        print("Codex kurulumu güncel.")
        return
    base = data_dir(home) / "backups"
    base.mkdir(parents=True, mode=0o700, exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix="install-", dir=base))
    journal = []
    for index, (path, old, want) in enumerate(changes):
        if old:
            write_file(backup / str(index), old.data, old.mode)
        journal.append({"path": str(path), "oldMode": old.mode if old else None,
                        "newMode": want.mode if want else None,
                        "newDigest": want.digest() if want else None})
    write_file(backup / "files.json", json_bytes(journal))
    applied = []
    try:
        for path, old, want in changes:
            if snapshot(path) != old:
                raise RuntimeError(f"Kurulum sırasında dosya değişti: {path}")
            apply(path, want)
            applied.append((path, old, want))
    except BaseException:
        for path, old, want in reversed(applied):
            if snapshot(path) == want:
                apply(path, old)
        raise
    write_file(data_dir(home) / "latest-backup", (backup.name + "\n").encode())
    print(f"Codex kurulumu tamamlandı. Değişen dosya: {len(changes)}.")
    print(f"Yedek: {backup}")
    prune_backups(base)


def rollback(home, backup_name):
    if Path(backup_name).name != backup_name or not backup_name.startswith("install-"):
        raise ValueError("Geçerli bir kurulum yedeği adı gir.")
    backup = data_dir(home) / "backups" / backup_name
    entries = read_json(backup / "files.json")
    if not isinstance(entries, list):
        raise ValueError(f"Kurulum yedeği bulunamadı: {backup}")
    changes = []
    for index, entry in enumerate(entries):
        path = Path(entry["path"])
        actual = snapshot(path)
        archived = File((backup / str(index)).read_bytes(), entry["oldMode"]) if entry["oldMode"] else None
        if actual == archived:
            continue
        if actual is None:
            matches = entry["newDigest"] is None
        else:
            matches = actual.digest() == entry["newDigest"] and actual.mode == entry["newMode"]
        if not matches:
            raise RuntimeError(f"Kurulumdan sonra değişen dosya bulundu: {path}")
        changes.append((path, archived))
    for path, archived in reversed(changes):
        apply(path, archived)
    print(f"Geri alınan dosya: {len(changes)}.")


def refresh(home, personal_dir):
    import handoff
    import term_sync

    with lock(data_dir(home) / "install.lock"):
        guidance = target(home)
        current = read_text(guidance)
        if START not in current or guidance.is_symlink():
            return
        handoff.prune(home)
        text = term_sync.update(home, personal_dir)
        previous = snapshot(guidance)
        refreshed = File(render(current, personal_dir, text).encode())
        if previous == refreshed:
            return
        apply(guidance, refreshed)
        update_refresh_digest(home, guidance, previous, refreshed)


def update_refresh_digest(home, guidance, old, new):
    # A profile refresh is an upgrade to the managed block in the same install.
    base = data_dir(home)
    backup = read_text(base / "latest-backup").strip()
    if not backup:
        return
    path = base / "backups" / backup / "files.json"
    entries = read_json(path, [])
    for entry in entries:
        if entry["path"] == str(guidance) and entry["newDigest"] == old.digest():
            entry["newDigest"] = new.digest()
            write_file(path, json_bytes(entries))
            break


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--rollback", metavar="YEDEK")
    mode.add_argument("--refresh", action="store_true")
    parser.add_argument("--codex-home", type=Path, default=codex_home())
    parser.add_argument("--skills-dir", type=Path, default=Path.home() / ".agents/skills")
    parser.add_argument("--personal-dir", type=Path, default=ROOT / "local")
    args = parser.parse_args()
    home, skills_dir, personal = (
        arg.expanduser().resolve() for arg in (args.codex_home, args.skills_dir, args.personal_dir)
    )
    if args.refresh:
        refresh(home, personal)
        return 0
    if args.check:
        desired = plan(home, skills_dir, personal)
        differences = [str(path) for path, want in desired.items() if snapshot(path) != want]
        for path in differences:
            print(f"  güncellenecek {path}")
        for name in foreign_skill_differences(skills_dir):
            print(f"  uyarı: {name} skill'inin kurulu kopyası repo kopyasından farklı. Üzerine yazılmaz.")
        warn_size(home, desired)
        if not differences:
            print("Codex kurulumu güncel.")
        return int(bool(differences))
    with lock(data_dir(home) / "install.lock"):
        if args.rollback:
            rollback(home, args.rollback)
        else:
            desired = plan(home, skills_dir, personal)
            update(home, desired)
            warn_size(home, desired)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
