"""Read the stream-json lines of a section: context size, activity, limits, result.

feed() returns the lines for olaylar.log. They hold tool names and descriptions. They never
hold a command or its output, because the log is shown on screen and kept on disk.
"""
import json
import re
from typing import Any, Dict, List, Optional

from uzun_gorev import limits

CONTEXT_FIELDS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
WHAT_FIELDS = ("description", "file_path")
WHAT_MAX, TEXT_MAX, REASON_MAX = 110, 140, 200
_DENIED = (
    (re.compile(r"Permission for this action was denied by .*?Reason: (.+?)(?:\. |\n|$)", re.S), "auto mode: "),
    (re.compile(r"PreToolUse:\S+ hook error: (.+?)(?:\. |\n|$)", re.S), "hook: "),
    # This text holds the command, so only the kind is kept.
    (re.compile(r"Permission to use ()"), "deny kuralı"),
)


def _one_line(text: Any, size: int) -> str:
    return " ".join(str(text).split())[:size]


def denial_reason(answer: Any) -> Optional[str]:
    """Why a tool call was denied, from the text that the model got. None: not a known denial."""
    if isinstance(answer, list):
        answer = " ".join(str(part.get("text") or "") for part in answer)
    for pattern, kind in _DENIED:
        found = pattern.match(answer or "")
        if found:
            return kind + _one_line(found.group(1), REASON_MAX)
    return None


class StreamState:
    def __init__(self, window: int = 1_000_000) -> None:
        self.window = window
        self.context = 0
        self.calls = 0
        self.last_activity = 0.0
        self.result: Optional[Dict[str, Any]] = None
        self.reading: Optional[limits.Reading] = None
        self.overage = False
        self.denials: List[Dict[str, Any]] = []
        self._reasons: Dict[str, str] = {}  # tool_use_id: why the call was denied
        self._model = ""
        self._seen = set()  # message ids: one answer comes as several events

    def feed(self, line: str, now: float) -> List[str]:
        if not line.strip():
            return []
        try:
            event = json.loads(line)
            kind = event["type"]
            if kind == "tool_progress":  # a heartbeat every 30 s, also from a hanging tool
                return []
            self.last_activity = now
            if kind == "assistant":
                return self._assistant(event)
            if kind == "user":
                self._answers(event)
            elif kind == "rate_limit_event":
                self.reading = limits.newest(self.reading, limits.from_event(event.get("rate_limit_info"), now))
                self.overage = self.overage or self.reading.overage
            elif kind == "result":
                self._result(event)
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            return ["okunamayan olay satırı: %s" % type(exc).__name__]
        return []

    def _assistant(self, event: Dict[str, Any]) -> List[str]:
        message = event["message"]
        main = not event.get("parent_tool_use_id")
        if main:
            usage = message.get("usage") or {}
            context = sum(usage.get(field) or 0 for field in CONTEXT_FIELDS)
            if context:  # an API error comes as an answer of a "<synthetic>" model with no usage
                self.context, self._model = context, message.get("model") or self._model
            if message.get("id") not in self._seen:
                self._seen.add(message.get("id"))
                self.calls += 1
        prefix = "%dK " % (self.context // 1000) if main else "alt agent "
        lines = []
        for block in message.get("content") or []:
            if block.get("type") == "tool_use":
                inputs = block.get("input") or {}
                what = next((inputs[field] for field in WHAT_FIELDS if inputs.get(field)), "")
                lines.append((prefix + block["name"] + " " + _one_line(what, WHAT_MAX)).rstrip())
            elif block.get("type") == "text" and main:
                lines.append(prefix + "metin: " + _one_line(block["text"], TEXT_MAX))
        return lines

    def _answers(self, event: Dict[str, Any]) -> None:
        content = event["message"].get("content")
        for block in content if isinstance(content, list) else []:
            if block.get("type") == "tool_result" and block.get("is_error"):
                reason = denial_reason(block.get("content"))
                if reason:
                    self._reasons[block["tool_use_id"]] = reason

    def _result(self, event: Dict[str, Any]) -> None:
        self.result = event
        self.denials = event.get("permission_denials") or []
        for call in self.denials:  # the result event names the denied calls, but not the reason
            if call.get("tool_use_id") in self._reasons:
                call["reason"] = self._reasons[call["tool_use_id"]]
        usage = (event.get("modelUsage") or {}).get(self._model) or {}
        self.window = usage.get("contextWindow") or self.window
