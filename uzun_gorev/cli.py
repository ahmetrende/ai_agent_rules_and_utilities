"""The `uzun-gorev` command. The user works in the Desktop app and the skill calls this.

Exit codes: 0 done, 1 not done ("HATA: <reason>" on stderr), 2 wrong use.
"""
import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import sys
import threading
import time
from typing import Any, Dict, List, Optional

from uzun_gorev import worklist
from uzun_gorev.report import STATE_TEXT, short_report
from uzun_gorev.section import PACKAGE, Config
from uzun_gorev.task import (CLOSED_STATES, RUNNING_STATES, Task, TaskError, all_tasks, broken_states, find,
                             read_text, root, stamp, submit, weekly_cap)

STOPPED_STATES = ("durdu", "duraklatildi", "haftalik-limit", "karar-bekliyor")
READ_ONLY = ("durum", "izle", "rapor", "surum")  # a section may use only these
FOLLOW_LINES = 20
UNITS = {"sn": 1, "dk": 60, "sa": 3600, "gun": 86400, "gün": 86400}
DUMP_SCRIPT = "handoff-dump.py"


# ---------------------------------------------------------------- helpers


def runner_alive() -> bool:
    """The runner holds the lock for as long as it lives."""
    try:
        with open(os.path.join(root(), ".kilit")) as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
    except FileNotFoundError:
        return False
    except OSError:
        return True


def package_version() -> str:
    """The first 12 digits of a SHA-256 over the package files and the dump script."""
    names = []
    for folder, folders, files in os.walk(PACKAGE):
        folders[:] = [name for name in folders if name not in ("tests", "__pycache__")]
        names += [os.path.relpath(os.path.join(folder, name), PACKAGE) for name in files if not name.endswith(".pyc")]
    base = os.path.dirname(PACKAGE)
    dump = next((path for path in (os.path.join(base, DUMP_SCRIPT), os.path.join(base, "hooks", DUMP_SCRIPT))
                 if os.path.isfile(path)), None)
    digest = hashlib.sha256()
    for name, path in [(name, os.path.join(PACKAGE, name)) for name in sorted(names)] + [(DUMP_SCRIPT, dump)]:
        digest.update(name.encode() + b"\0")
        if path:
            with open(path, "rb") as handle:
                digest.update(handle.read())
        digest.update(b"\0")
    return digest.hexdigest()[:12]


def _given_text(value: str) -> str:
    """The text of the user. "-" reads stdin: quotes and line ends then survive SSH."""
    text = sys.stdin.buffer.read().decode("utf-8", "surrogateescape") if value == "-" else value
    if not text.strip():
        raise TaskError("Metin boş.")
    return text


def _seconds(value: str) -> int:
    match = re.match(r"(\d+)\s*(sn|dk|sa|gun|gün)$", value)
    if not match:
        raise argparse.ArgumentTypeError("süre 30dk, 2sa veya 1gun biçiminde olmalı")
    return int(match.group(1)) * UNITS[match.group(2)]


def _refuse(task: Task, action: str) -> None:
    raise TaskError("%s %s. Görevin durumu: %s." % (task.name, action, task.state()["durum"]))


def _percent(value: Optional[int], reset: Optional[float]) -> str:
    text = "bilinmiyor" if value is None else "%%%d" % value
    return text + (" (açılış %s TR)" % stamp(reset, "%Y-%m-%d %H:%M") if reset else "")


# ---------------------------------------------------------------- commands


def _start(args: argparse.Namespace) -> None:
    task = submit(args.klasor)
    print("Görev kuyruğa girdi: %s. İş sayısı: %d." % (task.name, len(worklist.parse(task.list_text()))))
    _warn_without_runner([task])


def _warn_without_runner(tasks: List[Task]) -> None:
    waiting = [task for task in tasks if task.state()["durum"] in RUNNING_STATES + ("kuyrukta",)]
    if waiting and not runner_alive():
        print("UYARI: yürütücü çalışmıyor. Görev ilerlemez. Kontrol komutu: systemctl status uzun-gorev")


def _status_row(task: Task) -> Dict[str, Any]:
    state = task.state()
    text = task.list_text()
    return {"ad": task.name, "klasor": task.folder, "durum": state["durum"], "neden": " ".join(state[key] for key in ("neden", "limit_uyarisi") if state.get(key)),
            "bolum": state.get("bolum", 0), "isler": worklist.counts(text), "baglam": state.get("baglam", 0),
            "limit": state.get("limit"), "rapor": task.path("rapor.md"), "branch": state.get("branch") or "",
            "asil_rapor": bool(state.get("asil_rapor")), "yurutucu": runner_alive(),
            "kararlar": [{"no": row.key, "metin": row.text} for row in worklist.parse(text)
                         if row.mark == worklist.QUESTION]}


def _status(args: argparse.Namespace) -> None:
    for problem in broken_states():  # such a task is in no list, so say it here
        print("UYARI: %s" % problem, file=sys.stderr)
    tasks = [find(args.ad)] if args.ad else [
        task for task in all_tasks() if task.state()["durum"] not in CLOSED_STATES] or [find(None)]
    rows = [_status_row(task) for task in tasks]
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return
    for row in rows:
        jobs = row["isler"]
        print("%s: %s, bölüm %d, %d/%d iş bitti" % (row["ad"], row["durum"], row["bolum"], jobs[worklist.DONE],
                                                    sum(jobs.values())))
        print("  Açık: %d. Karar bekleyen: %d. Yapılamayan: %d." % (
            jobs[worklist.OPEN], jobs[worklist.QUESTION], jobs[worklist.FAILED]))
        if row["durum"] in RUNNING_STATES:
            print("  Bağlam: %dK" % (row["baglam"] // 1000))
        elif row["baglam"]:
            print("  Son bölümün bağlamı: %dK" % (row["baglam"] // 1000))
        limit = row["limit"]
        if limit:
            print("  5 saatlik limit: %s. Haftalık limit: %s." % (
                _percent(limit.get("five_hour"), limit.get("five_reset")),
                _percent(limit.get("weekly"), limit.get("weekly_reset"))))
        print("  " + " ".join(part for part in (STATE_TEXT[row["durum"]], row["neden"]) if part))
        for question in row["kararlar"]:
            print("  Karar: %s" % question["metin"])
    _warn_without_runner(tasks)


def _log_lines(task: Task) -> List[str]:
    try:
        return read_text(task.path("olaylar.log")).splitlines()
    except FileNotFoundError:
        return []


def _watch(args: argparse.Namespace) -> None:
    task = find(args.ad)
    if args.son:
        first = stamp(time.time() - args.son)
        newer = False
        for line in _log_lines(task):
            newer = newer or line[:len(first)] >= first  # lines without a time follow the one above
            if newer:
                print(line)
        return
    shown = max(0, len(_log_lines(task)) - FOLLOW_LINES)
    try:
        while True:
            active = task.state()["durum"] in RUNNING_STATES + ("kuyrukta",)
            lines = _log_lines(task)
            for line in lines[shown:]:
                print(line, flush=True)
            shown = len(lines)
            if not active:
                return
            time.sleep(1)
    except KeyboardInterrupt:
        return


def _message(args: argparse.Namespace) -> None:
    task = find(args.ad)
    text = _given_text(args.metin)
    with task.locked():
        if task.state()["durum"] in CLOSED_STATES:
            _refuse(task, "kapandı, mesaj iletilemez")
        task.add_request("mesaj", text)
        queued = task.change(("karar-bekliyor",), durum="kuyrukta", queued_at=time.time(), asil_rapor=False)
    state = task.state()["durum"]
    if queued:
        print("Mesaj yazıldı. Görev kuyruğa geri girdi.")
        _warn_without_runner([task])
    elif state == "calisiyor":
        print("Mesaj yazıldı. Çalışan bölüm mesajı araç çağrısı bitince okur.")
    elif state in STOPPED_STATES:
        print("Mesaj yazıldı. Görev duruyor (%s). Mesajı okuması için: uzun-gorev surdur" % state)
    else:
        print("Mesaj yazıldı. Sonraki bölüm okur. Görevin durumu: %s." % state)


def _answer(args: argparse.Namespace) -> None:
    task = find(args.ad)
    if task.state()["durum"] in CLOSED_STATES:
        _refuse(task, "kapandı, karar yazılamaz")
    decision = " ".join(_given_text(args.karar).split())
    number = args.no.strip().rstrip(".")
    with task.locked():
        row = next((row for row in worklist.parse(task.list_text())
                    if row.key == number and row.mark == worklist.QUESTION), None)
        if row is None:
            raise TaskError("%s numaralı bekleyen karar yok." % number)
        # The decision goes to the task first: a section that sees the open row must find the approval.
        task.add_decision("- %s TR. %s Karar: %s" % (stamp(time.time(), "%Y-%m-%d %H:%M"), row.text, decision))
        if task.state()["durum"] == "calisiyor":  # its first message does not hold this decision
            task.add_request("karar", "%s Karar: %s" % (row.text, decision))
        task.write_list(worklist.answer(task.list_text(), number, decision))
        queued = task.change(("karar-bekliyor",), durum="kuyrukta", queued_at=time.time(), ilerlemesiz=0,
                             asil_rapor=False)
    task.log("karar yazıldı, iş %s" % number)
    if queued:
        print("Karar yazıldı. Görev kuyruğa geri girdi.")
        _warn_without_runner([task])
    elif task.state()["durum"] in STOPPED_STATES:
        print("Karar yazıldı. Görev duruyor (%s). Sürdürmek için: uzun-gorev surdur" % task.state()["durum"])
    else:
        print("Karar yazıldı. Çalışan veya sonraki bölüm uygular.")


def _pause(args: argparse.Namespace) -> None:
    task = find(args.ad)
    with task.locked():  # the runner must not end the task between the look and the request
        paused = task.change(("kuyrukta",), durum="duraklatildi", neden="")
        if not paused:
            if task.state()["durum"] not in RUNNING_STATES:
                _refuse(task, "çalışmıyor")
            task.add_request("duraklat-hemen" if args.hemen else "duraklat", "")
    if paused:
        print("Görev duraklatıldı. Bölüm çalışmıyordu.")
    else:
        print("Süreç kesilecek. Notlar yazılmaz." if args.hemen else "Bölüm notlarını yazacak. Sonra görev duracak.")


def _resume(args: argparse.Namespace) -> None:
    task = find(args.ad)
    if args.tavan is not None:
        weekly_cap(args.tavan)  # a wrong value must change nothing
    if task.state()["durum"] not in STOPPED_STATES:
        _refuse(task, "sürdürülemez")
    if args.tavan is not None:
        task.set_setting("haftalik-tavan", args.tavan)
        task.update(haftalik_not=None)
    if not task.change(STOPPED_STATES, durum="kuyrukta", queued_at=time.time(), neden="", ilerlemesiz=0,
                       asil_rapor=False):
        _refuse(task, "sürdürülemez")
    print("Görev kuyruğa geri girdi: %s." % task.name)
    _warn_without_runner([task])


def _cancel(args: argparse.Namespace) -> None:
    task = find(args.ad)
    with task.locked():
        cancelled = task.change(STOPPED_STATES + ("kuyrukta",), durum="iptal", neden="")
        if not cancelled:
            if task.state()["durum"] not in RUNNING_STATES:
                _refuse(task, "zaten kapandı")
            task.add_request("iptal", "")
    if cancelled:
        print("Görev iptal edildi. Dosyalar duruyor: %s" % task.folder)
    else:
        print("Süreç kesilecek. Sonra görev kapanacak. Dosyalar duruyor: %s" % task.folder)


def _report(args: argparse.Namespace) -> None:
    task = find(args.ad)
    try:
        text = read_text(task.path("rapor.md"))
    except FileNotFoundError:
        text = short_report(task, time.time())
    sys.stdout.write(text if text.endswith("\n") else text + "\n")
    if args.goruldu:
        state = task.update(rapor_goruldu=time.time())["durum"]
        print("\n[uzun-gorev] durum: %s, kapandı: %s" % (state, "evet" if state in CLOSED_STATES else "hayır"))


def _version(_: argparse.Namespace) -> None:
    print(package_version())


def _run_service(_: argparse.Namespace) -> int:
    from uzun_gorev.runner import Runner
    claude = os.environ.get("UZUN_GOREV_CLAUDE") or os.path.expanduser("~/.local/bin/claude")
    claude = claude if os.path.isfile(claude) else shutil.which("claude")
    if not claude:
        raise TaskError("claude komutu bulunamadı.")
    stop = threading.Event()
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: stop.set())
    code = Runner(Config(claude=claude, sleep=stop.wait, stopping=stop.is_set)).run_forever()
    if code:
        raise TaskError("Başka bir yürütücü çalışıyor.")
    return 0


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="uzun-gorev", description="Uzun görevleri yönetir.")
    commands = top.add_subparsers(dest="komut", metavar="komut", required=True)

    def add(name: str, run: Any, text: str, named: bool = True) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=text, description=text)
        command.set_defaults(run=run)
        if named:
            command.add_argument("ad", nargs="?", help="görevin adı. Tek görev varsa gerekmez")
        return command

    add("baslat", _start, "Hazır görev klasörünü kuyruğa koyar", False).add_argument("klasor")
    add("durum", _status, "Durumu gösterir").add_argument("--json", action="store_true")
    add("izle", _watch, "Olayları canlı gösterir").add_argument(
        "--son", type=_seconds, metavar="30dk", help="yalnız geçmişi basar")
    add("mesaj", _message, "Bölüme bilgi veya yeni iş iletir. Onay taşımaz").add_argument(
        "metin", help='metin. "-" stdin\'den okur')
    answer = add("cevap", _answer, "Bekleyen kararı yazar ve işi yeniden açar")
    answer.add_argument("no", help="iş numarası")
    answer.add_argument("karar", help='karar. "-" stdin\'den okur')
    add("duraklat", _pause, "Notlar yazılınca durdurur").add_argument(
        "--hemen", action="store_true", help="süreci keser, not beklemez")
    add("surdur", _resume, "Duran görevi kuyruğa geri koyar").add_argument(
        "--tavan", metavar="YÜZDE", help="yeni haftalık tavan")
    add("iptal", _cancel, "Görevi kapatır, dosyalar kalır")
    add("rapor", _report, "Raporu basar").add_argument(
        "--goruldu", action="store_true", help="raporu kullanıcıya gösterildi diye işaretler")
    add("surum", _version, "Sürümü basar", False)
    add("yurut", _run_service, "Yürütücü. Yalnız service çalıştırır", False)
    return top


def main(argv: List[str]) -> int:
    try:
        args = parser().parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    try:
        if os.environ.get("UZUN_GOREV") == "1" and args.komut not in READ_ONLY:
            raise TaskError("Bu komut bir bölüm içinden çalışmaz. Kararı kullanıcı verir.")
        return args.run(args) or 0
    except TaskError as exc:
        print("HATA: %s" % exc, file=sys.stderr)
        return 1
