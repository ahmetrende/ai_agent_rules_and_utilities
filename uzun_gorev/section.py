"""Run one section (one `claude -p` process) and watch it.

The main loop never waits longer than TICK_S, so silence, limits and the requests of the
user are checked also when the process prints nothing. The runner talks to the section only
through request files (istekler/). The section hook delivers them.
"""
import dataclasses
import glob
import json
import os
import queue
import shlex
import signal
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from uzun_gorev import limits, prompts
from uzun_gorev.stream import StreamState
from uzun_gorev.task import Task

FULL_WINDOW = 1_000_000
TICK_S = 1.0
SAVE_EVERY_S = 5.0
DRAIN_S = 2.0  # after the process ended: wait this long for a pipe that a child still holds
DUMP_TIMEOUT_S = 120
BACKGROUND_WAIT_MS = "1800000"
PACKAGE = os.path.dirname(os.path.realpath(__file__))
# A later cause replaces an earlier one only when it is stronger.
CAUSES = ("kendi", "baglam", "limit-5", "limit-hafta", "kullanici",
          "baglam-kesildi", "sessizlik", "ek-kullanim", "servis")


@dataclass(frozen=True)
class Config:
    claude: str
    silence_s: float = 2700
    poll_s: Optional[float] = None  # None: limits.poll_interval()
    kill_wait_s: float = 30
    limit_grace_s: float = 900  # from the stop request of a limit to the kill
    now: Callable[[], float] = time.time
    sleep: Callable[[float], None] = time.sleep
    read_usage: Callable[[str, float], Optional[limits.Reading]] = limits.read_usage
    stopping: Callable[[], bool] = lambda: False  # True: the service must end


@dataclass(frozen=True)
class SectionEnd:
    cause: str
    is_error: bool
    result: Optional[Dict[str, Any]]
    reading: Optional[limits.Reading]
    context: int
    session: str


def thresholds(window: int) -> Tuple[int, int, int]:
    """Context sizes for: the stop request, the second request, the kill."""
    if window >= FULL_WINDOW:
        return 300_000, 400_000, 450_000
    return window * 60 // 100, window * 75 // 100, window * 85 // 100


def build_command(task: Task, session: str, message: str, cfg: Config) -> List[str]:
    settings = task.settings
    hook = {"type": "command", "timeout": 30,
            "command": " ".join(shlex.quote(part) for part in (sys.executable, os.path.join(PACKAGE, "section_hook.py")))}
    hooks = {"hooks": {event: [{"hooks": [hook]}] for event in ("PostToolBatch", "Stop")}}
    command = [cfg.claude, "-p", message, "--output-format", "stream-json", "--verbose", "--session-id", session,
               "--settings", json.dumps(hooks), "--permission-mode", "auto", "--permission-prompts", "none",
               "--add-dir", task.folder]
    if not settings["mcp"]:
        command.append("--strict-mcp-config")
    if settings["izinler"]:
        command += ["--allowedTools"] + settings["izinler"]
    if settings["model"]:
        command += ["--model", settings["model"]]
    return command


def _environment(task: Task, n: int, kind: str) -> Dict[str, str]:
    return dict(os.environ, UZUN_GOREV="1", UZUN_GOREV_KLASOR=task.folder, UZUN_GOREV_BOLUM=str(n),
                UZUN_GOREV_TUR=kind, CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=BACKGROUND_WAIT_MS)


def write_dump(task: Task, n: int, session: str) -> None:
    """Write notlar/bolum-N-dokum.md from the transcript. An error is logged and never raised."""
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    found = glob.glob(os.path.join(glob.escape(config), "projects", "*", session + ".jsonl"))
    # The installed copy has the script next to the package, the repo has it in hooks/.
    base = os.path.dirname(PACKAGE)
    scripts = [path for path in (os.path.join(base, "handoff-dump.py"), os.path.join(base, "hooks", "handoff-dump.py"))
               if os.path.isfile(path)]
    if not found or not scripts:
        task.log("bölüm %d: döküm yazılmadı, %s bulunamadı" % (n, "transcript" if not found else "handoff-dump.py"))
        return
    try:
        done = subprocess.run([sys.executable, scripts[0], "--transcript", found[0], "--session", session,
                               "--out", prompts.note_paths(task, n)[2]], stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=DUMP_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as exc:
        task.log("bölüm %d: döküm yazılamadı: %s" % (n, type(exc).__name__))
        return
    if done.returncode:
        task.log("bölüm %d: döküm yazılamadı: %s" % (n, done.stderr.decode("utf-8", "replace")[-200:]))


def _descendants(pid: int) -> List[int]:
    try:
        table = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, timeout=10).stdout.decode()
    except (OSError, subprocess.SubprocessError):
        return []
    children: Dict[int, List[int]] = {}
    for line in table.splitlines():
        child, parent = (int(word) for word in line.split())
        children.setdefault(parent, []).append(child)
    found, left = [], [pid]
    while left:
        new = children.get(left.pop(), [])
        found += new
        left += new
    return found


def _kill_group(process: "subprocess.Popen[bytes]") -> None:
    """SIGKILL for the process, its group and its children. The Bash tool of claude starts each
    command in a session of its own, so the group signal alone does not reach them."""
    children = _descendants(process.pid) if process.poll() is None else []
    try:
        os.killpg(process.pid, signal.SIGKILL)  # the process leads its own group
    except (ProcessLookupError, PermissionError):
        pass
    for child in children:
        try:
            os.kill(child, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


class _Watch:
    """The state of one running section and the rules that end it."""

    def __init__(self, task: Task, n: int, kind: str, cfg: Config, process: "subprocess.Popen[bytes]") -> None:
        self.task, self.n, self.cfg, self.process = task, n, cfg, process
        self.report = kind == "rapor"
        self.cap = task.settings["haftalik-tavan"]
        self.stream = StreamState(task.state().get("pencere") or FULL_WINDOW)
        self.stream.last_activity = cfg.now()
        self.events: "queue.Queue[Tuple[str, Any]]" = queue.Queue()
        self.cause = "kendi"
        self.context = 0
        self.reading = limits.from_state(task.state())  # the runner read it just now
        self.asked = set()  # request kinds that were written
        self.limit_asked_at: Optional[float] = None
        self.window_known = False
        self.kill_at: Optional[float] = None  # monotonic time of the SIGKILL
        self.next_poll = cfg.now() + self._poll_interval()
        self.polling = False
        self.poll_problems = set()  # logged once each
        self.next_save = 0.0
        self.saved: Tuple[Any, ...] = ()

    # ------------------------------------------------------------ actions

    def _set_cause(self, cause: str) -> None:
        if CAUSES.index(cause) > CAUSES.index(self.cause):
            self.cause = cause

    def _ask(self, kind: str, cause: Optional[str]) -> None:
        if cause:
            self._set_cause(cause)
        if kind in self.asked or self.kill_at is not None:
            return
        self.asked.add(kind)
        self.task.add_request(kind, prompts.stop_request(self.task, self.n, kind, self.report))
        self.task.log("bölüm %d: istek yazıldı (%s), bağlam %dK" % (self.n, kind, self.stream.context // 1000))

    def _kill(self, cause: str) -> None:
        if self.kill_at is not None:
            return
        self._set_cause(cause)
        self.kill_at = time.monotonic() + self.cfg.kill_wait_s
        self.task.log("bölüm %d: süreç kesiliyor (%s), bağlam %dK" % (self.n, cause, self.stream.context // 1000))
        self.process.send_signal(signal.SIGINT)

    # ------------------------------------------------------------ checks

    def check_context(self) -> None:
        first, second, top = thresholds(self.stream.window)
        self.context = max(self.context, self.stream.context)
        if self.stream.context >= top:
            self._kill("baglam-kesildi")
        elif self.stream.context >= second:
            self.asked.add("dur")  # the second request holds everything that the first one says
            self._ask("dur-2", "baglam")
        elif self.stream.context >= first and CAUSES.index(self.cause) <= CAUSES.index("baglam"):
            # A limit or a pause already said "stop now". This request would allow one more job.
            self._ask("dur", "baglam")

    def check_limits(self) -> None:
        current = limits.fresh(self.reading, self.cfg.now())
        verdict = limits.decide(current, self.cap)
        if verdict == "overage":
            self._kill("ek-kullanim")
        elif verdict in ("weekly", "five_hour"):
            cause = "limit-hafta" if verdict == "weekly" else "limit-5"
            self._ask("dur-limit", cause)
            self.limit_asked_at = self.limit_asked_at or self.cfg.now()
            # The request arrives only after the running tool calls. Subagents go on until then.
            if (current.weekly or 0) >= self.cap + limits.WEEKLY_KILL_OVER \
                    or (current.five_hour or 0) >= limits.FIVE_HOUR_KILL:
                self._kill(cause)
        if not self.report and self.reading and self.reading.weekly is not None \
                and self.cap - limits.WEEKLY_NOTE_BEFORE <= self.reading.weekly < self.cap:
            self._ask_for_weekly_note()

    def _ask_for_weekly_note(self) -> None:
        """Once in a weekly window. Every later section would else start with writing notes."""
        if "not-haftalik" in self.asked:
            return
        reset = self.reading.weekly_reset or 0
        asked = self.task.state().get("haftalik_not")
        if asked is not None and abs(reset - asked) < limits.SEVEN_DAYS / 2:
            self.asked.add("not-haftalik")
            return
        self._ask("not-haftalik", None)
        self.task.update(haftalik_not=reset)

    def check_user(self) -> None:
        wanted = self.task.user_stop()
        if wanted == "duraklat":  # the hook asks for the notes, the section ends itself
            self._set_cause("kullanici")
        elif wanted:
            self._kill("kullanici")

    def check_window(self) -> None:
        size = None if self.window_known else self.task.window(self.n)
        if size:
            self.window_known = True
            self.stream.window = size
            self.check_context()

    def check(self) -> None:
        """Everything that depends on time or on files and not on an event."""
        now = self.cfg.now()
        self.check_user()
        self.check_window()
        if self.limit_asked_at is not None and now - self.limit_asked_at > self.cfg.limit_grace_s:
            self._kill(self.cause)
        if self.cfg.stopping():
            self._kill("servis")
        if now - self.stream.last_activity > self.cfg.silence_s:
            self._kill("sessizlik")
        if self.kill_at is not None and time.monotonic() >= self.kill_at:
            _kill_group(self.process)
        if now >= self.next_poll and not self.polling:
            self.polling = True
            threading.Thread(target=self._poll, daemon=True).start()
        if time.monotonic() >= self.next_save:
            self.save()

    # ------------------------------------------------------------ limits

    def _poll_interval(self) -> float:
        return self.cfg.poll_s if self.cfg.poll_s is not None else limits.poll_interval(self.reading)

    def _poll(self) -> None:
        try:
            reading = self.cfg.read_usage(self.cfg.claude, self.cfg.now())
        except Exception:  # a broken reading must not end the watch
            reading = None
        self.events.put(("usage", reading))

    def on_usage(self, reading: Optional[limits.Reading]) -> None:
        self.polling = False
        for problem in limits.problems(reading):
            if problem not in self.poll_problems:
                self.poll_problems.add(problem)
                self.task.log("bölüm %d: %s, yalnız limit olayları izleniyor" % (self.n, problem))
        self.on_reading(reading)
        self.next_poll = self.cfg.now() + self._poll_interval()

    def on_reading(self, reading: Optional[limits.Reading]) -> None:
        if reading:
            self.reading = limits.newest(self.reading, reading)
            self.check_limits()

    # ------------------------------------------------------------ events

    def on_line(self, line: bytes) -> None:
        before = self.stream.reading
        for text in self.stream.feed(line.decode("utf-8", "replace"), self.cfg.now()):
            self.task.log("b%d %s" % (self.n, text))
        if self.stream.reading is not before:
            self.on_reading(self.stream.reading)
        self.check_context()

    def read_output(self) -> None:
        for line in self.process.stdout:
            self.events.put(("line", line))
        self.events.put(("eof", None))

    def save(self) -> None:
        self.next_save = time.monotonic() + SAVE_EVERY_S
        now = (self.context, self.reading)
        if now != self.saved:
            self.saved = now
            fields: Dict[str, Any] = {"baglam": self.context}
            if self.reading:
                fields["limit"] = dataclasses.asdict(self.reading)
            self.task.update(**fields)

    def run(self) -> None:
        threading.Thread(target=self.read_output, daemon=True).start()
        ended_at = None
        while True:
            try:
                kind, value = self.events.get(timeout=min(TICK_S, max(self.cfg.silence_s / 5, 0.05)))
            except queue.Empty:
                kind, value = "", None
            if kind == "eof":
                self.process.stdout.close()
                break
            if kind == "line":
                self.on_line(value)
            elif kind == "usage":
                self.on_usage(value)
            self.check()
            if self.process.poll() is not None and kind != "line":
                ended_at = ended_at or time.monotonic()
                if time.monotonic() - ended_at > DRAIN_S:
                    break
        while True:  # stdout can close before the process ends
            try:
                self.process.wait(timeout=TICK_S)
                break
            except subprocess.TimeoutExpired:
                self.check()
        self.check_user()
        if self.kill_at is not None:
            _kill_group(self.process)  # children that the cut process left behind


def run_section(task: Task, n: int, kind: str, message: str, cfg: Config) -> SectionEnd:
    """Run section n. kind: "is" (work) or "rapor" (the report)."""
    state = task.state()
    folder = state.get("calisma") or task.settings["klasor"]
    session = str(uuid.uuid4())
    task.drop_section_requests()
    task.update(oturum=session, baglam=0)
    command = build_command(task, session, message, cfg)
    try:
        with open(task.path("istekler", "bolum-%d-hata.log" % n), "wb") as errors:
            process = subprocess.Popen(command, cwd=folder, env=_environment(task, n, kind), stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=errors, start_new_session=True)
    except OSError as exc:  # no memory, or an update replaces the file: the runner tries again
        task.log("bölüm %d: claude başlatılamadı: %s" % (n, exc))
        return SectionEnd("kendi", True, {"result": "claude başlatılamadı: %s" % exc}, None, 0, session)
    try:
        watch = _Watch(task, n, kind, cfg, process)
        watch.run()
    except BaseException:
        _kill_group(process)
        raise
    watch.save()
    result = watch.stream.result
    if watch.stream.window != state.get("pencere"):
        task.update(pencere=watch.stream.window)
    if result is None:
        with open(task.path("istekler", "bolum-%d-hata.log" % n), encoding="utf-8", errors="replace") as handle:
            task.log("bölüm %d: sonuç olayı gelmedi, çıkış kodu %s. %s" % (n, process.returncode, handle.read()[-300:]))
    write_dump(task, n, session)
    return SectionEnd(watch.cause, result is None or bool(result.get("is_error")), result, watch.reading,
                      watch.context, session)
