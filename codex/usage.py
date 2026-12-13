"""Apply the shared limit settings to Codex rate windows."""

import math
import os
from pathlib import Path

from common import ROOT, read_text, timestamp


RESET_TOL_S = 1800


def key_seen(key, seen):
    """A stored key with the same kind and stage and a reset within the tolerance is the same window."""
    kind, _, rest = key.partition(":")
    reset, _, stage = rest.partition(":")
    for other in seen:
        other_kind, _, other_rest = other.partition(":")
        other_reset, _, other_stage = other_rest.partition(":")
        if (other_kind, other_stage) == (kind, stage) and reset.isdigit() and other_reset.isdigit():
            if abs(int(other_reset) - int(reset)) <= RESET_TOL_S:
                return True
    return False


def claude_conf():
    """The conf that Claude Code installed. It wins over the copy made at install time."""
    explicit = os.environ.get("USAGE_LIMIT_CONF")
    if explicit:
        return Path(explicit)
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "hooks/usage-limit.conf"


class LimitPolicy:
    def __init__(self, path=None):
        config = {}
        for file in (ROOT / "hooks/usage-limit.conf", path, claude_conf()):
            if file:
                for line in read_text(file).splitlines():
                    key, separator, value = line.partition("=")
                    if separator and not key.startswith("#"):
                        config[key.strip()] = value.strip()
        keys = (
            "FIVE_STOP1_PCT", "FIVE_STOP2_PCT", "FIVE_STOP1_MODE", "WEEK_STOP1_PCT",
            "WEEK_STOP2_PCT", "WEEK_STOP1_MODE", "STOP1_PCT", "STOP2_PCT",
            "ONLY_SESSIONS", "OVERRIDE_WORD", "POLL_LOW_MIN", "POLL_HIGH_MIN", "POLL_HIGH_FROM_PCT",
        )
        self.config = {key: os.environ.get(key) or config.get(key, "") for key in keys}

    def number(self, key, default, low=1, high=101):
        try:
            value = int(self.config[key])
            return value if low <= value <= high else default
        except (KeyError, ValueError):
            return default

    def windows(self, data, now):
        result = []
        for name in ("primary", "secondary"):
            window = data.get(name)
            if not isinstance(window, dict):
                continue
            minutes = window.get("window_minutes", window.get("windowDurationMins"))
            reset = window.get("resets_at", window.get("resetsAt"))
            percent = window.get("used_percent", window.get("usedPercent"))
            if not isinstance(reset, int) or reset <= now:
                continue
            if type(percent) not in (int, float) or not math.isfinite(percent) or not 0 <= percent <= 100:
                continue
            if minutes == 300:
                kind, label = "FIVE", "5 saatlik"
            elif minutes == 10080:
                kind, label = "WEEK", "haftalık"
            else:
                continue
            if self.config["STOP1_PCT"] or self.config["STOP2_PCT"]:
                first = self.number("STOP1_PCT", 91, high=100)
                second = self.number("STOP2_PCT", 96)
                first_mode = "stop"
            else:
                first = self.number(kind + "_STOP1_PCT", 95 if kind == "FIVE" else 90, high=100)
                second = self.number(kind + "_STOP2_PCT", 101 if kind == "FIVE" else 95)
                default_mode = "stop" if kind == "FIVE" else "ask"
                first_mode = self.config[kind + "_STOP1_MODE"]
                if first_mode not in ("stop", "ask"):
                    first_mode = default_mode
            second = max(first, second)
            if percent < first:
                continue
            stage = 2 if percent >= second else 1
            result.append({
                "key": f"{kind}:{reset}:{stage}", "firstKey": f"{kind}:{reset}:1",
                "kind": "stop" if stage == 2 else first_mode, "reset": reset, "stage": stage,
                "label": label, "used": percent, "first": first, "second": second,
            })
        return sorted(result, key=lambda w: (w["kind"] == "stop", w["stage"], w["used"]), reverse=True)


def warning(window):
    thresholds = f"%{window['first']}"
    if window["second"] <= 100:
        thresholds += f" / %{window['second']}"
    return (
        f"⚠️ Kullanım limiti eşiği aşıldı. {window['label'].capitalize()} pencere "
        f"%{window['used']:g}. Eşik {thresholds}. Sıfırlanma {timestamp(window['reset'])}."
    )


def account_sample(home, account, limits, observed, now, policy, poll):
    """Reuse a sample only for the same account. Poll within the shared interval."""
    import hashlib

    from app_server import AppServer
    from common import codex_home, data_dir, json_bytes, lock, read_json, write_file

    if not isinstance(account, str) or not account:
        return limits
    key = hashlib.sha256(account.encode()).hexdigest()
    path = data_dir(home) / "rate-limits" / (key + ".json")
    with lock(path.with_suffix(".lock")):
        state = read_json(path, {})
        if observed > state.get("observed", 0):
            state.update(observed=observed, limits=limits)
        current = state.get("limits", limits)
        percentages = []
        for field in ("primary", "secondary"):
            window = current.get(field)
            if isinstance(window, dict):
                used = window.get("used_percent", window.get("usedPercent"))
                reset = window.get("resets_at", window.get("resetsAt"))
                if isinstance(used, (int, float)) and isinstance(reset, int) and reset > now:
                    percentages.append(used)
        high = max(percentages, default=0) >= policy.number("POLL_HIGH_FROM_PCT", 75, high=100)
        interval = policy.number("POLL_HIGH_MIN" if high else "POLL_LOW_MIN", 2 if high else 10, high=1440) * 60
        poll = poll and home == codex_home() and now - max(state.get("poll", 0), state.get("observed", 0)) >= interval
        if poll:
            state["poll"] = now
        if state:
            write_file(path, json_bytes(state))
    if not poll:
        return current
    try:
        with AppServer(timeout=1.5) as app:
            response = app.call("account/rateLimits/read")
    except (OSError, ValueError, RuntimeError):
        return current
    if response.get("accountId") != account:
        return current
    sample = (response.get("rateLimitsByLimitId") or {}).get("codex", response.get("rateLimits"))
    if not isinstance(sample, dict):
        return current
    with lock(path.with_suffix(".lock")):
        state = read_json(path, {})
        if state.get("observed", 0) <= now:
            state.update(observed=now, limits=sample)
            write_file(path, json_bytes(state))
        return state.get("limits", current)
