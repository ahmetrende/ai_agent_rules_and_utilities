"""Call the local Codex App Server over its documented stdio protocol."""

import json
import os
import selectors
import shutil
import subprocess
import time
from pathlib import Path


def codex_binary():
    """Return `codex` from PATH, else the daemon copy under CODEX_HOME (default ~/.codex)."""
    found = shutil.which("codex")
    if found:
        return found
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    fallback = home / "packages/app-server-daemon/current/bin/codex"
    return str(fallback) if fallback.is_file() else "codex"


class AppServer:
    def __init__(self, proxy=False, timeout=5):
        binary = codex_binary()
        self.command = [binary, "app-server", "proxy"] if proxy else [binary, "app-server", "--listen", "stdio://"]
        self.timeout = timeout
        self.process = None
        self.sequence = 0
        self.buffer = b""

    def __enter__(self):
        self.process = subprocess.Popen(
            self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, bufsize=0,
        )
        try:
            self.call("initialize", {
                "clientInfo": {"name": "ai_agent_rules", "version": "1.0.0"},
                "capabilities": {"experimentalApi": True},
            })
            self.send({"method": "initialized"})
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *_error):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.process.stdin.close()
        self.process.stdout.close()

    def send(self, message):
        self.process.stdin.write((json.dumps(message) + "\n").encode())
        self.process.stdin.flush()

    def call(self, method, params=None):
        self.sequence += 1
        request = {"method": method, "id": self.sequence}
        if params is not None:
            request["params"] = params
        self.send(request)
        end = time.monotonic() + self.timeout
        with selectors.DefaultSelector() as selector:
            selector.register(self.process.stdout, selectors.EVENT_READ)
            while time.monotonic() < end:
                line, sep, remainder = self.buffer.partition(b"\n")
                if sep:
                    self.buffer = remainder
                    try:
                        message = json.loads(line)
                    except (ValueError, RecursionError):
                        continue
                    if not isinstance(message, dict) or message.get("id") != self.sequence:
                        continue
                    if "error" in message:
                        code = message["error"].get("code", "unknown")
                        raise RuntimeError(f"App Server: {method} ({code})")
                    return message.get("result") or {}
                if not selector.select(max(0, end - time.monotonic())):
                    break
                incoming = os.read(self.process.stdout.fileno(), 65536)
                if not incoming:
                    raise RuntimeError(f"App Server bağlantısı kapandı: {method}")
                self.buffer += incoming
        raise TimeoutError(f"App Server yanıt vermedi: {method}")



def start_daemon():
    proc = subprocess.run(
        [codex_binary(), "app-server", "daemon", "start"], stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, check=False, timeout=15,
    )
    if proc.returncode:
        raise RuntimeError("Yerel Codex App Server daemon başlatılamadı.")


def list_threads(server, archived=False, *, current_account_only=False):
    for group in ((False, True) if archived else (False,)):
        options = {"limit": 100, "archived": group, "currentAccountOnly": current_account_only,
                   "useStateDbOnly": True}
        seen = set()
        while True:
            result = server.call("thread/list", options)
            for item in result.get("data", []):
                yield {**item, "archived": group}
            cursor = result.get("nextCursor")
            if not cursor or cursor in seen:
                break
            seen.add(cursor)
            options["cursor"] = cursor
