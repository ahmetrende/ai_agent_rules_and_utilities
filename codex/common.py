"""Paths and file operations for the Codex adapter."""

import fcntl
import json
import os
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TR = timezone(timedelta(hours=3), "TR")


def codex_home():
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser().resolve()


def data_dir(home):
    return home / "ai-agent-rules"


def read_json(path, default=None):
    if default is None:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return default
    # With a default, a corrupt file or a value of another type counts as empty state.
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except ValueError:
        return default
    return value if isinstance(value, type(default)) else default


def read_text(path, default=""):
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return default


def json_bytes(data):
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()


def write_file(path, data, mode=0o600):
    if path.is_file() and not path.is_symlink() and path.read_bytes() == data:
        if path.stat().st_mode & 0o777 == mode:
            return False
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix="." + path.name + "-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            os.fchmod(stream.fileno(), mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return True


@contextmanager
def lock(path):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, "rb") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def timestamp(value=None):
    if value is None:
        return datetime.now(TR).strftime("%Y-%m-%d %H:%M TR")
    return datetime.fromtimestamp(value, TR).strftime("%Y-%m-%d %H:%M TR")
