"""The service: take a task from the queue and run its sections until it ends.

All state is in the task folder. The runner can stop at any moment (reboot, SIGTERM, a new
version) and the next start goes on with a new section. Only one runner works at a time and
it runs one task at a time.
"""
import dataclasses
import fcntl
import json
import os
import shutil
import subprocess
import traceback
from typing import Any, Dict, List, Optional, Tuple

from uzun_gorev import limits, prompts, worklist
from uzun_gorev.report import short_report
from uzun_gorev.section import PACKAGE, Config, SectionEnd, run_section, write_dump
from uzun_gorev.stream import WHAT_FIELDS
from uzun_gorev.task import RUNNING_STATES, Task, TaskError, all_tasks, next_queued, root, slug, stamp, write_text

IDLE_S = 5  # between two looks at the queue
WAIT_TICK_S = 4  # between two looks at the requests of the user during a wait
LIMIT_RECHECK_S = 1800
AFTER_RESET_S = 120
RETRY_S = (60, 300, 900, 1800)
MAX_ERROR_S = 6 * 3600
MIN_FREE_BYTES = 2 * 1024 ** 3
MAX_IDLE_SECTIONS = 2  # full sections in a row that closed no job
LOGIN_TRIES, LOGIN_RETRY_S = 3, 60
AUTH_TIMEOUT_S = 60
FULL_CAUSES = ("kendi", "baglam", "baglam-kesildi")  # the section had its chance to close a job
LOCK_TRIES = 10

GO, LEAVE = "", "ayril"


def retry_delay(failures: int) -> int:
    return RETRY_S[min(failures, len(RETRY_S)) - 1]


def org_id(claude: str) -> Optional[str]:
    """The organization of the CLI login. None: no login, or the command failed."""
    try:
        done = subprocess.run([claude, "auth", "status"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=AUTH_TIMEOUT_S)
        status = json.loads(done.stdout.decode("utf-8", "replace"))
        return (status.get("orgId") or None) if status.get("loggedIn") else None
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
        return None


# ---------------------------------------------------------------- worktree


def _git(folder: str, *args: str) -> str:
    done = subprocess.run(("git", "-C", folder) + args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE)
    if done.returncode:
        raise TaskError("git %s çalışmadı: %s" % (args[0], done.stderr.decode("utf-8", "replace").strip()[-300:]))
    return done.stdout.decode("utf-8", "surrogateescape").rstrip("\n")


def _free_branch(repo: str, name: str) -> str:
    used = set(_git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/uzun-gorev").splitlines())
    number, branch = 1, name
    while branch in used:
        number += 1
        branch = "%s-%d" % (name, number)
    return branch


def prepare_worktree(task: Task) -> str:
    """The folder where the sections work. A worktree is made once and then used again."""
    settings = task.settings
    if not settings["worktree"]:
        return settings["klasor"]
    target = task.path("calisma")
    inside = _git(settings["klasor"], "rev-parse", "--show-prefix").rstrip("/")
    if not (task.state().get("branch") and os.path.exists(os.path.join(target, ".git"))):
        if os.path.exists(target):  # a crash in the middle of "worktree add". No section worked here yet
            shutil.rmtree(target)
            _git(settings["klasor"], "worktree", "prune")
        branch = _free_branch(settings["klasor"], "uzun-gorev/" + slug(settings["ad"]))
        # The commit that the user saw in the summary, also when the clone moved on since then.
        _git(settings["klasor"], "worktree", "add", "-b", branch, target, task.state().get("commit") or "HEAD")
        task.update(branch=branch)
        task.log("worktree açıldı, branch %s" % branch)
    return os.path.join(target, inside) if inside else target


# ---------------------------------------------------------------- after a section


def _failed(end: SectionEnd) -> bool:
    """The section ended with an error that the runner did not cause."""
    return end.cause == "sessizlik" or (end.is_error and end.cause in ("kendi", "baglam"))


def _user_state(task: Task, cause: str = "") -> Optional[str]:
    wanted = task.user_stop()
    if wanted == "iptal":
        return "iptal"
    return "duraklatildi" if wanted or cause == "kullanici" else None


def after_section(task: Task, end: SectionEnd, open_jobs: int, closed: int) -> str:
    """The next step after a work section. The first rule that fits wins (table in the spec)."""
    failed = _failed(end)
    idle = task.state().get("ilerlemesiz", 0)
    if closed:
        idle = 0
    elif end.cause in FULL_CAUSES and not failed and not task.delivered_decisions():
        idle += 1  # a job with a new decision may wait for the next section, see decision_message()
    task.update(ilerlemesiz=idle)
    verdict = limits.decide(end.reading, task.settings["haftalik-tavan"])
    user = _user_state(task, end.cause)
    if user:
        return user
    if end.cause == "ek-kullanim" or verdict == "overage":
        return "durdu"
    if failed:
        return "hata"
    if not open_jobs:
        return "rapor"
    if end.cause == "limit-hafta" or verdict == "weekly":
        return "haftalik-limit"
    if end.cause == "limit-5" or verdict == "five_hour":
        return "bekle-5"
    if idle >= MAX_IDLE_SECTIONS:
        return "durdu"
    return "yeni"


def _error_text(end: SectionEnd) -> str:
    if end.cause == "sessizlik":
        return "Bölüm uzun süre hiçbir olay üretmedi."
    text = str((end.result or {}).get("result") or "Bölüm sonuç vermeden kapandı.")
    return " ".join(text.split())[:300]


def _denials(end: SectionEnd) -> List[Dict[str, str]]:
    found = []
    for call in (end.result or {}).get("permission_denials") or []:
        inputs = call.get("tool_input") or {}
        what = next((str(inputs[field]) for field in WHAT_FIELDS if inputs.get(field)), "")
        row = {"arac": str(call.get("tool_name")), "ne": " ".join(what.split())[:200]}
        found.append(dict(row, neden=call["reason"]) if call.get("reason") else row)
    return found


def _message_waits(task: Task) -> bool:
    return any(kind == "mesaj" for kind, _ in task.pending_requests())


def _work_left(task: Task) -> bool:
    return bool(worklist.counts(task.list_text())[worklist.OPEN]) or _message_waits(task)


def _percents(reading: Optional[limits.Reading]) -> Optional[List[Optional[int]]]:
    return [reading.five_hour, reading.weekly] if reading else None


class Runner:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg

    # ------------------------------------------------------------ the service

    def version_changed(self) -> bool:
        """The installer switched the "current" link to another version of this package."""
        base = os.path.realpath(os.path.expanduser("~/.local/share/uzun-gorev"))
        current = os.path.realpath(os.path.join(base, "current", "uzun_gorev"))
        package = os.path.realpath(PACKAGE)
        return package.startswith(base + os.sep) and os.path.isdir(current) and current != package

    def leaving(self) -> bool:
        return self.cfg.stopping() or self.version_changed()

    def run_forever(self) -> int:
        os.makedirs(root(), mode=0o700, exist_ok=True)
        with open(os.path.join(root(), ".kilit"), "a") as handle:
            # `uzun-gorev durum` holds the lock for a moment to see whether a runner is alive.
            for left in range(LOCK_TRIES, -1, -1):
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if not left:
                        return 1
                    self.cfg.sleep(0.5)
            while not self.leaving():
                running = [task for task in all_tasks() if task.state()["durum"] in RUNNING_STATES]
                task = running[0] if running else next_queued()
                if task:
                    self.run_task(task)
                else:
                    self.cfg.sleep(IDLE_S)
        return 0

    # ------------------------------------------------------------ one task

    def run_task(self, task: Task) -> str:
        """Run the task until it ends, stops or the service must leave. Returns its state."""
        try:
            if task.change(("kuyrukta",) + RUNNING_STATES, durum="calisiyor", neden=""):
                self._run(task)
            return task.state()["durum"]
        except TaskError as exc:
            reason = str(exc)
        except Exception as exc:  # one broken task must not stop the service
            reason = "Beklenmeyen hata: %s: %s" % (type(exc).__name__, exc)
            task.log(traceback.format_exc()[-1500:])
        return self._finish(task, "durdu", reason)

    def _run(self, task: Task) -> None:
        self._recover(task)
        if not task.state().get("basladi"):
            task.update(basladi=self.cfg.now())
        if task.settings["worktree"]:
            task.update(calisma=prepare_worktree(task))
        while self._gate(task) == GO:
            kind = "is" if _work_left(task) else "rapor"
            end, closed = self._section(task, kind)
            if end.cause == "servis":
                return
            step = self._after_report(task, end) if kind == "rapor" else after_section(
                task, end, worklist.counts(task.list_text())[worklist.OPEN], closed)
            if step != "hata" or closed:  # a section that closed a job broke the row of errors
                task.update(hata_sayisi=0, hata_ilk=None)
            if step == "hata":
                step = self._back_off(task, end)
            if step in ("yeni", "rapor", "bekle-5"):  # the gate waits for the limit
                self._write_short_report(task)
            elif self._end(task, step, end):
                return

    def _end(self, task: Task, state: str, end: SectionEnd) -> bool:
        """Leave the task in its new state. False: new work came in at the last moment."""
        reason = ""
        if state == "haftalik-limit":
            reason = self._weekly_reason(task)
        elif state == "durdu":
            reason = task.state().get("neden") or ""
            if end.cause == "ek-kullanim" or (end.reading and end.reading.overage):
                reason = self._overage_reason()
            elif not reason:
                reason = "Üst üste %d bölümde hiçbir iş kapanmadı." % MAX_IDLE_SECTIONS
        self._finish(task, state, reason)
        if state not in ("bitti", "karar-bekliyor"):
            return True
        # `cevap` and `mesaj` write first and then look at the state. Look again after the change.
        return not (_work_left(task) and task.change(("bitti", "karar-bekliyor"), durum="calisiyor"))

    @staticmethod
    def _overage_reason() -> str:
        return "Hesap ücretli ek kullanıma geçti. Görev bu yüzden durdu. Limit açılınca surdur komutunu çalıştır."

    @staticmethod
    def _weekly_reason(task: Task) -> str:
        limit = task.state().get("limit") or {}
        opening = limit.get("weekly_reset")
        return "Haftalık tavan: %%%d. Limitin açılış saati: %s. Sürdürmek için surdur komutunu çalıştır." % (
            task.settings["haftalik-tavan"], stamp(opening, "%Y-%m-%d %H:%M") + " TR" if opening else "bilinmiyor")

    def _finish(self, task: Task, state: str, reason: str) -> str:
        with task.locked():  # the CLI writes its requests under the same lock
            if task.user_stop() == "iptal":  # it came while the task was about to stop anyway
                state, reason = "iptal", ""
            task.close_user_stop()
            task.update(durum=state, neden=reason, durma_saati=self.cfg.now(), hata_sayisi=0, hata_ilk=None)
        task.log("durum: %s. %s" % (state, reason))
        self._write_short_report(task)
        return state

    def _write_short_report(self, task: Task) -> None:
        if task.state().get("asil_rapor"):
            return
        try:
            write_text(task.path("rapor.md"), short_report(task, self.cfg.now()))
        except TaskError as exc:  # a broken gorev.md: the state holds the reason already
            task.log("kısa rapor yazılamadı: %s" % exc)

    # ------------------------------------------------------------ before a section

    def _wait(self, task: Task, until: float) -> None:
        """Sleep until the time. A request of the user or the end of the service ends the wait."""
        while self.cfg.now() < until and not self.leaving() and not task.user_stop():
            self.cfg.sleep(min(WAIT_TICK_S, until - self.cfg.now()))

    def _gate(self, task: Task) -> str:
        """Wait until a section may start. GO, LEAVE, or the state in which the task ended."""
        logins = 0
        while True:
            if self.leaving():
                return LEAVE
            user = _user_state(task)
            if user:
                return self._finish(task, user, "")
            if shutil.disk_usage(task.folder).free < MIN_FREE_BYTES:
                return self._finish(task, "durdu", "Diskte 2 GB'tan az boş yer var. Yer aç. Sonra surdur komutunu çalıştır.")
            org = org_id(self.cfg.claude)
            if org is None:
                logins += 1
                if logins >= LOGIN_TRIES:
                    return self._finish(task, "durdu", "Claude CLI girişi okunamadı. Server'da claude auth login çalıştır. "
                                                       "Sonra surdur komutunu çalıştır.")
                self._wait(task, self.cfg.now() + LOGIN_RETRY_S)
                continue
            if org != task.settings["organizasyon"]:
                return self._finish(task, "durdu", "Claude CLI başka bir organizasyonla giriş yapmış. "
                                                   "Onaylanan organizasyonla giriş yap. Sonra surdur komutunu çalıştır.")
            reading = self._read_limits(task)
            verdict = limits.decide(reading, task.settings["haftalik-tavan"])
            if verdict == "overage":
                return self._finish(task, "durdu", self._overage_reason())
            if verdict == "weekly":
                return self._finish(task, "haftalik-limit", self._weekly_reason(task))
            if verdict != "five_hour":
                task.change(RUNNING_STATES, durum="calisiyor")
                return GO
            self._wait_for_the_limit(task, reading)

    def _read_limits(self, task: Task) -> Optional[limits.Reading]:
        now = self.cfg.now()
        known = limits.from_state(task.state())
        read = self.cfg.read_usage(self.cfg.claude, now)
        if read is None:
            task.log("/usage okunamadı, son bilinen limit kullanılıyor")
        reading = limits.fresh(limits.newest(known, read), now)
        blind = reading is None or reading.weekly is None
        task.update(limit_uyarisi="UYARI: Haftalık limit okunamıyor. Haftalık tavan bu yüzden çalışmayabilir."
                    if blind else "")
        if reading:
            task.update(limit=dataclasses.asdict(reading))
        return reading

    def _wait_for_the_limit(self, task: Task, reading: limits.Reading) -> None:
        now = self.cfg.now()
        if task.change(("calisiyor",), durum="limit-bekliyor", hata_sayisi=0, hata_ilk=None):
            opening = stamp(reading.five_reset, "%H:%M") + " TR" if reading.five_reset else "bilinmiyor"
            task.log("5 saatlik limit %%%d, bekleniyor. Açılış: %s" % (reading.five_hour, opening))
            self._write_short_report(task)
        until = now + LIMIT_RECHECK_S  # the limit can open early
        if reading.five_reset and until >= reading.five_reset:
            until = reading.five_reset + AFTER_RESET_S
        self._wait(task, until)

    # ------------------------------------------------------------ one section

    def _section(self, task: Task, kind: str) -> Tuple[SectionEnd, int]:
        """Run the next section and repair the list. Returns its end and the closed jobs."""
        if task.restore_text():
            task.log("gorev.md değişmişti, onaylanan metin geri yazıldı")
        state = task.state()
        n = state.get("bolum", 0) + 1
        write_text(task.start_copy(n), task.list_text())
        decided = [row.text for row in task.decided_rows()]
        task.close_decisions()  # before the message is built: a decision that comes now is in both
        message = prompts.report_message(task, n) if kind == "rapor" else prompts.first_message(
            task, n, state.get("yeniden_acilan") or [], decided)
        known = limits.from_state(state)
        row = {"no": n, "tur": kind, "basla": self.cfg.now(), "limit_once": _percents(known)}
        if kind == "is":  # new work: the full report of an earlier round is old now
            task.update(asil_rapor=False)
        task.update(bolum=n, oturum="", bolumler=(state.get("bolumler") or []) + [row])
        task.log("bölüm %d başladı (%s)" % (n, kind))
        end = run_section(task, n, kind, message, self.cfg)
        if end.reading:
            task.update(limit=dataclasses.asdict(limits.newest(known, end.reading)))
        return end, self._close(task, n, end)

    def _close(self, task: Task, n: int, end: SectionEnd) -> int:
        """Repair the list, count the closed jobs and complete the record of the section."""
        try:
            with open(task.start_copy(n), encoding="utf-8", errors="surrogateescape", newline="") as handle:
                before = handle.read()
        except FileNotFoundError:
            before = task.list_text()
        with task.locked():  # `cevap` changes the list too
            text, lost = worklist.restore_lost(before, task.list_text())
            text, opened = worklist.reopen_without_findings(worklist.number_rows(text), task.folder)
            dropped: List[str] = []
            if not task.had_message():  # without a word of the user nobody gave the job up
                text, dropped = worklist.reopen_dropped(before, text)
            if text != task.list_text():
                task.write_list(text)
        task.settle_messages(lost=end.is_error)
        for name, rows in (("listeden silinen iş geri eklendi", lost), ("bulgu dosyası olmayan iş yeniden açıldı", opened),
                           ("kullanıcı kararı olmadan bırakılan iş yeniden açıldı", dropped)):
            for row in rows:
                task.log("%s: %s" % (name, row))
        closed = worklist.closed_between(before, text)
        sections = task.state().get("bolumler") or []
        for row in sections:
            if row.get("no") == n:
                fresh = end.reading and end.reading.at > row["basla"]  # else it is the reading before the section
                row.update(bitis=self.cfg.now(), sebep=end.cause, hata=end.is_error, baglam=end.context,
                           kapanan=closed, retler=_denials(end), limit_sonra=_percents(end.reading) if fresh else None,
                           oturum=end.session)
        task.update(bolumler=sections, yeniden_acilan=lost + opened + dropped)
        task.log("bölüm %d bitti (%s), kapanan iş %d, bağlam %dK" % (n, end.cause, closed, end.context // 1000))
        return closed

    def _recover(self, task: Task) -> None:
        """Complete the record of a section that a reboot or a crash cut."""
        state = task.state()
        for row in state.get("bolumler") or []:
            if "bitis" not in row:
                if state.get("oturum"):
                    write_dump(task, row["no"], state["oturum"])
                self._close(task, row["no"], SectionEnd("servis", True, None, None, state.get("baglam") or 0,
                                                        state.get("oturum") or ""))

    def _after_report(self, task: Task, end: SectionEnd) -> str:
        user = _user_state(task, end.cause)
        if user:
            return user
        if end.cause == "ek-kullanim" or (end.reading and end.reading.overage):
            return "durdu"
        if _failed(end):
            return "hata"
        written = not end.is_error and task.report_is_new(task.state()["bolum"])
        if not written and end.cause in ("limit-5", "limit-hafta"):
            return "rapor"
        task.update(asil_rapor=written)
        if not written:
            task.log("rapor bölümü rapor yazmadı, kısa rapor kalıyor")
        if _work_left(task):
            task.update(asil_rapor=False)
            return "yeni"
        return "karar-bekliyor" if worklist.counts(task.list_text())[worklist.QUESTION] else "bitti"

    def _back_off(self, task: Task, end: SectionEnd) -> str:
        """Wait after an error. "yeni": try again. "durdu": errors for six hours without a break."""
        state, now = task.state(), self.cfg.now()
        failures, first = state.get("hata_sayisi", 0) + 1, state.get("hata_ilk") or now
        text = _error_text(end)
        if now - first >= MAX_ERROR_S:
            task.update(neden="Bölümler 6 saat boyunca hata verdi. Son hata: %s" % text)
            return "durdu"
        task.update(hata_sayisi=failures, hata_ilk=first)
        task.log("bölüm hata verdi, %d saniye sonra yeniden denenecek: %s" % (retry_delay(failures), text))
        self._wait(task, now + retry_delay(failures))
        return "yeni"
