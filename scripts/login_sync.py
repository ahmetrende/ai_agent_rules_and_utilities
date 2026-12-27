#!/usr/bin/env python3
"""Keep the same chats in two logins of the Claude desktop app (macOS).

The app keeps one record per session and login:
  ~/Library/Application Support/Claude/claude-code-sessions/<account>/<organization>/local_<id>.json
The record names the transcript (cliSessionId). When the records of two logins name the
same transcript, both logins show the same chat. This script copies the progress of the
login on screen to its twin in the other login.

Rules:
  - It never writes to the login on screen. The app holds those records in memory.
  - The login on screen comes from the app's main.log. When it is unknown, nothing is written.
  - A newer chat is never replaced by an older one.
  - The first version of every record it changes stays in backup/.

SSH sessions: the process of the old login survives the switch. The twin gets its process id
without the re-attach data. The app then ends that process before it starts a new one, so two
processes never write to one transcript.

usage: login_sync.py init | plan | run | restore | status
  init     write config.json: the account and the two logins that have sessions
  plan     show what the next step would do; writes nothing
  run      the service loop (launchd starts it)
  restore  bring the records in backup/ back; stop the service first
  status   show the login on screen, the pairs and the last log lines
"""
import argparse
import fcntl
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import uuid

HOME = os.path.expanduser("~/.claude/login-sync")
BASE = os.path.expanduser("~/Library/Application Support/Claude/claude-code-sessions")
LOGS = os.path.expanduser("~/Library/Logs/Claude")

POLL_S = 2
SETTLE_MS = 5000        # after a switch the app still writes the records of the old login
THROTTLE_MS = 30000     # progress in the same chat; a new chat is copied at once
DAY_MS = 24 * 3600 * 1000
LOG_LIMIT = 1024 * 1024

# The chat and its progress.
CHAT = ["cliSessionId", "sshRemoteTranscriptPath", "lastTurnEdgeAt", "completedTurns", "lastAssistantUuid",
        "lastAssistantCliSessionId", "latestUserFrameAt"]
# Where the chat runs. A field that the source lacks goes away in the twin too.
PLACE = ["cwd", "originCwd", "folderPlace", "worktreePath", "worktreeName", "branch", "sourceBranch", "sourceRepo",
         "sshConfig"]
TITLE = ["title", "titleSource", "titleSetAtMs"]
# Only in a new record.
FIRST = ["recordKind", "createdAt", "lastActivityAt", "model", "effort", "permissionMode", "chromePermissionMode"]
# These describe the last turn or an older chat of the twin.
STALE = ["postTurnSummary", "postTurnSummaryFor", "turnWrapUp", "lastTurnReport", "promptSuggestion",
         "pendingSystemReminder", "error", "errorAt", "errorCategory", "errorRows", "priorErrorMark",
         "turnOpenAt", "turnOpenFor", "cutTurnStoppedAt", "lastTurnCutShort", "contextExceededCount",
         "transcriptUnavailable", "standingAsk", "queuedSideSessionNotes", "cronMade", "cronJobsMade",
         "cronConfirmedAt"]
# These list the older chats of the twin. They go only when the chat changes.
OLD_CHATS = ["clearHistory", "priorCliSessionIds", "priorRemoteCliSessionIds", "priorCliSessionLeftAt",
             "cliSessionIdsLeftSinceAnswer", "toolSurfaceSnapshot", "promptAppendSnapshot", "planPath"]

SWITCH = re.compile(r"\[LocalSessionManager\] Org changed from \S+ to ([0-9a-f-]{36})")
LOADED = re.compile(r"\[LocalSessionManager\] Initialization succeeded .*accountId=([0-9a-f-]{36}), orgId=([0-9a-f-]{36})")


class ConfigError(Exception):
    pass


def write_json(path, value):
    """Replace a file in one step. Only the user can read it."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".login-sync-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def usable(rec, sid):
    """The record has the fields that this script relies on."""
    return (isinstance(rec, dict) and rec.get("sessionId") == sid
            and all(isinstance(rec.get(k), str) and rec[k] for k in ("cwd", "title", "permissionMode"))
            and type(rec.get("lastActivityAt")) in (int, float) and isinstance(rec.get("isArchived"), bool)
            and isinstance(rec.get("cliSessionId", ""), str))


def key(rec):
    """Sessions of the two logins with the same name on the same machine belong together."""
    ssh = rec.get("sshConfig")
    host = ssh.get("sshHost") if isinstance(ssh, dict) else None
    return unicodedata.normalize("NFC", rec["title"]).strip(), host


def side_chat(rec):
    parent = rec.get("spawnedFrom")
    return isinstance(parent, dict) and bool(parent.get("btw")) and rec.get("lineageDetached") is not True


def copy_fields(src, dst, names, drop_missing):
    for name in names:
        if name in src:
            dst[name] = src[name]
        elif drop_missing:
            dst.pop(name, None)


def new_twin(src):
    """The fields that the trial of 2026-12-28 proved to be enough. The app adds the rest."""
    rec = {"sessionId": "local_" + str(uuid.uuid4())}
    copy_fields(src, rec, FIRST + CHAT + PLACE + ["title", "titleSetAtMs", "sshRemoteProcessId"], False)
    rec.update(isArchived=False, titleSource="user", enabledMcpTools={}, remoteMcpServersConfig=[],
               alwaysAllowedReasons=[], sessionPermissionUpdates=[])
    return rec


def merged(src, dst):
    """The twin with the progress of the source, or None when the twin has a newer chat."""
    same_chat = src["cliSessionId"] == dst.get("cliSessionId")
    newer = src["lastActivityAt"] > dst["lastActivityAt"]
    if not same_chat and not newer:
        return None
    new = dict(dst)
    copy_fields(src, new, PLACE, True)
    if src["title"] != dst["title"]:
        copy_fields(src, new, TITLE, False)
    new["lastActivityAt"] = max(src["lastActivityAt"], dst["lastActivityAt"])
    progress = not same_chat or (newer and any(src.get(k) != dst.get(k) for k in ("lastAssistantUuid", "completedTurns")))
    if progress:
        copy_fields(src, new, CHAT, True)
        for name in STALE + ([] if same_chat else OLD_CHATS):
            new.pop(name, None)
    process = src.get("sshRemoteProcessId")
    if process and process != dst.get("sshRemoteProcessId"):
        new["sshRemoteProcessId"] = process
        progress = True
    if progress:
        new.pop("sshReattach", None)
    return new


def urgent(old, new):
    """Changes that must not wait: another chat, place, name or process."""
    return any(old.get(k) != new.get(k) for k in ["cliSessionId", "sshRemoteTranscriptPath", "title", "sshRemoteProcessId"] + PLACE)


class LoginLog:
    """Follow main.log and tell which login is on screen."""

    def __init__(self, folder):
        self.path = os.path.join(folder, "main.log")
        self.account = self.org = None
        self.inode, self.pos = None, 0
        older = glob.glob(os.path.join(folder, "main[0-9]*.log"))
        for path in sorted(older, key=lambda p: -int(re.sub(r"\D", "", os.path.basename(p)))):
            self.read(path, 0)

    def read(self, path, pos):
        try:
            with open(path, "rb") as f:
                f.seek(pos)
                data = f.read()
        except OSError:
            return pos
        end = data.rfind(b"\n") + 1     # the rest of a half line comes with the next read
        for line in data[:end].decode("utf-8", "replace").split("\n"):
            loaded = LOADED.search(line)
            switch = None if loaded else SWITCH.search(line)
            if loaded:
                self.account, self.org = loaded[1], loaded[2]
            elif switch:
                self.org = switch[1]
        return pos + end

    def current(self):
        try:
            st = os.stat(self.path)
        except OSError:
            return self.account, self.org
        if st.st_ino != self.inode or st.st_size < self.pos:
            self.inode, self.pos = st.st_ino, 0
        if st.st_size > self.pos:
            self.pos = self.read(self.path, self.pos)
        return self.account, self.org


class Sync:
    def __init__(self, home=HOME, base=BASE, logs=LOGS, now=None, notify=None):
        self.home, self.base = home, base
        self.now = now or (lambda: int(time.time() * 1000))
        self.notify = notify or (lambda text: None)
        try:
            with open(os.path.join(home, "config.json"), encoding="utf-8") as f:
                cfg = json.load(f)
            self.account, self.orgs, self.days = cfg["account"], list(cfg["orgs"]), float(cfg.get("days", 7))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            raise ConfigError(f"config.json cannot be used: {type(e).__name__}")
        if len(set(self.orgs)) != 2 or not self.account:
            raise ConfigError("config.json must name one account and two logins")
        self.log = LoginLog(logs)
        self.state_path = os.path.join(home, "state.json")
        self.state = {"pairs": [], "created": []}
        if os.path.exists(self.state_path):
            try:
                with open(self.state_path, encoding="utf-8") as f:
                    self.state = json.load(f)
                self.state["pairs"], self.state["created"]
            except (OSError, ValueError, KeyError, TypeError) as e:
                raise ConfigError(f"state.json cannot be used: {type(e).__name__}")
        self.cache = {}         # path -> (mtime, size, record)
        self.copied = {}        # twin id -> time of the last write
        self.said = set()
        self.last_live = None
        self.settle_until = 0

    # reading

    def path(self, org, sid):
        return os.path.join(self.base, self.account, org, sid + ".json")

    def other(self, org):
        return self.orgs[1] if org == self.orgs[0] else self.orgs[0]

    def live(self):
        account, org = self.log.current()
        return org if account == self.account and org in self.orgs else None

    def records(self, org):
        """All usable records of a login by session id. An unchanged file is not read again."""
        folder, found = os.path.join(self.base, self.account, org), {}
        for name in os.listdir(folder):
            if not (name.startswith("local_") and name.endswith(".json")):
                continue
            path, sid = os.path.join(folder, name), name[:-5]
            try:
                st = os.stat(path)
                old = self.cache.get(path)
                if not old or old[:2] != (st.st_mtime_ns, st.st_size):
                    with open(path, encoding="utf-8") as f:
                        old = (st.st_mtime_ns, st.st_size, json.load(f))
                    self.cache[path] = old
                rec = old[2]
            except (OSError, ValueError):
                self.say_once(f"{sid}: cannot be read")
                continue
            if usable(rec, sid):
                found[sid] = rec
            else:
                self.say_once(f"{sid}: unknown shape, left alone")
        return found

    def exists(self, org, sid):
        return os.path.exists(self.path(org, sid))

    # deciding

    def plan(self, live):
        """What a step would do. Reads only."""
        other = self.other(live)
        src_all, dst_all = self.records(live), self.records(other)
        pairs = {p[live]: p for p in self.state["pairs"] if live in p}
        taken = {p[other] for p in self.state["pairs"] if other in p}
        actions = []
        for sid, src in sorted(src_all.items(), key=lambda kv: -kv[1]["lastActivityAt"]):
            pair = pairs.get(sid)
            if pair:
                dst = dst_all.get(pair[other])
                if dst is not None and src.get("cliSessionId"):
                    self.follow(actions, src, dst, pair)
                continue
            if (src["isArchived"] or not src.get("cliSessionId") or src.get("recordKind") != "ccd" or side_chat(src)
                    or self.now() - src["lastActivityAt"] > self.days * DAY_MS):
                continue
            action = self.find(src, src_all, {k: v for k, v in dst_all.items() if k not in taken})
            if action["kind"] == "pair":
                self.follow(actions, src, action["dst"], None)
            else:
                actions.append(action)
        return actions

    def find(self, src, src_all, dst_all):
        """The twin of a session that has no pair yet."""
        def skip(why):
            return {"kind": "skip", "src": src, "why": why}
        same = [r for r in dst_all.values() if r.get("cliSessionId") == src["cliSessionId"]]
        if same:
            if len(same) > 1:
                return skip("more than one session with this chat")
            return skip("archived in the other login") if same[0]["isArchived"] else {"kind": "pair", "dst": same[0]}
        if sum(key(r) == key(src) and not r["isArchived"] for r in src_all.values()) > 1:
            return skip("this name is used twice here")
        named = [r for r in dst_all.values() if key(r) == key(src)]
        is_open = [r for r in named if not r["isArchived"]]
        if len(is_open) > 1:
            return skip("this name is used twice in the other login")
        if is_open:
            return {"kind": "pair", "dst": is_open[0]}
        if any(r["lastActivityAt"] > src["lastActivityAt"] for r in named):
            return skip("archived later in the other login")
        return {"kind": "create", "src": src}

    def follow(self, actions, src, dst, pair):
        action = {"kind": "update", "src": src, "dst": dst, "pair": pair}
        was_archived = pair["archived"] if pair else False
        new = merged(src, dst)
        if new is None:
            if not pair or src["isArchived"] == was_archived:
                if not (src["isArchived"] or dst["isArchived"]):
                    actions.append(dict(action, kind="wait"))
                return
            new = dict(dst)
        if src["isArchived"] != was_archived:
            new["isArchived"] = src["isArchived"]
            copy_fields(src, new, ["archiveSetAtMs"], False)
        if new == dst and pair and src["isArchived"] == was_archived:
            return
        now = self.now()
        if (pair and new["isArchived"] == dst["isArchived"] and not urgent(dst, new)
                and now - self.copied.get(dst["sessionId"], 0) < THROTTLE_MS):
            return
        actions.append(dict(action, new=new))

    # writing

    def step(self):
        """Bring the login that is not on screen up to date. Returns what was done."""
        live = self.live()
        if live is None:
            return []
        if self.last_live and live != self.last_live:
            self.settle_until = self.now() + SETTLE_MS
            self.say(f"login on screen is now {live[:8]}")
            self.tell_running_turns(self.last_live)
        self.last_live = live
        if self.now() < self.settle_until:
            return []
        done = []
        for action in self.plan(live):
            if self.live() != live:     # the user switched while this ran
                self.say("the login changed, this step stops")
                break
            self.apply(action, live)
            done.append(action)
        return done

    def apply(self, action, live):
        kind, src = action["kind"], action["src"]
        other, name = self.other(live), src["title"]
        if kind == "skip":
            self.say_once(f"{name}: not paired, {action['why']}")
        elif kind == "create":
            rec = new_twin(src)
            # The state comes first. A crash then leaves a pair without a record, never two records.
            self.state["pairs"].append({live: src["sessionId"], other: rec["sessionId"], "archived": False})
            self.state["created"].append([other, rec["sessionId"]])
            self.save_state()
            self.write(other, rec)
            self.say(f"{name}: new record in {other[:8]}")
        else:
            dst, pair = action["dst"], action["pair"]
            if not pair:
                pair = {live: src["sessionId"], other: dst["sessionId"], "archived": False}
                self.state["pairs"].append(pair)
                self.save_state()
            if kind == "wait":
                self.say_once(f"{name}: the chat in {other[:8]} is newer, it is copied when that login is on screen")
                return
            new = action["new"]
            if new != dst:
                self.backup(other, dst["sessionId"])
                if dst["isArchived"] and not new["isArchived"]:
                    self.unlist_archived(other, dst["sessionId"])
                self.write(other, new)
                if new.get("cliSessionId") != dst.get("cliSessionId") or new["isArchived"] != dst["isArchived"]:
                    self.say(f"{name}: {other[:8]} chat {str(dst.get('cliSessionId'))[:8]} -> {str(new.get('cliSessionId'))[:8]}"
                             + (f", archived {new['isArchived']}" if new["isArchived"] != dst["isArchived"] else ""))
            if pair["archived"] != src["isArchived"]:
                pair["archived"] = src["isArchived"]
                self.save_state()

    def write(self, org, rec):
        write_json(self.path(org, rec["sessionId"]), rec)
        self.copied[rec["sessionId"]] = self.now()

    def save_state(self):
        write_json(self.state_path, self.state)

    def backup(self, org, sid):
        if [org, sid] in self.state["created"]:
            return
        folder = os.path.join(self.home, "backup", org)
        target = os.path.join(folder, sid + ".json")
        if not os.path.exists(target):
            os.makedirs(folder, mode=0o700, exist_ok=True)
            shutil.copy2(self.path(org, sid), target + ".tmp")
            os.replace(target + ".tmp", target)

    def unlist_archived(self, org, sid):
        """The app keeps an index of the archived sessions and loads those later."""
        path = os.path.join(self.base, self.account, org, "archived-sessions.idx")
        try:
            with open(path, encoding="utf-8") as f:
                index = json.load(f)
            if sid in index["archived"]:
                index["archived"].remove(sid)
                write_json(path, index)
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def restore(self):
        """Bring back the first versions. Returns (restored, left because that login is on screen)."""
        account, screen = self.log.current()
        done = left = 0
        for org in self.orgs:
            saved = sorted(glob.glob(os.path.join(self.home, "backup", org, "local_*.json")))
            made = [sid for o, sid in self.state["created"] if o == org and self.exists(org, sid)]
            if org == screen or screen is None:
                left += len(saved) + len(made)
                continue
            for path in saved:
                with open(path, encoding="utf-8") as f:
                    write_json(self.path(org, os.path.basename(path)[:-5]), json.load(f))
                os.remove(path)
            removed = os.path.join(self.home, "removed", org)
            for sid in made:
                os.makedirs(removed, mode=0o700, exist_ok=True)
                shutil.move(self.path(org, sid), os.path.join(removed, sid + ".json"))
            done += len(saved) + len(made)
        if not left and os.path.exists(self.state_path):
            os.remove(self.state_path)      # a later start pairs from the beginning
        return done, left

    # telling

    def tell_running_turns(self, old):
        names = []
        try:
            records = self.records(old)
            for pair in self.state["pairs"]:
                rec = records.get(pair.get(old))
                if rec and not rec["isArchived"] and (rec.get("sshReattach") or {}).get("midTurn") is True:
                    names.append(rec["title"])
        except OSError:
            return
        if names:
            shown = ", ".join(names[:3]) + (f" ve {len(names) - 3} oturum daha" if len(names) > 3 else "")
            self.notify(f"Öteki login'de iş sürüyor: {shown}. Oturumu burada açarsan o iş kesilir.")
            self.say(f"running turns in {old[:8]}: {len(names)}")

    def say(self, text):
        path = os.path.join(self.home, "sync.log")
        try:
            if os.path.exists(path) and os.path.getsize(path) > LOG_LIMIT:
                os.replace(path, path + ".1")
            with open(path, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")
        except OSError:
            pass

    def say_once(self, text):
        if text not in self.said:
            self.said.add(text)
            self.say(text)


def make_config(base=BASE):
    """The account and the two logins that have sessions."""
    found = {}
    for path in glob.glob(os.path.join(base, "*", "*", "local_*.json")):
        org = os.path.dirname(path)
        found.setdefault(os.path.basename(os.path.dirname(org)), set()).add(os.path.basename(org))
    if len(found) != 1 or len(next(iter(found.values()))) != 2:
        raise ConfigError("expected one account with two logins that have sessions; write config.json by hand")
    account, orgs = next(iter(found.items()))
    return {"account": account, "orgs": sorted(orgs), "days": 7}


def mac_notification(text):
    script = 'on run argv\ndisplay notification (item 1 of argv) with title "Claude login eşleme"\nend run'
    try:
        subprocess.run(["osascript", "-e", script, text], timeout=10, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        pass


def show_plan(sync, out=sys.stdout):
    live = sync.live()
    if live is None:
        print("Ekrandaki login ayardaki iki login'den biri değil. Hiçbir şey yazılmaz.", file=out)
        return
    print(f"Ekrandaki login: {live[:8]}. Yazılacak login: {sync.other(live)[:8]}. Bu komut hiçbir şey yazmaz.", file=out)
    heads = {"update": "Var olan kayıt bu sohbeti alır", "create": "Yeni kayıt açılır",
             "wait": "Öteki login'deki sohbet daha yeni, o login ekrana gelince alınır", "skip": "Eşlenmez"}
    actions = sync.plan(live)
    for kind, head in heads.items():
        rows = [a for a in actions if a["kind"] == kind]
        if rows:
            print(f"\n{head} ({len(rows)}):", file=out)
        for a in rows:
            when = time.strftime("%d.%m %H:%M", time.localtime(a["src"]["lastActivityAt"] / 1000))
            old = time.strftime("  (oradaki: %d.%m %H:%M)", time.localtime(a["dst"]["lastActivityAt"] / 1000)) if "dst" in a else ""
            why = f"  ({a['why']})" if "why" in a else ""
            print(f"  {when}  {a['src']['title']}{old}{why}", file=out)
    print(f"\nToplam: {len(actions)}", file=out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Keep the same chats in two logins of the Claude desktop app.")
    ap.add_argument("command", choices=["init", "plan", "run", "restore", "status"])
    ap.add_argument("--home", default=HOME)
    ap.add_argument("--base", default=BASE)
    ap.add_argument("--logs", default=LOGS)
    a = ap.parse_args(argv)
    try:
        if a.command == "init":
            path = os.path.join(a.home, "config.json")
            if os.path.exists(path):
                print(f"kept: {path}")
                return 0
            cfg = make_config(a.base)
            os.makedirs(a.home, mode=0o700, exist_ok=True)
            write_json(path, cfg)
            print(f"written: {path}")
            return 0
        sync = Sync(a.home, a.base, a.logs, notify=mac_notification)
    except ConfigError as e:
        print(f"HATA: {e}", file=sys.stderr)
        return 1
    if a.command == "plan":
        show_plan(sync)
        return 0
    if a.command == "status":
        live = sync.live()
        print(f"login on screen: {live[:8] if live else 'not one of the two logins'}")
        print(f"pairs: {len(sync.state['pairs'])}, records made: {len(sync.state['created'])}")
        try:
            with open(os.path.join(a.home, "sync.log"), encoding="utf-8") as f:
                print("".join(f.readlines()[-10:]), end="")
        except OSError:
            print("no log yet")
        return 0
    lock = open(os.path.join(a.home, "lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("HATA: login_sync.py is running already", file=sys.stderr)
        return 1
    if a.command == "restore":
        done, left = sync.restore()
        print(f"restored: {done}, left because that login is on screen: {left}")
        return 0
    sync.say(f"started, pid {os.getpid()}")
    while True:
        try:
            sync.step()
        except OSError as e:
            sync.say_once(f"step failed: {type(e).__name__} {e.errno}")
        time.sleep(POLL_S)


if __name__ == "__main__":
    sys.exit(main())
