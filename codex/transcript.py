"""Translate Codex rollout records for the shared search and handoff code."""

import json
import re
from datetime import datetime
from pathlib import Path


SESSION_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
ROLLOUT_ID = re.compile(r"([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\.jsonl$", re.I)


def objects(lines):
    for line in lines:
        try:
            row = json.loads(line)
        except (ValueError, UnicodeError, RecursionError):
            continue
        if isinstance(row, dict) and isinstance(row.get("payload"), dict):
            yield row


def records(path):
    with path.open("rb") as stream:
        yield from objects(stream)


def metadata(path):
    with path.open("rb") as stream:
        for index, row in enumerate(objects(stream)):
            if row.get("type") == "session_meta":
                return row["payload"]
            if index >= 15:
                break
    return {}


def paths(home):
    seen = set()
    for folder, pattern in (("sessions", "*/*/*/*.jsonl"), ("archived_sessions", "*.jsonl")):
        for path in (home / folder).glob(pattern):
            match = ROLLOUT_ID.search(path.name)
            key = match.group(1).lower() if match else path.name
            if key not in seen and path.is_file() and not path.is_symlink():
                seen.add(key)
                yield key, path


def local_transcript(home, value):
    if not isinstance(value, str) or not value:
        return None
    path = Path(value).resolve()
    for folder in ("sessions", "archived_sessions"):
        if path.is_relative_to((home / folder).resolve()) and path.is_file():
            return path
    return None


def message_texts(body):
    parts = body.get("content")
    if not isinstance(parts, list):
        return []
    return [
        part["text"] for part in parts
        if isinstance(part, dict)
        and part.get("type") in ("input_text", "output_text")
        and isinstance(part.get("text"), str)
    ]


def user_text(text):
    return bool(text.strip()) and not text.lstrip().startswith((
        "# AGENTS.md instructions", "<environment_context>", "<permissions instructions>",
        "<turn_aborted>", "<skill>", "<collaboration_mode>", "<user_action>",
        "[oturum:toplu-devir]", "[oturum:tasima v1]",
    ))


def arguments(value):
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except (ValueError, RecursionError):
        return value


def normalized(row):
    """Return one message in the format used by the shared renderer and search."""
    if row.get("type") != "response_item":
        return None
    body = row["payload"]
    kind = body.get("type")
    role = body.get("role")
    content = []
    if kind == "message" and role in ("user", "assistant"):
        content = [
            {"type": "text", "text": text} for text in message_texts(body)
            if role == "assistant" or user_text(text)
        ]
    elif kind in ("function_call", "custom_tool_call"):
        role = "assistant"
        content = [{
            "type": "tool_use", "name": body.get("name") or "tool",
            "id": body.get("call_id"), "input": arguments(body.get("arguments", body.get("input"))),
        }]
    elif kind in ("function_call_output", "custom_tool_call_output"):
        role = "user"
        content = [{"type": "tool_result", "tool_use_id": body.get("call_id"),
                    "content": body.get("output")}]
    if not content:
        return None
    return {"type": role, "timestamp": row.get("timestamp"), "message": {"content": content}}


def user_messages(path, offset=0):
    """Read new user message parts and return the offset of the last complete line."""
    messages = []
    with path.open("rb") as stream:
        stream.seek(offset)
        while True:
            start = stream.tell()
            line = stream.readline()
            if not line.endswith(b"\n"):
                return messages, start
            for row in objects((line,)):
                body = row["payload"]
                if row.get("type") == "response_item" and body.get("role") == "user":
                    messages.extend(text for text in message_texts(body) if user_text(text))


def latest_tokens(path):
    """Read recent token counts without loading the complete transcript."""
    if not path:
        return {}, {}, 0
    usage, limits, observed = {}, {}, 0
    with path.open("rb") as stream:
        end = stream.seek(0, 2)
        start = max(0, end - 2 * 1024 * 1024)
        stream.seek(start)
        if start:
            stream.readline()
        for row in objects(stream):
            body = row["payload"]
            if row.get("type") != "event_msg" or body.get("type") != "token_count":
                continue
            if isinstance(body.get("info"), dict):
                usage = body["info"]
            candidate = body.get("rate_limits")
            if isinstance(candidate, dict) and candidate.get("limit_id") in (None, "codex"):
                limits = candidate
                try:
                    observed = int(datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")).timestamp())
                except (KeyError, TypeError, ValueError):
                    observed = 0
    return usage, limits, observed
