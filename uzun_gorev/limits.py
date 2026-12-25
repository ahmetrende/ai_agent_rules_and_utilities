"""Usage limits: read them, keep the newest reading, decide what a section must do.

Two sources: the text of `claude -p "/usage"` (no model call, no tokens) and the
rate_limit_event lines of a running section. A value that cannot be read is None and
never 0: a changed text must not look like an empty limit.
"""
import calendar
import dataclasses
import os
import re
import subprocess
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

FIVE_HOUR_STOP = 95
FIVE_HOUR_KILL, WEEKLY_KILL_OVER = 98, 3  # a section that still works here is cut
WEEKLY_NOTE_BEFORE = 5  # points below the weekly cap where the long note is asked for
POLL_SLOW_S, POLL_FAST_S, POLL_FAST_ABOVE = 600, 120, 75
FIVE_HOURS, SEVEN_DAYS = 5 * 3600, 7 * 86400
USAGE_TIMEOUT_S = 60

_FIVE = re.compile(r"Current session: (\d+)(?:\.\d+)?% used(.*)")
_WEEK = re.compile(r"Current week \(all models\): (\d+)(?:\.\d+)?% used(.*)")
_RESET = re.compile(r"resets (\w{3}) (\d+), (\d+)(?::(\d+))?(am|pm) \(UTC\)")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


@dataclass(frozen=True)
class Reading:
    at: float
    five_hour: Optional[int]
    weekly: Optional[int]
    five_reset: Optional[float]
    weekly_reset: Optional[float]
    overage: bool
    source: str


def _reset_time(text: str, now: float) -> Optional[float]:
    match = _RESET.search(text)
    if not match or match.group(1) not in _MONTHS:
        return None
    month, day = _MONTHS.index(match.group(1)) + 1, int(match.group(2))
    hour = int(match.group(3)) % 12 + (12 if match.group(5) == "pm" else 0)
    # The text has no year. Take the year that puts the time closest to now.
    year = time.gmtime(now).tm_year
    times = [calendar.timegm((y, month, day, hour, int(match.group(4) or 0), 0)) for y in (year - 1, year, year + 1)]
    return float(min(times, key=lambda t: abs(t - now)))


def parse_usage(text: str, now: float) -> Optional[Reading]:
    five, week = _FIVE.search(text), _WEEK.search(text)
    if not five and not week:
        return None
    return Reading(now, int(five.group(1)) if five else None, int(week.group(1)) if week else None,
                   _reset_time(five.group(2), now) if five else None,
                   _reset_time(week.group(2), now) if week else None,
                   "using your overages" in text, "usage")


def from_event(info: Any, now: float) -> Reading:
    info = info if isinstance(info, dict) else {}
    windows = info.get("unifiedWindows")

    def value(window: str, field: str) -> Optional[float]:
        part = windows.get(window) if isinstance(windows, dict) else None
        found = part.get(field) if isinstance(part, dict) else None
        return found if isinstance(found, (int, float)) and not isinstance(found, bool) else None

    def percent(window: str) -> Optional[int]:
        share = value(window, "utilization")
        return None if share is None else int(round(share * 100))

    return Reading(now, percent("five_hour"), percent("seven_day"), value("five_hour", "resetsAt"),
                   value("seven_day", "resetsAt"), info.get("isUsingOverage") is True, "event")


def from_state(state: Dict[str, Any]) -> Optional[Reading]:
    """The reading in durum.json. None: none yet, or another version wrote it."""
    try:
        return Reading(**state["limit"])
    except (KeyError, TypeError):
        return None


def fresh(r: Optional[Reading], now: float) -> Optional[Reading]:
    """Drop the values of a window that has ended since the reading."""
    if r is None:
        return None
    if now >= (r.five_reset or r.at + FIVE_HOURS):
        r = dataclasses.replace(r, five_hour=None, five_reset=None)
    if now >= (r.weekly_reset or r.at + SEVEN_DAYS):
        r = dataclasses.replace(r, weekly=None, weekly_reset=None)
    return r


def newest(a: Optional[Reading], b: Optional[Reading]) -> Optional[Reading]:
    """The later reading. What it lacks comes from the older one, unless that window has ended."""
    if a is None or b is None:
        return a or b
    old, new = (a, b) if a.at <= b.at else (b, a)
    old = fresh(old, new.at)
    fields = ("five_hour", "weekly", "five_reset", "weekly_reset")
    return dataclasses.replace(new, **{f: getattr(old, f) for f in fields if getattr(new, f) is None})


def usage_command(claude: str) -> List[str]:
    # No settings sources: no hook runs. No persistence: no transcript is left.
    return [claude, "-p", "/usage", "--setting-sources", "", "--strict-mcp-config", "--no-session-persistence"]


def read_usage(claude: str, now: float) -> Optional[Reading]:
    try:
        done = subprocess.run(usage_command(claude), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=USAGE_TIMEOUT_S,
                              env=dict(os.environ, TZ="UTC"))  # the text gives its times in TZ
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_usage(done.stdout.decode("utf-8", "replace"), now) if done.returncode == 0 else None


def problems(r: Optional[Reading]) -> List[str]:
    """What a reading of /usage does not say. A changed text can lose only one of its lines."""
    if r is None:
        return ["/usage okunamadı"]
    values = (("5 saatlik limit okunamadı", r.five_hour), ("haftalık limit okunamadı", r.weekly))
    return [text for text, value in values if value is None]


def decide(r: Optional[Reading], weekly_cap: int) -> str:
    if r is None:
        return "ok"
    if r.overage:
        return "overage"
    if r.weekly is not None and r.weekly >= weekly_cap:
        return "weekly"
    if r.five_hour is not None and r.five_hour >= FIVE_HOUR_STOP:
        return "five_hour"
    if r.weekly is not None and r.weekly >= weekly_cap - WEEKLY_NOTE_BEFORE:
        return "weekly_note"
    return "ok"


def poll_interval(r: Optional[Reading]) -> int:
    highest = max((r.five_hour or 0, r.weekly or 0)) if r else 0
    return POLL_FAST_S if highest > POLL_FAST_ABOVE else POLL_SLOW_S
