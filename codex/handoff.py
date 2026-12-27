"""Write and load Codex handoffs with the shared transcript renderer."""

import importlib.util
import os
import re
import tempfile
import time
from collections import deque
from pathlib import Path

from common import ROOT, data_dir, read_text, timestamp, write_file
from transcript import SESSION_ID, local_transcript, metadata, normalized, objects, records, tail


NOTE_LIMIT = 6000
HANDOFF_TEXT = re.compile(r"<codex-handoff>\s*(.+?)\s*</codex-handoff>", re.S)
SUMMARY_LIMIT = NOTE_LIMIT - 1000
CUT_MARK = "\n[... not 6000 karakter sınırı nedeniyle kesildi]"
# The same limits as the Claude Code hooks: handoff-load.sh and context-pressure.sh.
CLEAR_TTL_S = 3 * 86400     # an older note is not offered after /clear
CLEAR_NEAR_S = 600          # the session that /clear closed wrote its note just before
KEEP_S = 30 * 86400         # dumps and session state
AGENT_BEGIN = "<!-- agent-summary -->"
AGENT_END = "<!-- /agent-summary -->"
AGENT_BLOCK = re.compile(re.escape(AGENT_BEGIN) + r".*?" + re.escape(AGENT_END), re.S)


def agent_block(summary):
    """Wrap the agent summary in markers. Cut it to the limit and mark the cut."""
    summary = summary.strip()
    if len(summary) > SUMMARY_LIMIT:
        summary = summary[:SUMMARY_LIMIT - len(CUT_MARK)] + CUT_MARK
    return f"{AGENT_BEGIN}\n{summary}\n{AGENT_END}"


def directory(home, session):
    if not isinstance(session, str) or not SESSION_ID.fullmatch(session):
        return None
    return data_dir(home) / "handoffs" / session


def prompt(note):
    return (
        f"Önceki oturumun işine devam ediyorum. {note} devir notunu ve bağlı detay notunu "
        "tamamen oku. Açık görünen her işin bitmediğini git log ve dosyalarla doğrula. "
        "READ FIRST bölümünü özetle ve onayımı bekle."
    )


def last_messages(path):
    if not path:
        return []
    last = deque(maxlen=6)
    for row in objects(tail(path, 1024 * 1024)):
        item = normalized(row)
        if not item:
            continue
        texts = [part["text"] for part in item["message"]["content"] if part["type"] == "text"]
        if texts:
            title = "Kullanıcı" if item["type"] == "user" else "Agent"
            last.append((title, "\n".join(texts)[:1800]))
    return list(last)


def save(home, event, reason, summary=""):
    session = event.get("session_id")
    folder = directory(home, session)
    if folder is None:
        return None
    path = local_transcript(home, event.get("transcript_path"))
    stats = metadata(path) if path else {}
    cwd = str(event.get("cwd") or stats.get("cwd") or "")
    title = str(stats.get("thread_name") or stats.get("name") or Path(cwd).name or session)
    title = " ".join(title.splitlines())[:160]
    note = folder / "handoff.md"
    detail = folder / "handoff.detay.md"
    text = read_text(note)
    if not text and not path and not summary:
        return None
    kept = AGENT_BLOCK.search(text)
    project = f"- Proje: {cwd}\n\n" if cwd else ""
    if summary:
        body = project + agent_block(summary)
    elif text and not kept and "## Son konuşma kayıtları" not in text:
        return note
    else:
        latest = last_messages(path)
        records = "## Son konuşma kayıtları\n" + "\n\n".join(
            f"### {role}\n\n{value}" for role, value in latest[-2:])
        if kept:
            # Keep the agent summary. Refresh only the automatic records.
            body = project + kept[0] + "\n\n" + records
        else:
            prompt_text = next((value for role, value in reversed(latest) if role == "Kullanıcı"), "")
            body = (
                "## READ FIRST\n"
                f"- Devir nedeni: {reason}.\n"
                f"- Proje: {cwd}\n"
                f"- Son kullanıcı isteği: {' '.join(prompt_text.split())[:1000] or 'Transkriptte bulunamadı.'}\n"
                "- İşe devam etmeden önce güncel durumu özetle ve kullanıcı onayını bekle.\n\n"
                + records
            )
        if latest:
            detail_text = "\n\n".join(f"## {role}\n\n{value}" for role, value in latest)
            write_file(detail, (f"# {title} | detay notu\n\n{detail_text}\n").encode())
    lines = f"# {title} | devir notu\nSon güncelleme: {timestamp()}\n\n"
    links = f"\n\nDetay notu: {detail}\n"
    if path:
        links += f"Transcript: {path}\n"
    output = lines + body[:NOTE_LIMIT - len(lines) - len(links)] + links
    write_file(note, output.encode())
    if not detail.is_file():
        write_file(detail, (f"# {title} | detay notu\n\n{body}\n").encode())
    return note


def load(home, event):
    folder = directory(home, event.get("session_id"))
    if not folder:
        return None
    note = folder / "handoff.md"
    if note.is_file():
        return note
    source = event.get("source")
    path = local_transcript(home, event.get("transcript_path"))
    if source == "fork" and path:
        parent = directory(home, metadata(path).get("parent_thread_id"))
        if parent and (parent / "handoff.md").is_file():
            return parent / "handoff.md"
    if source == "clear":
        found = clear_candidates(home, event)
        if len(found) == 1:
            return found[0]
    return None


def clear_candidates(home, event):
    """Return the recent notes of the same project folder. /clear loads a note only if there is one.

    When exactly one of them was written in the last minutes, it is the only candidate.
    """
    cwd = str(event.get("cwd") or "")
    if not cwd:
        return []
    now, found = time.time(), {}
    for candidate in (data_dir(home) / "handoffs").glob("*/handoff.md"):
        age = now - candidate.stat().st_mtime
        if age <= CLEAR_TTL_S and f"- Proje: {cwd}\n" in read_text(candidate):
            found[candidate] = age
    near = [candidate for candidate, age in found.items() if age <= CLEAR_NEAR_S]
    return near if len(near) == 1 else sorted(found)


def prune(home):
    """Delete transcript dumps and session state that are older than KEEP_S. The notes stay.

    A dump is an unmasked copy of a transcript. `oturum.py devir --dokum` writes it again.
    """
    base, floor = data_dir(home), time.time() - KEEP_S
    for pattern in ("handoffs/*/handoff.transcript.md", "sessions/*.json"):
        for path in base.glob(pattern):
            try:
                if path.stat().st_mtime < floor:
                    path.unlink()
                    if path.suffix == ".json":
                        path.with_suffix(".lock").unlink()
            except OSError:
                continue


def dump(path, folder, title, session, project):
    """Render a full local transcript with the shared writer."""
    spec = importlib.util.spec_from_file_location("shared_handoff", ROOT / "hooks/handoff-dump.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    target = folder / "handoff.transcript.md"
    fd, temporary = tempfile.mkstemp(prefix=".transcript-", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            writer = module.Writer(stream, 1600)
            writer.line(f"# {title} | tam transcript dökümü")
            writer.line()
            writer.line(f"- Üretim zamanı: {timestamp()}")
            writer.line(f"- Oturum: {session}")
            writer.line(f"- Proje: {project}")
            writer.line(f"- Transcript: {path}")
            writer.line()
            for row in records(path):
                entry = normalized(row)
                if entry:
                    module.write_record(entry, writer)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return target


def checkpoint(home, event, reason):
    """Save a short note and queue a local transcript dump."""
    import subprocess
    import sys

    note = save(home, event, reason)
    path = local_transcript(home, event.get("transcript_path"))
    if note and path:
        target = note.with_name("handoff.transcript.md")
        if not target.is_file() or target.stat().st_mtime_ns < path.stat().st_mtime_ns:
            subprocess.Popen(
                [sys.executable, "-EsB", str(Path(__file__)), "--codex-home", str(home),
                 "--session", event["session_id"], "--transcript", str(path),
                 "--project", str(event.get("cwd") or "")],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
    return note


if __name__ == "__main__":
    import argparse
    from common import lock

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex-home", required=True, type=Path)
    parser.add_argument("--session", required=True)
    parser.add_argument("--transcript", required=True)
    parser.add_argument("--project", default="")
    args = parser.parse_args()
    folder = directory(args.codex_home, args.session)
    transcript = local_transcript(args.codex_home, args.transcript)
    if folder and transcript:
        with lock(folder / "dump.lock"):
            target = folder / "handoff.transcript.md"
            if not target.is_file() or target.stat().st_mtime_ns < transcript.stat().st_mtime_ns:
                dump(transcript, folder, Path(args.project).name or args.session, args.session, args.project)
