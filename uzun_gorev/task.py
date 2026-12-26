"""The folder of a long task: settings, state, list, requests, and the queue of all tasks.

Everything about a task is in its folder, so the runner and the CLI share no memory and
the runner can start again at any moment. Files: gorev.md (front matter + the request of
the user), liste.md, durum.json, olaylar.log, istekler/, bulgular/, notlar/, rapor.md.
"""
import contextlib
import fcntl
import json
import os
import re
import subprocess
import time
import unicodedata
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from uzun_gorev import worklist

TR_OFFSET = 3 * 3600  # Turkey keeps UTC+3 all year
STATES = ("kuyrukta", "calisiyor", "limit-bekliyor", "haftalik-limit", "karar-bekliyor",
          "duraklatildi", "durdu", "iptal", "bitti")
CLOSED_STATES = ("iptal", "bitti")
RUNNING_STATES = ("calisiyor", "limit-bekliyor")  # the runner owns the task
SECTION_KINDS = ("dur", "dur-2", "dur-limit", "not-haftalik")  # written by the runner for one section
KILL_KINDS = ("duraklat-hemen", "iptal")  # for the runner, never given to the section
USER_STOP_KINDS = ("iptal", "duraklat-hemen", "duraklat")  # strongest first
KINDS = ("mesaj", "karar", "duraklat") + SECTION_KINDS + KILL_KINDS
APPROVAL_HEADINGS = ("## Önceden onaylananlar", "## Kararlar")
BOUNDARY_HEADINGS = ("## Sınırlar",)
APPROVED_DIR = ".onaylar"
MAX_WEEKLY_CAP = 95
DEFAULTS: Dict[str, Any] = {"worktree": False, "mcp": False, "model": "", "haftalik-tavan": 80, "izinler": []}


class TaskError(Exception):
    """A problem that the user can fix. The text is shown to the user."""


def root() -> str:
    return os.path.realpath(os.path.expanduser(os.environ.get("UZUN_GOREV_HOME") or "~/uzun-gorev"))


def slug(name: str) -> str:
    text = name.translate(str.maketrans("ıİIŞşĞğÜüÖöÇç", "iiissgguuoocc")).lower()
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", text)[:40].strip("-") or "gorev"


def stamp(epoch: float, form: str = "%Y-%m-%d %H:%M:%S") -> str:
    return time.strftime(form, time.gmtime(epoch + TR_OFFSET))


def read_text(path: str) -> str:
    # surrogateescape and newline="" keep the bytes that a section or an editor wrote.
    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as handle:
        return handle.read()


def write_text(path: str, text: str) -> None:
    """Write the whole file in one step. A power cut leaves the old or the new text."""
    temp = "%s.%d.tmp" % (path, os.getpid())
    with open(temp, "w", encoding="utf-8", errors="surrogateescape", newline="") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)
    folder = os.open(os.path.dirname(path), os.O_RDONLY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


def _front_matter(text: str) -> Dict[str, str]:
    match = re.match(r"---\r?\n(.*?)\r?\n---(?:\r?\n|$)", text, re.S)
    if not match:
        raise TaskError("gorev.md dosyasının başında ayar bölümü (---) yok.")
    pairs = (line.split(":", 1) for line in match.group(1).splitlines() if ":" in line)
    return {key.strip(): value.strip() for key, value in pairs}


def _yes_no(key: str, value: str) -> bool:
    if value.lower() in ("evet", "hayir", "hayır", ""):
        return value.lower() == "evet"
    raise TaskError("%s ayarı evet veya hayir olmalı: %s" % (key, value))


def weekly_cap(value: str) -> int:
    match = re.match(r"%?(\d{1,3})\s*(?:#.*)?$", value)
    if not match or not 1 <= int(match.group(1)) <= MAX_WEEKLY_CAP:
        raise TaskError("haftalik-tavan 1 ile %d arasında bir sayı olmalı: %s" % (MAX_WEEKLY_CAP, value))
    return int(match.group(1))


def parse_settings(text: str) -> Dict[str, Any]:
    raw = _front_matter(text)
    settings = dict(DEFAULTS)
    for key in ("ad", "klasor", "organizasyon"):
        settings[key] = raw.get(key, "")
        if not settings[key]:
            raise TaskError("gorev.md içinde %s ayarı boş." % key)
    settings["klasor"] = os.path.expanduser(settings["klasor"])
    for key in ("worktree", "mcp"):
        settings[key] = _yes_no(key, raw.get(key, ""))
    settings["model"] = raw.get("model", "")
    if raw.get("haftalik-tavan"):
        settings["haftalik-tavan"] = weekly_cap(raw["haftalik-tavan"])
    # Commas inside parentheses belong to the pattern: "Bash(git push origin a, b)".
    rules = re.split(r",(?![^()]*\))", raw.get("izinler", ""))
    settings["izinler"] = [rule.strip() for rule in rules if rule.strip()]
    return settings


class Task:
    def __init__(self, folder: str) -> None:
        self.folder = os.path.realpath(folder)
        self.name = os.path.basename(self.folder)
        self._depth = 0  # of locked()

    def path(self, *parts: str) -> str:
        return os.path.join(self.folder, *parts)

    # ------------------------------------------------------------ files

    @property
    def settings(self) -> Dict[str, Any]:
        return parse_settings(self._task_text())

    def _text(self, name: str) -> str:
        try:
            return read_text(self.path(name))
        except OSError as exc:
            raise TaskError("%s okunamadı: %s" % (self.path(name), exc.strerror))

    # The sections can write to the task folder, so gorev.md there is only for reading. The
    # settings and the approvals come from a copy outside of it, which only the CLI changes.

    def _approved_path(self) -> str:
        return os.path.join(os.path.dirname(self.folder), APPROVED_DIR, self.name + ".md")

    def _task_text(self) -> str:
        try:
            return read_text(self._approved_path())
        except FileNotFoundError:
            if os.path.exists(self.path("durum.json")):
                raise TaskError("Görevin onay kopyası yok: %s" % self._approved_path())
            return self._text("gorev.md")  # not submitted yet

    def approve_text(self, text: str) -> None:
        """Make this text the task: the copy first, then the file that the sections read."""
        os.makedirs(os.path.dirname(self._approved_path()), mode=0o700, exist_ok=True)
        write_text(self._approved_path(), text)
        os.chmod(self._approved_path(), 0o600)
        self.restore_text()

    def restore_text(self) -> bool:
        """Write gorev.md again when it is not the approved text. True: it was changed."""
        text = self._task_text()
        try:
            if self._text("gorev.md") == text:
                return False
        except TaskError:
            pass
        write_text(self.path("gorev.md"), text)
        return True

    def set_setting(self, key: str, value: str) -> None:
        with self.locked():
            head, body = re.match(r"(---\r?\n.*?\r?\n)(---.*)$", self._task_text(), re.S).groups()
            line = "%s: %s\n" % (key, value)
            head, changed = re.subn(r"(?m)^%s:.*\n" % re.escape(key), lambda _: line, head)
            self.approve_text(head + ("" if changed else line) + body)

    def list_text(self) -> str:
        try:
            return read_text(self.path("liste.md"))
        except FileNotFoundError:
            return ""

    def write_list(self, text: str) -> None:
        write_text(self.path("liste.md"), text)

    def _blocks(self, headings: Sequence[str]) -> str:
        found = []
        for block in re.split(r"(?m)^(?=##? )", self._task_text()):
            heading, _, body = block.partition("\n")
            if heading.strip() in headings and body.strip():
                found.append(heading.strip() + "\n" + body.strip("\r\n"))
        return "\n\n".join(found)

    def approvals(self) -> str:
        """The approval and decision sections of the task, whole. Empty when both are empty."""
        return self._blocks(APPROVAL_HEADINGS)

    def boundaries(self) -> str:
        return self._blocks(BOUNDARY_HEADINGS)

    def add_decision(self, line: str) -> None:
        with self.locked():
            self._add_decision(line)

    def _add_decision(self, line: str) -> None:
        text = self._task_text()
        if not text.endswith("\n"):
            text += "\n"
        heading = APPROVAL_HEADINGS[1]
        match = re.search(r"(?m)^%s[ \t]*\r?\n" % re.escape(heading), text)
        if not match:
            text += "\n%s\n%s\n" % (heading, line)
        else:
            after = re.search(r"(?m)^##? ", text[match.end():])
            end = match.end() + after.start() if after else len(text)
            text = "%s\n%s\n%s%s" % (text[:end].rstrip(), line, "\n" if after else "", text[end:])
        self.approve_text(text)

    def log(self, message: str) -> None:
        with open(self.path("olaylar.log"), "a", encoding="utf-8", errors="replace") as handle:
            handle.write("%s %s\n" % (stamp(time.time()), " ".join(message.split())))

    def start_copy(self, n: int) -> str:
        """The list as it was when section n started. Its file time is the start of the section."""
        return self.path("istekler", "bolum-%d-liste.md" % n)

    def report_is_new(self, n: int) -> bool:
        try:
            return os.stat(self.path("rapor.md")).st_mtime_ns > os.stat(self.start_copy(n)).st_mtime_ns
        except FileNotFoundError:
            return False

    def window(self, n: int) -> Optional[int]:
        """The context window of section n. The hook writes it, the runner reads it."""
        try:
            return int(read_text(self.path("istekler", "bolum-%d-pencere" % n)))
        except (OSError, ValueError):
            return None

    def save_window(self, n: int, size: Any) -> None:
        if isinstance(size, int) and size > 0 and size != self.window(n):
            write_text(self.path("istekler", "bolum-%d-pencere" % n), str(size))

    # ------------------------------------------------------------ state

    @contextlib.contextmanager
    def locked(self) -> Iterator[None]:
        """Hold off the other processes that change this task. May be nested."""
        if self._depth:
            yield
            return
        with open(self.path(".durum.kilit"), "a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            self._depth += 1
            try:
                yield
            finally:
                self._depth -= 1

    def state(self) -> Dict[str, Any]:
        path = self.path("durum.json")
        try:
            state = json.loads(read_text(path))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            raise TaskError("durum dosyası okunamadı: %s (%s)" % (path, exc))
        if not isinstance(state, dict):
            raise TaskError("durum dosyası bozuk: %s" % path)
        return state

    def _save(self, state: Dict[str, Any]) -> Dict[str, Any]:
        write_text(self.path("durum.json"), json.dumps(state, ensure_ascii=False, indent=1) + "\n")
        return state

    def update(self, **fields: Any) -> Dict[str, Any]:
        with self.locked():
            return self._save(dict(self.state(), **fields))

    def change(self, allowed: Sequence[str], **fields: Any) -> bool:
        """update(), but only when the task is in one of the allowed states."""
        with self.locked():
            state = self.state()
            if state.get("durum") not in allowed:
                return False
            self._save(dict(state, **fields))
            return True

    # ------------------------------------------------------------ requests

    def _requests(self, suffixes: Sequence[str]) -> List[Tuple[str, str]]:
        """(file name, kind) of the requests, oldest first."""
        try:
            names = sorted(os.listdir(self.path("istekler")))
        except FileNotFoundError:
            return []
        found = []
        for name in names:
            match = re.match(r"\d+-([a-z0-9-]+)\.(\w+)$", name)
            if match and match.group(2) in suffixes:
                found.append((name, match.group(1)))
        return found

    def _move_request(self, name: str, suffix: str) -> Optional[str]:
        target = self.path("istekler", name.rsplit(".", 1)[0] + "." + suffix)
        try:
            os.rename(self.path("istekler", name), target)
        except FileNotFoundError:  # another process took it
            return None
        return target

    def add_request(self, kind: str, text: str) -> str:
        if kind not in KINDS:
            raise ValueError(kind)
        os.makedirs(self.path("istekler"), exist_ok=True)
        path = self.path("istekler", "%d-%s.txt" % (time.time_ns(), kind))
        write_text(path, text)
        return path

    def pending_requests(self) -> List[Tuple[str, str]]:
        return [(kind, read_text(self.path("istekler", name))) for name, kind in self._requests(("txt",))]

    def take_requests(self) -> List[Tuple[str, str]]:
        """The pending requests for the section, each one only once."""
        taken = []
        for name, kind in self._requests(("txt",)):
            path = self._move_request(name, "iletildi") if kind not in KILL_KINDS else None
            if path:
                taken.append((kind, read_text(path)))
        return taken

    def drop_section_requests(self) -> None:
        """A stop request belongs to one section. The next section must not get it."""
        for name, kind in self._requests(("txt",)):
            if kind in SECTION_KINDS:
                self._move_request(name, "kapandi")

    def settle_messages(self, lost: bool) -> None:
        """After a section: a message that it got is done, or comes again when the section was cut."""
        for name, kind in self._requests(("iletildi",)):
            if kind == "mesaj":
                self._move_request(name, "txt" if lost else "kapandi")

    def delivered_decisions(self) -> List[str]:
        """The decisions that the hook gave to the running section. Its first message does not
        hold them, and auto mode may not count a text from a hook as an approval."""
        return [read_text(self.path("istekler", name)) for name, kind in self._requests(("iletildi",))
                if kind == "karar"]

    def decided_rows(self) -> List[worklist.Row]:
        """The open rows whose decision came while the section was running."""
        keys = {worklist.row_key(text) for text in self.delivered_decisions()}
        return [row for row in worklist.parse(self.list_text()) if row.mark == worklist.OPEN and row.key in keys]

    def close_decisions(self) -> None:
        """Before a section: its first message holds every decision, so no request is needed."""
        for name, kind in self._requests(("txt", "iletildi")):
            if kind == "karar":
                self._move_request(name, "kapandi")

    def had_message(self) -> bool:
        return any(kind == "mesaj" for _, kind in self._requests(("txt", "iletildi", "kapandi")))

    def user_stop(self) -> Optional[str]:
        """The strongest pause or cancel request that the runner has not closed yet.

        A delivered request counts too: the section got it, but the state did not change yet.
        """
        kinds = {kind for _, kind in self._requests(("txt", "iletildi"))}
        return next((kind for kind in USER_STOP_KINDS if kind in kinds), None)

    def close_user_stop(self) -> None:
        for name, kind in self._requests(("txt", "iletildi")):
            if kind in USER_STOP_KINDS:
                self._move_request(name, "kapandi")


# ---------------------------------------------------------------- queue


def _head_commit(folder: str) -> str:
    done = subprocess.run(("git", "-C", folder, "rev-parse", "--verify", "HEAD"), stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if done.returncode:
        raise TaskError("worktree için çalışma klasörü bir git repo'su olmalı: %s" % folder)
    return done.stdout.decode().strip()


def submit(folder: str) -> Task:
    """Check a folder that the skill wrote and put it into the queue."""
    task = Task(folder)
    if os.path.dirname(task.folder) != root():
        raise TaskError("Görev klasörü %s altında olmalı: %s" % (root(), task.folder))
    if os.path.exists(task.path("durum.json")):
        raise TaskError("Bu görev zaten başlatıldı: %s" % task.name)
    settings = task.settings
    if not os.path.isdir(settings["klasor"]):
        raise TaskError("Çalışma klasörü bulunamadı: %s" % settings["klasor"])
    if not os.path.isfile(task.path("liste.md")):
        raise TaskError("Görev klasöründe liste.md yok: %s" % task.folder)
    commit = _head_commit(settings["klasor"]) if settings["worktree"] else ""
    text = worklist.number_rows(task.list_text())
    if not worklist.counts(text)[worklist.OPEN]:
        raise TaskError("liste.md içinde açık iş yok. Satır biçimi: - [ ] 1. <iş> → bulgular/01-<ad>.md")
    os.chmod(root(), 0o700)
    os.chmod(task.folder, 0o700)
    for name in ("bulgular", "notlar", "istekler"):
        os.makedirs(task.path(name), exist_ok=True)
    task.write_list(text)
    task.approve_text(task._text("gorev.md"))
    task.update(durum="kuyrukta", queued_at=time.time(), bolum=0, bolumler=[], commit=commit)
    task.log("görev kuyruğa girdi")
    return task


def all_tasks() -> List[Task]:
    """Every submitted task with a readable state, by folder name."""
    try:
        names = sorted(os.listdir(root()))
    except FileNotFoundError:
        return []
    tasks = []
    for name in names:
        task = Task(os.path.join(root(), name))
        try:
            if task.state().get("durum") in STATES:
                tasks.append(task)
        except (TaskError, OSError):
            continue
    return tasks


def broken_states() -> List[str]:
    """The state files that all_tasks() leaves out because they cannot be read."""
    found = []
    for name in sorted(os.listdir(root())) if os.path.isdir(root()) else []:
        if not os.path.isdir(os.path.join(root(), name)):
            continue
        try:
            Task(os.path.join(root(), name)).state()
        except TaskError as exc:
            found.append(str(exc))
    return found


def _matches(task: Task, name: str) -> bool:
    if name == task.name:
        return True
    try:
        return slug(task.settings["ad"]) == slug(name)
    except TaskError:
        return False


def find(name: Optional[str]) -> Task:
    tasks = all_tasks()
    if not tasks:
        raise TaskError("Kayıtlı görev yok.")
    if name:
        tasks = [task for task in tasks if _matches(task, name)]
        if not tasks:
            raise TaskError("Bu adda görev yok: %s" % name)
    active = [task for task in tasks if task.state()["durum"] not in CLOSED_STATES]
    if len(active) > 1:
        raise TaskError("Birden çok görev var. Adını yaz:\n" + "\n".join("  " + task.name for task in active))
    return active[0] if active else max(tasks, key=lambda task: task.state().get("queued_at", 0))


def next_queued() -> Optional[Task]:
    queued = [task for task in all_tasks() if task.state()["durum"] == "kuyrukta"]
    return min(queued, key=lambda task: task.state().get("queued_at", 0), default=None)
