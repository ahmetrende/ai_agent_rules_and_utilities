"""Count Codex user terms with the shared profile code."""

import sys
import tempfile
from pathlib import Path

from common import ROOT, data_dir, json_bytes, read_json, read_text, write_file
from guidance import profile_path
from transcript import metadata, paths, user_messages


sys.path.insert(0, str(ROOT / "scripts"))
import term_profile as terms


def claude_counts(pairs, state):
    try:
        version = Path(terms.CACHE_FILE).stat().st_mtime_ns
    except FileNotFoundError:
        return None
    saved = state.get("claude")
    if not isinstance(saved, dict) or saved.get("version") != version:
        cache, problem = terms.read_cache_file()
        if problem or not cache:
            return None
        counts = cache.get("counts")
        message_count = len(cache["messages"])
        if terms.counts_problem(counts, terms.pairs_key(), len(pairs), message_count):
            return None
        saved = {"version": version, "counts": counts["pairs"], "messages": message_count}
        state["claude"] = saved
    imported, _ = terms.load_imported()
    total = terms.effective_counts(pairs, saved["counts"], imported)
    return {
        "message_count": saved["messages"] + (imported["message_count"] if imported else 0),
        "pairs": terms.counts_by_line(pairs, total),
    }


def count_sessions(home, state, pairs):
    files = state["files"]
    for session, path in paths(home):
        try:
            stat = path.stat()
            signature = [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns]
            old = files.get(session)
            if old and old["signature"] == signature:
                continue
            if not old:
                source = metadata(path).get("source")
                if isinstance(source, dict) and "subagent" in source:
                    continue
            if old and old["signature"][:2] == signature[:2] and old["offset"] <= stat.st_size:
                offset, count, own = old["offset"], old["messages"], old["counts"]
            else:
                offset, count, own = 0, 0, terms.count_texts(pairs, ())
            messages, next_offset = user_messages(path, offset)
        except OSError:    # gone, or packed and there is no zstd command
            continue
        cleaned = [text for value in messages if (text := terms.clean_text(value))]
        terms.add_counts(own, terms.count_texts(pairs, cleaned))
        files[session] = {"signature": signature, "offset": next_offset,
                          "messages": count + len(cleaned), "counts": own}
    count = 0
    total = terms.count_texts(pairs, ())
    for entry in files.values():
        count += entry["messages"]
        terms.add_counts(total, entry["counts"])
    return count, total


def update(home, personal_dir):
    base = data_dir(home)
    cache_path = base / "term-counts.json"
    old = read_json(cache_path, {})
    key = terms.pairs_key()
    state = old if old.get("key") == key else {"key": key, "files": {}}
    pairs = terms.load_pairs()
    count, total = count_sessions(home, state, pairs)
    shared = claude_counts(pairs, state)
    if not shared and count == 0:
        return read_text(personal_dir.parent / "generated/term_profile.md", read_text(profile_path(home)))
    effective = terms.effective_counts(pairs, total, shared)
    results = terms.results_from_counts(pairs, effective)
    terms.OVERRIDE_FILE = str(personal_dir / "override.md")
    base.mkdir(parents=True, mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="profile-", dir=base) as folder:
        temporary = Path(folder) / "term_profile.md"
        terms.PROFILE_FILE = str(temporary)
        terms.write_profile(results, count, terms.load_override_words(), shared["message_count"] if shared else 0)
        data = temporary.read_bytes()
    write_file(profile_path(home), data)
    write_file(cache_path, json_bytes(state))
    return data.decode()
