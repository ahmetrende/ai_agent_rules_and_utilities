#!/usr/bin/env python3
"""List, search, and transfer Codex sessions."""

import argparse
import json
import shlex
import socket
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path

import handoff
from app_server import AppServer, codex_binary, list_threads, start_daemon
from common import ROOT, codex_home, data_dir, json_bytes, lock, read_json, read_text, timestamp, write_file
from transcript import SESSION_ID, local_transcript, metadata, normalized, paths, records


sys.path.insert(0, str(ROOT / "local-mods/oturum/bin"))
from content_search import excerpt, fold, parse_query, record_texts, scan_text_file
from sessions import parse_machines, remote_cd_path


MARKER = "[oturum:tasima v1]"
ERRORS = (OSError, ValueError, RuntimeError, subprocess.SubprocessError)


def personal_dir(home):
    settings = read_json(data_dir(home) / "settings.json", {})
    return Path(settings.get("personal_dir") or ROOT / "local")


def machine_name():
    return socket.gethostname().split(".", 1)[0]


def names(home):
    result = {}
    for line in read_text(personal_dir(home) / "accounts.md").splitlines():
        ident, separator, label = line.removeprefix("- ").partition(":")
        if separator and ident.strip():
            result[ident.strip()] = label.strip()
    return result


def report_unreadable(count):
    if count:
        print(f"{count} transcript okunamadı. Sıkıştırılmış dosyalar (.zst) için zstd komutu gerekir.", file=sys.stderr)


def entries(home, archived=False, native=True):
    ids, by_id = names(home), {}
    parent_map = read_json(data_dir(home) / "transfer-parents.json", {})
    unreadable = 0
    for key, path in paths(home):
        is_archived = path.parent.name == "archived_sessions"
        if is_archived and not archived:
            continue
        try:
            meta = metadata(path)
            latest = int(path.stat().st_mtime)
        except OSError:
            unreadable += 1
            continue
        session = meta.get("id") or key
        cwd = meta.get("cwd") or ""
        account = meta.get("creator_account_id")
        folder = handoff.directory(home, session)
        note = folder / "handoff.md" if folder else None
        by_id[session] = {
            "id": session, "cwd": cwd, "path": str(path),
            "name": meta.get("thread_name") or meta.get("name") or Path(cwd).name or session,
            "updatedAt": latest, "machine": machine_name(),
            "account": ids.get(account, account or "hesap bilinmiyor"),
            "parent": meta.get("parent_thread_id") or parent_map.get(session),
            "archived": is_archived, "status": "bilinmiyor",
            "handoff": str(note) if note and note.is_file() else None,
        }
    report_unreadable(unreadable)
    if native and home == codex_home():
        try:
            with AppServer() as server:
                for thread in list_threads(server, archived):
                    session = thread["id"]
                    old = by_id.get(session, {})
                    cwd = thread.get("cwd") or old.get("cwd", "")
                    transcript = local_transcript(home, thread.get("path"))
                    folder = handoff.directory(home, session)
                    note = folder / "handoff.md" if folder else None
                    by_id[session] = {
                        **old, "id": session, "cwd": cwd,
                        "name": thread.get("name") or old.get("name") or thread.get("preview") or Path(cwd).name or session,
                        "path": str(transcript) if transcript else old.get("path"),
                        "updatedAt": thread.get("updatedAt") or old.get("updatedAt", 0),
                        "machine": machine_name(),
                        "account": old.get("account", "hesap bilinmiyor"),
                        "parent": thread.get("parentThreadId") or old.get("parent") or parent_map.get(session),
                        "archived": thread["archived"],
                        "status": (thread.get("status") or {}).get("type", "bilinmiyor"),
                        "handoff": str(note) if note and note.is_file() else old.get("handoff"),
                    }
        except ERRORS as error:
            print(f"App Server okunamadı. Yerel kayıtlar kullanılıyor ({type(error).__name__}).", file=sys.stderr)
    return list(by_id.values())


def catalog(rows, days, match, account, machine, sort):
    floor = time.time() - days * 86400
    result = [
        row for row in rows
        if row.get("updatedAt", 0) >= floor
        and (not match or fold(match) in fold(row["name"] + " " + row["cwd"]))
        and (not account or fold(account) in fold(row["account"]))
        and (not machine or fold(machine) in fold(row["machine"]))
    ]
    if sort == "ad":
        return sorted(result, key=lambda row: fold(row["name"]))
    return sorted(result, key=lambda row: row["updatedAt"], reverse=sort == "yeni")


def search(home, rows, query, maximum):
    words = parse_query(query)
    result, unreadable = [], 0
    memory = home / "memories"
    for row in rows:
        number, sample = 0, ""
        path = local_transcript(home, row.get("path"))
        if path:
            try:
                for record in records(path):
                    message = normalized(record)
                    for text in record_texts(message):
                        lower = fold(text)
                        if all(word in lower for word in words):
                            number += 1
                            sample = sample or excerpt(text, words[0])
            except OSError:
                unreadable += 1
        hints = []
        if row.get("handoff"):
            note = Path(row["handoff"])
            hints = [note, note.with_name("handoff.detay.md")]
        if not path and row.get("handoff"):
            hints.append(Path(row["handoff"]).with_name("handoff.transcript.md"))
        for candidate in hints:
            found = scan_text_file(candidate, words)
            if found and found.get("matches"):
                number += found["matches"]
                sample = sample or found["excerpt"]
        if number:
            result.append({**row, "matches": number, "excerpt": sample})
    report_unreadable(unreadable)
    for path in memory.glob("*.md"):
        found = scan_text_file(path, words)
        if found and found.get("matches"):
            result.append({"id": str(path), "name": path.name, "cwd": str(path.parent),
                           "account": "memory", "updatedAt": found["lastMatch"],
                           "machine": machine_name(), "status": "memory", **found})
    return sorted(result, key=lambda row: row["updatedAt"], reverse=True)[:maximum]


def machines(home):
    entries, _ = parse_machines(read_text(personal_dir(home) / "machines.md"))
    return entries


def remote_call(machine, args, payload=None):
    _, ssh_args, path = machine
    # --json goes right after the subcommand, before any "--" that ends the options.
    command = [*args[:1], "--json", *args[1:]]
    remote = f"cd {remote_cd_path(path)} && exec python3 -EsB codex/oturum.py {shlex.join(command)}"
    argv = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", *shlex.split(ssh_args), remote]
    reply = subprocess.run(
        argv, input=payload, stdin=subprocess.DEVNULL if payload is None else None,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False, timeout=30, text=True,
    )
    if not reply.stdout.strip():
        raise RuntimeError(f"Uzak Codex oturum aracı sonuç vermedi ({reply.returncode}).")
    rows = json.loads(reply.stdout)
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("Uzak Codex oturum aracı geçersiz sonuç verdi.")
    return rows


def remote_data(home, args):
    result = []
    for machine in machines(home):
        name = machine[0]
        try:
            result.extend({**row, "machine": name} for row in remote_call(machine, args))
        except ERRORS as error:
            print(f"{name}: oturum listesi okunamadı ({type(error).__name__}).", file=sys.stderr)
    return result


def print_rows(rows, as_json):
    if as_json:
        print(json.dumps(rows, ensure_ascii=False))
        return
    if not rows:
        print("Eşleşen oturum yok.")
    for row in rows:
        print(f"{row['id']}  {row['name']}")
        print(f"  {row['machine']} · {row['account']} · {timestamp(row['updatedAt'])} · {row['status']}")
        print(f"  {row['cwd']}")
        if row.get("handoff"):
            print(f"  {row['handoff']}")
        if row.get("excerpt"):
            print(f"  {row['matches']} eşleşme · {row['excerpt']}")


def find_rows(rows, ids):
    indexed = {row["id"]: row for row in rows}
    return [indexed[ident] for ident in ids if ident in indexed]


def queue(session, message):
    return subprocess.run(
        [codex_binary(), "queue", "--thread", session, "--message", message, "--resume"],
        timeout=30, check=False,
    ).returncode == 0


def write_handoffs(home, rows, request, full_dump):
    for row in rows:
        if request:
            sent = queue(row["id"], "[oturum:toplu-devir] Bu oturum için güncel READ FIRST devir notu yaz.")
            print(f"{row['name']}: " + ("devir isteği sıraya alındı" if sent else "devir isteği gönderilemedi"))
            continue
        path = local_transcript(home, row.get("path"))
        event = {"session_id": row["id"], "cwd": row["cwd"], "transcript_path": str(path) if path else None}
        note = handoff.save(home, event, "elle istenen devir")
        if note:
            print(handoff.prompt(note))
            if full_dump and path:
                print(handoff.dump(path, note.parent, row["name"], row["id"], row["cwd"]))
        else:
            print(f"{row['name']}: transcript bulunamadı.")


def transfer_text(rows, selected, portable=False):
    chosen = set(selected)
    children = {}
    for row in rows:
        if row.get("parent"):
            children.setdefault(row["parent"], []).append(row)
    lines = [MARKER, ""]
    seen = set()

    def add(row, level):
        if row["id"] in seen or level > 3 or row["archived"]:
            return
        seen.add(row["id"])
        prefix = " " * (2 * level)
        if row.get("handoff"):
            note = Path(row["handoff"])
            instructions = handoff.prompt(note)
            if portable and row["machine"] == machine_name():
                body = read_text(note)
                if body:
                    instructions = "READ FIRST devir metnini özetle. Onay gelene kadar bekle. " + body
        else:
            instructions = f"devir notu yok. Transcript: {row.get('path') or 'bilinmiyor'}"
        for label, value in (("Oturum ismi", row["name"]), ("Makine", row["machine"]),
                             ("Klasör", row["cwd"]), ("Prompt", instructions)):
            lines.append(f"{prefix}{label}: {' '.join(value.splitlines())}")
        nested = children.get(row["id"], [])
        if nested and level < 3:
            lines.append(f"{prefix}Alt oturumlar:")
            for child in nested:
                add(child, level + 1)

    for row in rows:
        if row["id"] in chosen and row.get("parent") not in chosen:
            add(row, 0)
    return "\n".join(lines)


def parse_transfer(text):
    lines = text.splitlines()
    if not lines or not lines[0].startswith(MARKER):
        raise ValueError("Bu metin oturum-tasi biçiminde değil.")
    result, current = [], None
    depth_parents = {}
    for line in lines[1:]:
        stripped = line.lstrip(" ")
        spaces = len(line) - len(stripped)
        label, separator, value = stripped.partition(":")
        if not separator:
            continue
        if label == "Oturum ismi":
            if spaces % 2:
                raise ValueError("Alt oturum girintisi çift sayıda boşluk olmalı.")
            level = spaces // 2
            current = {"name": value.strip(), "parent": depth_parents.get(level - 1)}
            depth_parents[level] = len(result)
            for index in list(depth_parents):
                if index > level:
                    del depth_parents[index]
            result.append(current)
        elif current is not None and label in ("Makine", "Klasör", "Prompt"):
            current[label] = value.strip()
    return result


def target_machine(name, available):
    key = fold(name)
    if key in ("", "localhost", fold(machine_name())):
        return None
    exact = [machine for machine in available if fold(machine[0]) == key]
    matches = exact or [machine for machine in available if key in fold(machine[0]).split("/")]
    if len(matches) != 1:
        raise ValueError("Makine için tek bir SSH bağlantısı doğrulanamadı.")
    return matches[0]


def local_transfer(server, threads, block):
    """Open a session for the block and return its row.

    An open session with the same name and folder is archived after that, like /clear: the moved
    note must not run on top of its old context. thread/unarchive brings it back.
    """
    title, folder = block["name"], block["Klasör"]
    if not Path(folder).is_absolute() or not Path(folder).is_dir():
        raise ValueError("Klasör bu makinede bulunamadı.")
    choices = [thread for thread in threads if thread.get("cwd") == folder and thread.get("name") == title]
    if len(choices) > 1:
        raise ValueError("Bu login'de aynı adlı birden çok oturum bulundu.")
    if choices and (choices[0].get("status") or {}).get("type") == "active":
        raise ValueError("Aynı adlı oturum şu anda çalışıyor. Bitince yeniden dene.")
    text = ("Önce devir notunu salt okunur incele ve READ FIRST bölümünü özetle. "
            "İşe başlamadan önce onay bekle.\n\n" + block["Prompt"])
    thread = server.call("thread/start", {"cwd": folder, "approvalPolicy": "on-request"})["thread"]
    session = thread["id"]
    server.call("thread/name/set", {"threadId": session, "name": title})
    server.call("turn/start", {"threadId": session, "input": [{"type": "text", "text": text}]})
    row = {"name": title, "session": session}
    for old in choices:
        try:
            server.call("thread/archive", {"threadId": old["id"]})
            row["archived"] = old["id"]
            threads.remove(old)
        except ERRORS as error:
            row["warning"] = f"Eski oturum arşivlenemedi ({old['id']}, {type(error).__name__})."
    threads.append({"cwd": folder, "name": title, "id": session})
    return row


def remote_transfer(machine, block, parent):
    fields = ("Klasör", "Prompt")
    payload = "\n".join((MARKER, f"Oturum ismi: {block['name']}", "Makine: localhost",
                        *(f"{key}: {block[key]}" for key in fields)))
    args = ["al", "--uygula", "--yerel"]
    if parent:
        args += ["--ust-oturum", parent]
    result = remote_call(machine, args, payload)
    if len(result) != 1:
        raise RuntimeError("Uzak oturum sonucu doğrulanamadı.")
    if not result[0].get("session"):
        error = result[0].get("error") or "durum bilinmiyor"
        raise RuntimeError(f"Uzak oturum açılamadı: {error}")
    return {**result[0], "name": block["name"]}


def apply_transfer(home, blocks, *, local_only=False, parent_id=None):
    if home != codex_home():
        raise ValueError("Taşıma için etkin Codex dizinini kullan.")
    if parent_id and not SESSION_ID.fullmatch(parent_id):
        raise ValueError("Üst oturum kimliği geçersiz.")
    available = [] if local_only else machines(home)
    mappings = data_dir(home) / "transfer-parents.json"
    completed = {}
    server, threads, result = None, [], []
    with ExitStack() as stack:
        for index, block in enumerate(blocks):
            title = block["name"]
            try:
                if not title or not block.get("Klasör") or not block.get("Prompt"):
                    raise ValueError("Oturum adı, klasör veya devir prompt'u eksik.")
                parent = completed.get(block["parent"]) if block["parent"] is not None else parent_id
                machine = target_machine(block.get("Makine", ""), available)
                if machine is not None:
                    row = remote_transfer(machine, block, parent)
                else:
                    if server is None:
                        start_daemon()
                        connected = stack.enter_context(AppServer(proxy=True))
                        threads = list(list_threads(connected, current_account_only=True))
                        server = connected
                    row = local_transfer(server, threads, block)
                    if parent:
                        with lock(mappings.with_suffix(".lock")):
                            current = read_json(mappings, {})
                            current[row["session"]] = parent
                            write_file(mappings, json_bytes(current))
                completed[index] = row["session"]
                result.append(row)
            except ERRORS as error:
                result.append({"name": title, "error": str(error)})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex-home", type=Path, default=codex_home())
    sub = parser.add_subparsers(dest="action", required=True)
    listing = sub.add_parser("liste")
    listing.add_argument("--gun", type=int, default=7, metavar="1-365")
    listing.add_argument("--filtre", default="")
    listing.add_argument("--hesap", default="")
    listing.add_argument("--makine", default="")
    listing.add_argument("--sirala", choices=("yeni", "eski", "ad"), default="yeni")
    for mode in (listing, sub.add_parser("ara")):
        mode.add_argument("--arsiv", action="store_true")
        mode.add_argument("--hepsi", action="store_true")
        mode.add_argument("--json", action="store_true")
    searching = sub.choices["ara"]
    searching.add_argument("sorgu")
    searching.add_argument("--sonuc", type=int, default=30)
    notes = sub.add_parser("devir")
    notes.add_argument("oturum", nargs="+")
    notes.add_argument("--iste", action="store_true")
    notes.add_argument("--dokum", action="store_true")
    transfer = sub.add_parser("tasima")
    transfer.add_argument("oturum", nargs="+")
    transfer.add_argument("--metin", action="store_true")
    transfer.add_argument("--hepsi", action="store_true")
    receive = sub.add_parser("al")
    receive.add_argument("--uygula", action="store_true")
    receive.add_argument("--json", action="store_true")
    receive.add_argument("--yerel", action="store_true", help=argparse.SUPPRESS)
    receive.add_argument("--ust-oturum", help=argparse.SUPPRESS)
    sub.add_parser("kullanim")
    sub.add_parser("hooks")
    args = parser.parse_args()
    home = args.codex_home.resolve()

    if args.action == "hooks":
        with AppServer() as server:
            data = server.call("hooks/list", {"cwds": [str(Path.cwd())]})
        for entry in data.get("data", []):
            for item in entry.get("hooks", []):
                print(item.get("eventName"), item.get("trustStatus"), item.get("statusMessage") or "")
            for error in entry.get("errors", []):
                print(f"Hook ayarı okunamadı: {error.get('path', '')}", file=sys.stderr)
        return 0
    if args.action == "kullanim":
        if home != codex_home():
            raise ValueError("Kullanım limitini etkin Codex dizininden oku.")
        with AppServer() as server:
            data = server.call("account/rateLimits/read")
        snapshot = (data.get("rateLimitsByLimitId") or {}).get("codex", data.get("rateLimits") or {})
        for window in (snapshot.get("primary"), snapshot.get("secondary")):
            if window:
                when = window.get("resetsAt")
                print(f"{window.get('windowDurationMins')} dk: %{window.get('usedPercent')}, sıfırlanma {timestamp(when) if when else 'bilinmiyor'}")
        return 0
    if args.action == "al":
        blocks = parse_transfer(sys.stdin.read())
        if args.uygula:
            result = apply_transfer(home, blocks, local_only=args.yerel, parent_id=args.ust_oturum)
            if args.json:
                print(json.dumps(result, ensure_ascii=False))
            else:
                for row in result:
                    outcome = row.get("error") or f"yeni oturum açıldı ({row['session']})"
                    if row.get("archived"):
                        outcome += f", eski oturum arşivlendi ({row['archived']})"
                    if row.get("warning"):
                        outcome += f". {row['warning']}"
                    print(f"{row['name']}: {outcome}")
            return int(any("error" in row for row in result))
        for block in blocks:
            print(f"{block['name']} · {block.get('Makine', '?')} · {block.get('Klasör', '?')}")
        return 0

    rows = entries(home, getattr(args, "arsiv", args.action == "devir"))
    if args.action == "liste":
        if not 1 <= args.gun <= 365:
            raise ValueError("Gün filtresi 1 ile 365 arasında olmalı.")
        if args.hepsi:
            remote_args = ["liste", "--gun", str(args.gun)] + (["--arsiv"] if args.arsiv else [])
            rows.extend(remote_data(home, remote_args))
        print_rows(catalog(rows, args.gun, args.filtre, args.hesap, args.makine, args.sirala), args.json)
    elif args.action == "ara":
        found = search(home, rows, args.sorgu, args.sonuc)
        if args.hepsi:
            remote_args = ["ara", "--sonuc", str(args.sonuc)]
            if args.arsiv:
                remote_args.append("--arsiv")
            found.extend(remote_data(home, [*remote_args, "--", args.sorgu]))
            found = sorted(found, key=lambda row: row["updatedAt"], reverse=True)[:args.sonuc]
        print_rows(found, args.json)
    elif args.action == "devir":
        found = find_rows(rows, args.oturum)
        if len(found) != len(args.oturum):
            raise ValueError("Devir için verilen oturumların tümü bulunamadı.")
        write_handoffs(home, found, args.iste, args.dokum)
    elif args.action == "tasima":
        if args.hepsi:
            rows.extend(remote_data(home, ["liste", "--gun", "365"]))
        if len(find_rows(rows, args.oturum)) != len(args.oturum):
            raise ValueError("Taşıma için verilen oturumların tümü bulunamadı.")
        print(transfer_text(rows, args.oturum, args.metin))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ERRORS as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
