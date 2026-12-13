#!/usr/bin/env python3
"""Run the Codex lifecycle hooks."""

import argparse
import importlib.util
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import handoff
from common import ROOT, codex_home, data_dir, json_bytes, lock, read_json, write_file
from transcript import SESSION_ID, latest_tokens, local_transcript, metadata
from usage import LimitPolicy, account_sample, warning


NOTE_REQUEST = (
    "Güncel hedefi, biten işi, doğrulamayı, açık kararları ve sıradaki adımı yaz. "
    "Cevabın sonunda <codex-handoff> ile başlayan bir READ FIRST notu ver. "
    "Notu </codex-handoff> ile kapat. Gizli değerleri yazma."
)
QUESTION = re.compile(r"(?:.*__)?(?:request_user_input(?:_async)?|ask_user_question)", re.I)


def response(event, context="", message=""):
    result = {}
    if message:
        result["systemMessage"] = message
    if context:
        result["hookSpecificOutput"] = {"hookEventName": event, "additionalContext": context}
    return result


def deny(reason):
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason,
    }}


def secret_guard(event):
    spec = importlib.util.spec_from_file_location("secret_guard_codex", ROOT / "hooks/secret-guard-codex.py")
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    tool = str(event.get("tool_name", ""))
    value = event.get("tool_input") or {}
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            value = {"command": value}
    if not isinstance(value, dict):
        return None
    shell = adapter.command_of(value)
    cwd = str(event.get("cwd") or "") or None
    if shell:
        rule = adapter.sg.check_bash(shell)
        kind, arguments = "Bash", {"command": shell}
    else:
        kind, arguments = "Read", value
        rule = adapter.sg.check_path_tool(kind, value)
    if rule:
        adapter.sg.log(f"codex:{tool}", rule)
        return deny(adapter.sg.deny_reason(rule, adapter.sg.safe_user_command(kind, arguments, cwd)))
    return None


def schedule_profile(home):
    config = read_json(data_dir(home) / "settings.json", {})
    if config.get("personal_dir"):
        subprocess.Popen(
            [sys.executable, "-EsB", str(ROOT / "codex/install.py"), "--refresh",
             "--codex-home", str(home), "--personal-dir", config["personal_dir"]],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )


def handoff_message(note):
    return handoff.prompt(note) if note else ""


def context_pressure(usage, state):
    window = usage.get("model_context_window")
    last = usage.get("last_token_usage")
    tokens = last.get("total_tokens", last.get("input_tokens")) if isinstance(last, dict) else None
    if not isinstance(window, int) or not isinstance(tokens, int) or window <= 0 or tokens <= 0:
        return False
    threshold = min(300000, int(window * 0.6))
    if tokens < threshold:
        state.pop("context", None)
        return False
    step = (tokens - threshold) // 10000
    if step <= state.get("context", -1):
        return False
    state["context"] = step
    return True


def handle_turn(home, event, kind, state, windows, usage, policy):
    turn = str(event.get("turn_id") or "")
    message = str(event.get("prompt") or "")
    session_ids = policy.config["ONLY_SESSIONS"].split()
    if session_ids and event["session_id"] not in session_ids:
        windows = []
    if state.get("turn") != turn:
        state.pop("pending", None)
        state.pop("requested", None)
        state["turn"] = turn
    if not turn:
        return {}

    seen = set(state.get("seen", []))
    override = policy.config["OVERRIDE_WORD"]
    if kind == "UserPromptSubmit" and override and override in message:
        seen.update(window["key"] for window in windows)
        state.pop("pending", None)
    if kind == "UserPromptSubmit" and message.strip().casefold() in ("#limit-dur", "evet", "dur"):
        if state.pop("asked", False):
            state["pending"] = {"kind": "stop", "directive": "Devir istendi. Bu turda işe ara ver."}
    elif kind == "UserPromptSubmit":
        state.pop("asked", None)

    pending = state.get("pending")
    new_window = next((window for window in windows if window["key"] not in seen), None)
    activated = False
    if new_window and (not pending or (pending["kind"] == "ask" and new_window["kind"] == "stop")):
        title = warning(new_window)
        note = handoff.checkpoint(home, event, "kullanım limiti")
        if new_window["kind"] == "ask":
            directive = (
                f"{title}\nSoru kartı varsa sor. Haftalık limit için şimdi devir yapıp duralım mı? "
                "Kullanıcı #limit-dur veya #limit-devam yazabilir. Cevap gelene kadar işi beklet.\n"
            )
        else:
            directive = f"{title}\nİşe bu turda ara ver. Kullanıcı yeni mesaj gönderince devam et.\n"
        pending = {"kind": new_window["kind"], "directive": directive + handoff_message(note) + "\n" + NOTE_REQUEST}
        state["pending"] = pending
        seen.update((new_window["key"], new_window["firstKey"]))
        if new_window["kind"] == "ask":
            state["asked"] = True
        activated = True
    if len(seen) > 24:
        seen = set(sorted(seen, key=lambda key: int(key.split(":")[1]))[-24:])
    state["seen"] = sorted(seen)

    if kind == "UserPromptSubmit" and message.lstrip().startswith("[oturum:toplu-devir]"):
        note = handoff.checkpoint(home, event, "toplu devir isteği")
        if note:
            state["requested"] = True
        return response(kind, f"Bu turda {handoff_message(note)}\n{NOTE_REQUEST}")

    if kind == "PreToolUse" and pending:
        if pending["kind"] != "ask" or not QUESTION.fullmatch(str(event.get("tool_name") or "")):
            return deny(pending["directive"])
        return {}

    if kind == "Stop":
        summary = handoff.HANDOFF_TEXT.search(str(event.get("last_assistant_message") or ""))
        if summary:
            handoff.save(home, event, "agent özeti", summary[1])
            state.pop("requested", None)
        if activated and not event.get("stop_hook_active"):
            return {"decision": "block", "reason": pending["directive"]}
        if windows:
            note = handoff.save(home, event, "kullanım limiti")
            return response(kind, message=warning(windows[0]) + "\n" + handoff_message(note))
        return {}

    if pending and kind in ("UserPromptSubmit", "PostToolUse"):
        if activated or kind == "UserPromptSubmit":
            return response(kind, pending["directive"])

    if kind in ("UserPromptSubmit", "PostToolUse") and context_pressure(usage, state):
        note = handoff.checkpoint(home, event, "bağlam eşiği")
        if note:
            return response(kind, f"Bağlam eşiği aşıldı. Devir notu {note}.\n{NOTE_REQUEST}")
    return {}


def dispatch(home, event):
    kind = event.get("hook_event_name")
    if kind == "PreToolUse":
        blocked = secret_guard(event)
        if blocked:
            return blocked
    if kind == "SessionStart":
        if event.get("source") in ("startup", "resume"):
            schedule_profile(home)
        if event.get("source") in ("resume", "clear", "fork", "compact"):
            note = handoff.load(home, event)
            if note:
                return response(kind, f"Devir notu: {note}. Yeni isteği uygulamadan önce güncelliğini kontrol et.")
        return {}
    if kind in ("PreCompact", "Interrupt", "SessionEnd"):
        reason = {"PreCompact": "bağlam sıkıştırma", "Interrupt": "iş durduruldu", "SessionEnd": "oturum sonu"}[kind]
        note = handoff.checkpoint(home, event, reason)
        if note:
            return {"systemMessage": f"Devir notu kaydedildi. {note}"}
        return {}
    if kind not in ("UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop"):
        return {}
    session = event.get("session_id")
    if not isinstance(session, str) or not SESSION_ID.fullmatch(session):
        return {}
    path = data_dir(home) / "sessions" / (session + ".json")
    transcript = local_transcript(home, event.get("transcript_path"))
    usage, limits, observed = latest_tokens(transcript)
    policy = LimitPolicy(data_dir(home) / "usage-limit.conf")
    now = int(time.time())
    account = metadata(transcript).get("creator_account_id") if transcript else None
    if account:
        limits = account_sample(home, account, limits, observed, now, policy, kind == "UserPromptSubmit")
    windows = policy.windows(limits, now)
    if not path.exists() and not windows and not usage and not str(event.get("prompt") or "").startswith("[oturum:toplu-devir]"):
        return {}
    with lock(path.with_suffix(".lock")):
        state = read_json(path, {})
        output = handle_turn(home, event, kind, state, windows, usage, policy)
        write_file(path, json_bytes(state))
        return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex-home", type=Path, default=codex_home())
    args = parser.parse_args()
    event = {}
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            raise ValueError("Girdi JSON object olmalı.")
        event = payload
        output = dispatch(args.codex_home.resolve(), event)
    except (OSError, ValueError, TypeError, RecursionError, RuntimeError) as error:
        print(f"Codex hook hatası: {type(error).__name__}", file=sys.stderr)
        output = deny("Secret Guard çağrıyı denetleyemedi.") if event.get("hook_event_name") == "PreToolUse" else {}
    if output:
        print(json.dumps(output, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
