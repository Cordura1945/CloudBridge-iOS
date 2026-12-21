"""Security helpers: API tokens, secret redaction, and hard safety rules.

Safety rule #1 of CloudBridge: the source library is never modified. Any
icloudpd option that can delete or move data in iCloud (or locally) is
rejected before a process is ever started.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import threading
import time
from collections import defaultdict, deque

FORBIDDEN_ICLOUDPD_FLAGS = frozenset(
    {
        "--keep-icloud-recent-days",  # moves assets to "Recently Deleted" in iCloud
        "--delete-after-download",  # deprecated alias of the above
        "--delete-list",  # deletes named assets in iCloud
        "--delete-list-max",
        "--auto-delete",  # sync mode, deletes local files
        "--prune-orphans",
        "--set-exif-datetime",  # would modify original files; opt-in only, see engine
    }
)

FORBIDDEN_RCLONE_SUBCOMMANDS = frozenset(
    {"sync", "move", "moveto", "delete", "deletefile", "purge", "rmdir", "rmdirs", "cleanup", "dedupe", "bisync"}
)
FORBIDDEN_PROTON_WORDS = frozenset({"delete", "remove", "rm", "trash", "move", "mv", "rename"})


class SafetyError(RuntimeError):
    """Raised when a command could destroy or overwrite user data."""


def assert_safe_icloudpd(argv: list[str], allow_exif: bool = False) -> None:
    for arg in argv:
        name = arg.split("=", 1)[0]
        if name == "--set-exif-datetime" and allow_exif:
            continue
        if name in FORBIDDEN_ICLOUDPD_FLAGS:
            raise SafetyError(f"Blocked dangerous icloudpd option {name}")


def assert_safe_rclone(argv: list[str]) -> None:
    words = [a for a in argv[1:] if not a.startswith("-")]
    if words and words[0] in FORBIDDEN_RCLONE_SUBCOMMANDS:
        raise SafetyError(f"Blocked dangerous rclone command {words[0]}")
    for arg in argv:
        if arg.startswith("--delete") or arg in ("--ignore-existing=false",):
            raise SafetyError(f"Blocked dangerous rclone option {arg}")


def assert_safe_proton(argv: list[str]) -> None:
    for arg in argv[1:3]:
        if arg in FORBIDDEN_PROTON_WORDS:
            raise SafetyError(f"Blocked dangerous Proton CLI command {arg}")
    for i, arg in enumerate(argv):
        if arg.startswith("--conflict-strategy"):
            value = arg.split("=", 1)[1] if "=" in arg else (argv[i + 1] if i + 1 < len(argv) else "")
            if value not in ("skip",):
                raise SafetyError("Proton uploads must use --conflict-strategy skip")


# --- tokens -----------------------------------------------------------------

def generate_token() -> str:
    return "cb_" + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def token_matches(token: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_token(token), stored_hash)


class FailureLimiter:
    """Blocks an IP after too many failed authentication attempts."""

    def __init__(self, max_failures: int = 10, window: float = 300.0):
        self.max_failures = max_failures
        self.window = window
        self._fails: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def _trim(self, q: deque, now: float) -> None:
        while q and now - q[0] > self.window:
            q.popleft()

    def blocked(self, ip: str) -> bool:
        with self._lock:
            q = self._fails[ip]
            self._trim(q, time.monotonic())
            return len(q) >= self.max_failures

    def fail(self, ip: str) -> None:
        with self._lock:
            q = self._fails[ip]
            now = time.monotonic()
            self._trim(q, now)
            q.append(now)


# --- secret redaction -------------------------------------------------------

class Redactor:
    """Replaces every registered secret in text with ***."""

    def __init__(self) -> None:
        self._secrets: set[str] = set()
        self._lock = threading.Lock()

    def add(self, secret: str | None) -> None:
        if secret and len(secret) >= 4:
            with self._lock:
                self._secrets.add(secret)

    def remove(self, secret: str | None) -> None:
        with self._lock:
            self._secrets.discard(secret or "")

    def redact(self, text: str) -> str:
        if not text:
            return text
        with self._lock:
            items = sorted(self._secrets, key=len, reverse=True)
        for s in items:
            text = text.replace(s, "***")
        return text


REDACTOR = Redactor()


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = REDACTOR.redact(record.getMessage())
        record.args = ()
        return True


class SecretStore:
    """Passwords live in memory only. A server restart forces re-authentication."""

    def __init__(self) -> None:
        self._data: dict[str, str] = {}
        self._lock = threading.Lock()

    def put(self, key: str, value: str) -> None:
        with self._lock:
            self._data[key] = value
        REDACTOR.add(value)

    def get(self, key: str) -> str | None:
        with self._lock:
            return self._data.get(key)

    def forget(self, key: str) -> None:
        with self._lock:
            value = self._data.pop(key, None)
        REDACTOR.remove(value)


SECRETS = SecretStore()
