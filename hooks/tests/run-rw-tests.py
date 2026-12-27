#!/usr/bin/env python3
"""Tests for rule-watch.py.

Usage: run-rw-tests.py <hooks dir> <label>

rule-watch.py and rule_check.py are copied from <hooks dir> into a temporary directory and
run there, with HOME and CLAUDE_CONFIG_DIR in a temporary home. The real state directory is
never written. The last line is "<label>: <n> pass, <m> fail". Exit 0 when nothing fails.
Works with Python 3.9 and newer.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

PASS = 0
FAIL = 0
RULE = "━" * 30


def report(ok, name, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
    else:
        FAIL += 1
        print("FAIL {} {}".format(name, detail))


class Env:
    def __init__(self, src):
        self.root = tempfile.mkdtemp(prefix="rw-test-")
        self.hooks = os.path.join(self.root, "hooks")
        os.makedirs(self.hooks)
        for name in ("rule-watch.py", "rule_check.py"):
            shutil.copy2(os.path.join(src, name), os.path.join(self.hooks, name))
        self.script = os.path.join(self.hooks, "rule-watch.py")
        self.home = os.path.join(self.root, "home")
        self.cfg = os.path.join(self.home, ".claude")
        os.makedirs(self.cfg)
        self.state = os.path.join(self.hooks, "state")

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def run(self, payload=None, raw=None, args=(), extra_env=None, direct=False):
        env = dict(os.environ)
        env["HOME"] = self.home
        env["CLAUDE_CONFIG_DIR"] = self.cfg
        env.pop("RULE_WATCH_MAX_LOG_BYTES", None)
        env.pop("UZUN_GOREV", None)
        if extra_env:
            env.update(extra_env)
        stdin = raw if raw is not None else json.dumps(payload or {})
        argv = ([self.script] if direct else [sys.executable, self.script]) + list(args)
        proc = subprocess.run(argv, input=stdin, capture_output=True, text=True, env=env, timeout=30)
        return proc.returncode, proc.stdout, proc.stderr

    def event(self, name, session="s1", **fields):
        payload = {"hook_event_name": name, "session_id": session}
        payload.update(fields)
        return self.run(payload)

    def lines(self, name):
        path = os.path.join(self.state, name)
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]


def note_of(stdout):
    """Return the additionalContext of a UserPromptSubmit answer, "" for empty output, None when bad."""
    if not stdout.strip():
        return ""
    try:
        out = json.loads(stdout)["hookSpecificOutput"]
    except (ValueError, KeyError, TypeError):
        return None
    if out.get("hookEventName") != "UserPromptSubmit":
        return None
    return out.get("additionalContext")


def short_answer(body="Sonuç cümlesi."):
    return "\n".join([RULE, body, "", "Senden: bir şey beklenmiyor."])


def test_rule_change(src):
    env = Env(src)
    try:
        rules = os.path.join(env.home, "rules")
        env.write(os.path.join(env.cfg, "CLAUDE.md"), "@~/rules/AGENTS.md\n")
        env.write(os.path.join(rules, "AGENTS.md"), "# Rules\n\n- Speak Turkish.\n\n@local/ben.md\n")
        env.write(os.path.join(rules, "local", "ben.md"), "- I am a DBA.\n")
        project = os.path.join(env.root, "project")
        env.write(os.path.join(project, "CLAUDE.md"), "Project rule one.\n")

        rc, out, err = env.event("SessionStart", cwd=project, source="startup")
        report(rc == 0 and out == "", "start: exit 0, no output", (rc, out, err))
        snap = os.path.join(env.state, "rule-watch", "s1.json")
        report(os.path.isfile(snap), "start: snapshot written")
        with open(snap, encoding="utf-8") as handle:
            files = json.load(handle)["files"]
        report(len(files) == 4, "start: 4 files (user CLAUDE.md, AGENTS.md, nested import, project)", sorted(files))
        report(oct(os.stat(snap).st_mode & 0o777) == "0o600", "start: snapshot mode 600")

        rc, out, _ = env.event("UserPromptSubmit", cwd=project, prompt="hi")
        report(rc == 0 and out == "", "prompt without change: no output", out)

        env.write(os.path.join(rules, "AGENTS.md"), "# Rules\n\n- Speak Turkish.\n- Write times in TR.\n\n@local/ben.md\n")
        rc, out, _ = env.event("UserPromptSubmit", cwd=project, prompt="hi")
        note = note_of(out)
        report(rc == 0 and bool(note), "changed import: note sent", out)
        report(note and "+- Write times in TR." in note, "changed import: diff has the new line", note)
        report(note and "~/rules/AGENTS.md" in note, "changed import: path in ~ form", note)
        report(note and "Rule files changed" in note, "changed import: note head", note)
        report(note and "ben.md" not in note, "changed import: unchanged files not in the note", note)

        rc, out, _ = env.event("UserPromptSubmit", cwd=project, prompt="hi")
        report(out == "", "same change: sent only once", out)

        env.write(os.path.join(rules, "local", "ben.md"), "- I am a DBA and a developer.\n")
        rc, out, _ = env.event("UserPromptSubmit", cwd=project, prompt="hi")
        note = note_of(out) or ""
        report("+- I am a DBA and a developer." in note and "--- " in note, "nested import change noted", note)

        env.write(os.path.join(project, "CLAUDE.md"), "Project rule two.\n")
        rc, out, _ = env.event("UserPromptSubmit", cwd=project, prompt="hi")
        note = note_of(out) or ""
        report("-Project rule one." in note and "+Project rule two." in note, "project CLAUDE.md change noted", note)

        sub = os.path.join(project, "sub")
        os.makedirs(sub)
        env.write(os.path.join(project, "CLAUDE.md"), "Project rule three.\n")
        rc, out, _ = env.event("UserPromptSubmit", cwd=sub, prompt="hi")
        report("+Project rule three." in (note_of(out) or ""), "parent directory CLAUDE.md is read", out)

        env.write(os.path.join(rules, "AGENTS.md"), "# Rules\n\n@local/ben.md\n@local/new.md\n")
        env.write(os.path.join(rules, "local", "new.md"), "- New file.\n")
        rc, out, _ = env.event("UserPromptSubmit", cwd=sub, prompt="hi")
        note = note_of(out) or ""
        report("(new file)" in note and "+- New file." in note, "new imported file shown as new", note)

        os.unlink(os.path.join(rules, "local", "new.md"))
        rc, out, _ = env.event("UserPromptSubmit", cwd=sub, prompt="hi")
        note = note_of(out) or ""
        report("(removed)" in note and "-- New file." in note, "removed file shown as removed", note)

        profile = os.path.join(rules, "generated", "term_profile.md")
        env.write(profile, "Kaynak: 1 mesaj.\n")
        env.write(os.path.join(rules, "AGENTS.md"), "# Rules\n\n@local/ben.md\n@generated/term_profile.md\n")
        env.event("UserPromptSubmit", cwd=sub, prompt="hi")
        env.write(profile, "Kaynak: 2 mesaj.\n")
        rc, out, _ = env.event("UserPromptSubmit", cwd=sub, prompt="hi")
        report(rc == 0 and out == "", "term_profile.md change gives no note", out)
        env.write(profile, "Kaynak: 3 mesaj.\n")
        env.write(os.path.join(rules, "local", "ben.md"), "- I am a DBA.\n")
        rc, out, _ = env.event("UserPromptSubmit", cwd=sub, prompt="hi")
        note = note_of(out) or ""
        report("+- I am a DBA." in note and "term_profile" not in note,
               "with another change only the other file is noted", note)
    finally:
        env.close()


def test_imports(src):
    env = Env(src)
    try:
        env.write(os.path.join(env.cfg, "CLAUDE.md"), "\n".join([
            "@a.md", "```", "@fenced.md", "```", "Inline `@inline.md` code.", "mail me: user@b.md",
            "@missing.md", "See @c.md, then go.", ""]))
        env.write(os.path.join(env.cfg, "a.md"), "@b.md\n")
        env.write(os.path.join(env.cfg, "b.md"), "@a.md\n")  # a loop
        for name in ("fenced.md", "inline.md", "c.md"):
            env.write(os.path.join(env.cfg, name), name + "\n")
        env.write(os.path.join(env.home, "b.md"), "email target\n")
        rc, out, _ = env.event("SessionStart", cwd=env.root)
        with open(os.path.join(env.state, "rule-watch", "s1.json"), encoding="utf-8") as handle:
            names = sorted(os.path.basename(p) for p in json.load(handle)["files"])
        report(rc == 0, "imports: exit 0 with a loop")
        report(names == ["CLAUDE.md", "a.md", "b.md", "c.md"], "imports: fenced, inline code, email and missing skipped", names)

        chain = os.path.join(env.root, "chain")
        env.write(os.path.join(env.cfg, "CLAUDE.md"), "@%s/f0.md\n" % chain)
        for level in range(8):
            env.write(os.path.join(chain, "f%d.md" % level), "@f%d.md\n" % (level + 1))
        env.event("SessionStart", session="s2", cwd=env.root)
        with open(os.path.join(env.state, "rule-watch", "s2.json"), encoding="utf-8") as handle:
            names = sorted(os.path.basename(p) for p in json.load(handle)["files"])
        report(names == ["CLAUDE.md", "f0.md", "f1.md", "f2.md", "f3.md", "f4.md"], "imports: at most 5 levels", names)
    finally:
        env.close()


def test_edges(src):
    env = Env(src)
    try:
        env.write(os.path.join(env.cfg, "CLAUDE.md"), "rule one\n")
        rc, out, _ = env.event("UserPromptSubmit", session="late", cwd=env.root, prompt="hi")
        report(rc == 0 and out == "", "no snapshot: no note", out)
        report(os.path.isfile(os.path.join(env.state, "rule-watch", "late.json")), "no snapshot: one is saved")
        env.write(os.path.join(env.cfg, "CLAUDE.md"), "rule two\n")
        rc, out, _ = env.event("UserPromptSubmit", session="late", cwd=env.root, prompt="hi")
        report("+rule two" in (note_of(out) or ""), "no snapshot: the next change is noted", out)

        rc, out, _ = env.event("SessionStart", session="../evil", cwd=env.root)
        report(rc == 0 and out == "" and not os.path.exists(os.path.join(env.state, "evil.json")),
               "bad session id: ignored")
        rc, out, _ = env.run(raw="not json")
        report(rc == 0 and out == "", "bad stdin: exit 0, no output", (rc, out))
        rc, out, _ = env.run(raw="[1, 2]")
        report(rc == 0 and out == "", "stdin not an object: exit 0")
        rc, out, _ = env.event("Notification", cwd=env.root)
        report(rc == 0 and out == "", "other event: ignored")

        big = "\n".join("line %d of a long rule file" % i for i in range(3000))
        env.write(os.path.join(env.cfg, "CLAUDE.md"), big + "\n")
        env.event("SessionStart", session="big", cwd=env.root)
        env.write(os.path.join(env.cfg, "CLAUDE.md"), big.replace("line", "row") + "\n")
        rc, out, _ = env.event("UserPromptSubmit", session="big", cwd=env.root, prompt="hi")
        note = note_of(out) or ""
        report(0 < len(note) <= 8200, "big diff: note is capped", len(note))
        report("[diff cut here: read ~/.claude/CLAUDE.md for the full text]" in note, "big diff: says where to read", note[-200:])

        old = os.path.join(env.state, "rule-watch", "old.json")
        with open(old, "w") as handle:
            handle.write("{}")
        past = time.time() - 15 * 86400
        os.utime(old, (past, past))
        env.event("SessionStart", session="fresh", cwd=env.root)
        report(not os.path.exists(old), "start: snapshots older than 14 days removed")
        report(os.path.exists(os.path.join(env.state, "rule-watch", "late.json")), "start: newer snapshots kept")

        os.chmod(os.path.join(env.state, "rule-watch"), 0o500)
        env.write(os.path.join(env.cfg, "CLAUDE.md"), "rule three\n")
        rc, out, _ = env.event("UserPromptSubmit", session="late", cwd=env.root, prompt="hi")
        os.chmod(os.path.join(env.state, "rule-watch"), 0o700)
        report(rc == 0, "unwritable state: exit 0")
        report(os.path.isfile(os.path.join(env.state, "rule-watch.log")), "unwritable state: error logged")
    finally:
        env.close()


def test_skill_log(src):
    env = Env(src)
    try:
        rc, out, _ = env.event("PreToolUse", tool_name="Skill", tool_input={"skill": "humanizer-tr", "args": "x"})
        report(rc == 0 and out == "", "skill: exit 0, no output (never blocks)", (rc, out))
        env.event("PreToolUse", session="s2", tool_name="Skill", tool_input={"skill": "sade-teknik-turkce"},
                  agent_id="a1", agent_type="coder")
        env.event("PreToolUse", tool_name="Bash", tool_input={"command": "ls"})
        env.event("PreToolUse", tool_name="Skill", tool_input={"skill": ""})
        env.event("PreToolUse", tool_name="Skill", tool_input="humanizer")
        lines = env.lines("skill-usage.jsonl")
        report(len(lines) == 2, "skill: only Skill calls with a name logged", lines)
        report(lines and lines[0]["skill"] == "humanizer-tr" and lines[0]["subagent"] is False
               and lines[0]["session"] == "s1", "skill: fields of a main-thread call", lines)
        report(len(lines) > 1 and lines[1]["subagent"] is True, "skill: subagent call marked", lines)
        report(lines and "args" not in lines[0] and isinstance(lines[0]["ts"], int), "skill: no args stored, ts int")
        mode = oct(os.stat(os.path.join(env.state, "skill-usage.jsonl")).st_mode & 0o777)
        report(mode == "0o600", "skill: log mode 600", mode)
    finally:
        env.close()


def test_reply_log(src):
    env = Env(src)
    try:
        rc, out, _ = env.event("Stop", last_assistant_message=short_answer(), stop_hook_active=False)
        report(rc == 0 and out == "", "stop: a good answer, exit 0, no output", (rc, out))
        env.event("Stop", last_assistant_message="Bitti, testler geçti.")
        interim = "Testler çalışıyor.\n\n```\n⏳ Arka planda devam ediyor.\n```"
        env.event("Stop", last_assistant_message=interim)
        detailed = "\n".join([RULE, "Sonuç.", "", "## Neden", "Açıklama.", "", "Senden: bir şey beklenmiyor."])
        env.event("Stop", last_assistant_message=detailed)
        env.event("Stop", last_assistant_message="   ")
        env.event("Stop")
        template = "\n".join([RULE, "Şablon aşağıda.", "", "```", "## Başlık", "```", "", "Senden: bir şey beklenmiyor."])
        env.event("Stop", last_assistant_message=template)
        lines = env.lines("reply-format.jsonl")
        report(len(lines) == 5, "stop: empty or missing text not logged", len(lines))
        report(lines and lines[0]["kind"] == "short" and lines[0]["problems"] == [] and lines[0]["lines"] == 3,
               "stop: good short answer has no problems", lines[:1])
        report(len(lines) > 1 and "the first line is not the rule line" in lines[1]["problems"]
               and "no \"Senden:\" line" in lines[1]["problems"], "stop: bad answer problems logged", lines[1:2])
        report(len(lines) > 2 and lines[2]["kind"] == "interim" and lines[2]["problems"] == [],
               "stop: interim status detected and passes", lines[2:3])
        report(len(lines) > 3 and lines[3]["kind"] == "detailed" and lines[3]["problems"] == [],
               "stop: detailed answer detected and passes", lines[3:4])
        report(len(lines) > 4 and lines[4]["kind"] == "short" and lines[4]["problems"] == [],
               "stop: a heading inside a code block does not make an answer detailed", lines[4:5])
        report(all("text" not in line and "message" not in line for line in lines), "stop: answer text not stored")

        os.unlink(os.path.join(env.hooks, "rule_check.py"))
        rc, out, _ = env.event("Stop", last_assistant_message=short_answer())
        report(rc == 0 and out == "", "stop: missing rule_check.py, exit 0")
        report(os.path.isfile(os.path.join(env.state, "rule-watch.log")), "stop: missing rule_check.py logged")
    finally:
        env.close()


def long_answer(count, tail=""):
    """A short-format answer with count lines between the rule line and "Senden:"."""
    body = ["🎯 Sonuç cümlesi."] + ["Satır %d." % number for number in range(2, count + 1)]
    return "\n".join([RULE] + body + ["", "Senden: bir şey beklenmiyor."]) + tail


def reason_of(stdout):
    """Return the reason of a Stop answer with decision "block", "" for empty output, None when bad."""
    if not stdout.strip():
        return ""
    try:
        out = json.loads(stdout)
    except ValueError:
        return None
    return out.get("reason") if out.get("decision") == "block" else None


def test_send_back(src):
    env = Env(src)
    try:
        def stop(text, session="s1", active=False):
            rc, out, _ = env.event("Stop", session=session, last_assistant_message=text, stop_hook_active=active)
            return reason_of(out) if rc == 0 else None

        reason = stop(long_answer(11))
        report(reason and "11 lines" in reason and "CLEAR" in reason, "send back: 11 lines, the reason has the count", reason)
        report(env.lines("reply-format.jsonl")[-1].get("sent_back") is True, "send back: logged as sent_back")
        report(stop(long_answer(11), active=True) == "", "send back: at most once in a turn")
        last = env.lines("reply-format.jsonl")[-1]
        report(last.get("again") is True and "sent_back" not in last, "send back: the next answer is logged as again", last)
        report(stop(long_answer(10)) == "", "send back: 10 lines stay")
        report("sent_back" not in env.lines("reply-format.jsonl")[-1], "send back: a kept answer has no sent_back")
        clear = "\n\nCLEAR · ~350K tokens · iş bitti · handoff 14:32 · /p/x-handoff.md"
        report(stop(long_answer(11, clear)), "send back: a CLEAR line at the end changes nothing")

        block = "\n".join([RULE, "Script aşağıda.", "", "```"] + ["line"] * 40 + ["```", "", "Senden: bir şey beklenmiyor."])
        report(stop(block) == "", "send back: lines in a code block do not count")
        report(stop(long_answer(11).replace("Satır 3.", "## Neden")) == "", "send back: a detailed answer stays")
        report(stop("\n".join(["Satır."] * 20)) == "", "send back: an answer without the rule line stays")
        report(stop("Handoff yüklendi: x-handoff.md (0 dk önce yazılmış)\n" + long_answer(15)) == "",
               "send back: the first answer after a handoff stays")

        for prompt in ("detay ver", "Bunu açıkla", "AÇIKLA", "adım adım anlat", "DETAYLI yaz"):
            env.event("UserPromptSubmit", session="d1", cwd=env.root, prompt=prompt)
            report(stop(long_answer(20), session="d1") == "", "send back: the user asked for details: %s" % prompt)
        report(stop(long_answer(20)), "send back: details in one session do not count for another")
        env.event("UserPromptSubmit", session="d1", cwd=env.root, prompt="devam")
        report(stop(long_answer(20), session="d1"), "send back: the next prompt ends the request for details")

        env.event("UserPromptSubmit", session="d2", cwd=env.root, prompt="detay")
        marks = [name for name in os.listdir(os.path.join(env.state, "rule-watch")) if name.startswith("d2.")]
        for name in marks:
            os.utime(os.path.join(env.state, "rule-watch", name), (1, 1))
        env.event("SessionStart", session="s9", cwd=env.root)
        left = [name for name in os.listdir(os.path.join(env.state, "rule-watch")) if name.startswith("d2.")]
        report(len(marks) == 2 and not left, "send back: old marks are removed", (marks, left))

        rc, out, _ = env.run(raw="", args=["--report"])
        report("sent back: 4, too long again: 1" in out, "report: sent back count", out)
    finally:
        env.close()


def test_trim_and_report(src):
    env = Env(src)
    try:
        for number in range(60):
            env.run({"hook_event_name": "PreToolUse", "session_id": "s1", "tool_name": "Skill",
                     "tool_input": {"skill": "skill-%02d" % number}}, extra_env={"RULE_WATCH_MAX_LOG_BYTES": "2048"})
        lines = env.lines("skill-usage.jsonl")
        size = os.path.getsize(os.path.join(env.state, "skill-usage.jsonl"))
        report(size <= 2048 and lines and lines[-1]["skill"] == "skill-59", "trim: log stays under the limit, newest kept",
               (size, lines[-1:]))
        report(len(lines) < 60 and lines[0]["skill"] != "skill-00", "trim: oldest lines dropped", len(lines))

        env2 = Env(src)
        try:
            for skill in ("humanizer-tr", "humanizer-tr", "sade-teknik-turkce"):
                env2.event("PreToolUse", tool_name="Skill", tool_input={"skill": skill})
            env2.event("PreToolUse", tool_name="Skill", tool_input={"skill": "humanizer-tr"}, agent_id="a")
            env2.event("Stop", last_assistant_message=short_answer())
            env2.event("Stop", last_assistant_message="Bitti.")
            env2.event("Stop", last_assistant_message="Bitti, ikinci kez.")
            old = {"ts": int(time.time()) - 30 * 86400, "session": "s", "kind": "short", "lines": 1,
                   "problems": ["old problem"]}
            with open(os.path.join(env2.state, "reply-format.jsonl"), "a", encoding="utf-8") as handle:
                handle.write(json.dumps(old) + "\nnot json\n")
            rc, out, err = env2.run(raw="", args=["--report"])
            report(rc == 0, "report: exit 0", (rc, err))
            report("Answer format, last 7 days: 3 answers" in out, "report: answer count (old and bad lines skipped)", out)
            report("with a problem: 2 (67%)" in out, "report: problem share", out)
            report("   2  no \"Senden:\" line" in out, "report: problem types counted per answer", out)
            report("old problem" not in out, "report: old records skipped", out)
            report("   3  humanizer-tr (1 in subagents)" in out and "   1  sade-teknik-turkce" in out,
                   "report: skill counts", out)
            rc, out, _ = env2.run(raw="", args=["--report", "1"])
            report(rc == 0 and "last 1 days" in out, "report: DAYS argument", out)
            rc, _, _ = env2.run(raw="", args=["--report", "x"])
            report(rc == 2, "report: bad DAYS exits 2")
        finally:
            env2.close()
    finally:
        env.close()


def test_direct(src):
    env = Env(src)
    try:
        env.write(os.path.join(env.cfg, "CLAUDE.md"), "rule\n")
        rc, out, err = env.run({"hook_event_name": "SessionStart", "session_id": "d1", "cwd": env.root}, direct=True)
        report(rc == 0 and os.path.isfile(os.path.join(env.state, "rule-watch", "d1.json")),
               "shebang start works", (rc, err))
        report(os.access(env.script, os.X_OK), "script is executable")
    finally:
        env.close()


def test_long_task_section(src):
    """A section of the long-task CLI (UZUN_GOREV=1) leaves no trace. Its answers go to nobody."""
    env = Env(src)
    try:
        env.write(os.path.join(env.cfg, "CLAUDE.md"), "rule\n")
        events = [{"hook_event_name": "SessionStart", "cwd": env.root},
                  {"hook_event_name": "Stop", "last_assistant_message": "no rule line", "permission_mode": "auto"}]
        for value, want in (("1", False), ("0", True)):
            for event in events:
                rc, out, err = env.run(dict(event, session_id="u1"), extra_env={"UZUN_GOREV": value})
                report(rc == 0 and not out and not err, "UZUN_GOREV=%s %s: silent" % (value, event["hook_event_name"]),
                       (rc, out, err))
            report(bool(env.lines("reply-format.jsonl")) == want, "UZUN_GOREV=%s: answer logged is %s" % (value, want))
            report(os.path.exists(os.path.join(env.state, "rule-watch", "u1.json")) == want,
                   "UZUN_GOREV=%s: rule state written is %s" % (value, want))
    finally:
        env.close()


def main():
    if len(sys.argv) != 3:
        print("usage: run-rw-tests.py <hooks dir> <label>", file=sys.stderr)
        return 2
    src, label = sys.argv[1], sys.argv[2]
    for test in (test_rule_change, test_imports, test_edges, test_skill_log, test_reply_log,
                 test_send_back, test_trim_and_report, test_direct, test_long_task_section):
        try:
            test(src)
        except Exception as error:  # Count a crash as one failure and go on.
            report(False, test.__name__, "crashed: %s: %s" % (type(error).__name__, error))
    print("{}: {} pass, {} fail".format(label, PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
