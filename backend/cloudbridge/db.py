"""Persistent state in SQLite: accounts, jobs, per-file progress, events, settings."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Iterable

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    label TEXT NOT NULL,
    username TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'disconnected',
    detail TEXT,
    created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    source_account TEXT NOT NULL,
    dest_account TEXT NOT NULL,
    dest_folder TEXT NOT NULL,
    selection TEXT NOT NULL,
    organization TEXT NOT NULL,
    duplicate_policy TEXT NOT NULL,
    state TEXT NOT NULL,
    created REAL NOT NULL,
    started REAL,
    finished REAL,
    active_seconds REAL NOT NULL DEFAULT 0,
    inventory_done INTEGER NOT NULL DEFAULT 0,
    error TEXT
);
CREATE TABLE IF NOT EXISTS files (
    job_id TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    kind TEXT NOT NULL,
    expected INTEGER NOT NULL DEFAULT 0,
    size INTEGER,
    sha256 TEXT,
    remote_path TEXT,
    state TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    verified TEXT,
    error TEXT,
    updated REAL NOT NULL,
    PRIMARY KEY (job_id, rel_path)
);
CREATE INDEX IF NOT EXISTS files_state ON files(job_id, state);
CREATE INDEX IF NOT EXISTS files_sha ON files(job_id, sha256);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT,
    ts REAL NOT NULL,
    level TEXT NOT NULL,
    message TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# File states
PENDING = "pending"  # known from inventory, not yet downloaded
UPLOADING = "uploading"
DONE = "done"  # uploaded and verified
SKIPPED_EXISTING = "skipped_existing"  # identical file already at destination
SKIPPED_CONFLICT = "skipped_conflict"  # different file with same name at destination, left untouched
DUPLICATE = "duplicate"  # same content already transferred in this job
FAILED = "failed"
FINAL_OK = (DONE, SKIPPED_EXISTING, DUPLICATE)
FINAL = FINAL_OK + (SKIPPED_CONFLICT, FAILED)

DEFAULT_SETTINGS = {
    "parallel_uploads": 3,
    "staging_limit_gb": 20,
    "duplicate_policy": "skip",
    "skip_identical_content": True,
    "verify_sample_every": 25,
}

PHOTO_EXT = {"heic", "heif", "jpg", "jpeg", "png", "gif", "tif", "tiff", "webp", "dng", "raw",
             "cr2", "cr3", "nef", "arw", "orf", "rw2", "raf", "srw", "bmp"}
VIDEO_EXT = {"mov", "mp4", "m4v", "avi", "3gp", "mkv", "mts", "m2ts", "hevc"}


def classify(rel_path: str) -> str:
    name = rel_path.rsplit("/", 1)[-1]
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext in VIDEO_EXT:
        stem = name.rsplit(".", 1)[0].upper()
        return "live" if stem.endswith("_HEVC") else "video"
    if ext in PHOTO_EXT:
        return "photo"
    return "other"


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.executescript(SCHEMA)

    # -- low level ----------------------------------------------------------
    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, tuple(params))

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, tuple(params)).fetchall()]

    def one(self, sql: str, params: Iterable[Any] = ()) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # -- settings -----------------------------------------------------------
    def settings(self) -> dict:
        out = dict(DEFAULT_SETTINGS)
        for r in self.query("SELECT key, value FROM settings"):
            out[r["key"]] = json.loads(r["value"])
        return out

    def update_settings(self, values: dict) -> dict:
        for k, v in values.items():
            if k not in DEFAULT_SETTINGS:
                raise KeyError(k)
            self.execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", (k, json.dumps(v)))
        return self.settings()

    def get_secret_setting(self, key: str) -> str | None:
        r = self.one("SELECT value FROM settings WHERE key=?", ("_" + key,))
        return json.loads(r["value"]) if r else None

    def set_secret_setting(self, key: str, value: str) -> None:
        self.execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?, ?)", ("_" + key, json.dumps(value)))

    # -- accounts -----------------------------------------------------------
    def add_account(self, provider: str, label: str, username: str) -> dict:
        acc_id = uuid.uuid4().hex[:12]
        self.execute(
            "INSERT INTO accounts(id, provider, label, username, state, created) VALUES(?,?,?,?,?,?)",
            (acc_id, provider, label, username, "disconnected", time.time()),
        )
        return self.account(acc_id)

    def account(self, acc_id: str) -> dict | None:
        return self.one("SELECT * FROM accounts WHERE id=?", (acc_id,))

    def accounts(self) -> list[dict]:
        return self.query("SELECT * FROM accounts ORDER BY created")

    def set_account_state(self, acc_id: str, state: str, detail: str | None = None) -> None:
        self.execute("UPDATE accounts SET state=?, detail=? WHERE id=?", (state, detail, acc_id))

    def delete_account(self, acc_id: str) -> None:
        self.execute("DELETE FROM accounts WHERE id=?", (acc_id,))

    # -- jobs -----------------------------------------------------------------
    def create_job(self, source: str, dest: str, dest_folder: str, selection: dict,
                   organization: str, duplicate_policy: str) -> dict:
        job_id = uuid.uuid4().hex[:12]
        self.execute(
            "INSERT INTO jobs(id, source_account, dest_account, dest_folder, selection, organization,"
            " duplicate_policy, state, created) VALUES(?,?,?,?,?,?,?,?,?)",
            (job_id, source, dest, dest_folder, json.dumps(selection), organization, duplicate_policy,
             "created", time.time()),
        )
        return self.job(job_id)

    def job(self, job_id: str) -> dict | None:
        j = self.one("SELECT * FROM jobs WHERE id=?", (job_id,))
        if j:
            j["selection"] = json.loads(j["selection"])
        return j

    def jobs(self) -> list[dict]:
        out = self.query("SELECT * FROM jobs ORDER BY created DESC")
        for j in out:
            j["selection"] = json.loads(j["selection"])
        return out

    def update_job(self, job_id: str, **fields: Any) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        self.execute(f"UPDATE jobs SET {cols} WHERE id=?", (*fields.values(), job_id))

    def add_active_seconds(self, job_id: str, seconds: float) -> None:
        self.execute("UPDATE jobs SET active_seconds = active_seconds + ? WHERE id=?", (seconds, job_id))

    # -- files ------------------------------------------------------------------
    def add_expected(self, job_id: str, rel_paths: Iterable[str]) -> int:
        now = time.time()
        n = 0
        with self._lock:
            self._conn.execute("BEGIN")
            try:
                for p in rel_paths:
                    cur = self._conn.execute(
                        "INSERT OR IGNORE INTO files(job_id, rel_path, kind, expected, state, updated)"
                        " VALUES(?,?,?,1,?,?)",
                        (job_id, p, classify(p), PENDING, now),
                    )
                    n += cur.rowcount
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
        return n

    def file(self, job_id: str, rel_path: str) -> dict | None:
        return self.one("SELECT * FROM files WHERE job_id=? AND rel_path=?", (job_id, rel_path))

    def upsert_file(self, job_id: str, rel_path: str, **fields: Any) -> None:
        now = time.time()
        with self._lock:
            exists = self._conn.execute(
                "SELECT 1 FROM files WHERE job_id=? AND rel_path=?", (job_id, rel_path)
            ).fetchone()
            if not exists:
                self._conn.execute(
                    "INSERT INTO files(job_id, rel_path, kind, state, updated) VALUES(?,?,?,?,?)",
                    (job_id, rel_path, classify(rel_path), fields.get("state", PENDING), now),
                )
            fields["updated"] = now
            cols = ", ".join(f"{k}=?" for k in fields)
            self._conn.execute(
                f"UPDATE files SET {cols} WHERE job_id=? AND rel_path=?", (*fields.values(), job_id, rel_path)
            )

    def files(self, job_id: str, state: str | None = None, limit: int = 500, offset: int = 0) -> list[dict]:
        if state:
            return self.query(
                "SELECT * FROM files WHERE job_id=? AND state=? ORDER BY rel_path LIMIT ? OFFSET ?",
                (job_id, state, limit, offset),
            )
        return self.query(
            "SELECT * FROM files WHERE job_id=? ORDER BY rel_path LIMIT ? OFFSET ?", (job_id, limit, offset)
        )

    def sha_done(self, job_id: str, sha: str) -> dict | None:
        return self.one(
            "SELECT rel_path, remote_path FROM files WHERE job_id=? AND sha256=? AND state IN (?,?) LIMIT 1",
            (job_id, sha, DONE, SKIPPED_EXISTING),
        )

    def counts(self, job_id: str) -> dict:
        out: dict[str, Any] = {"by_state": {}, "by_kind_done": {}, "bytes_done": 0, "bytes_seen": 0,
                               "total": 0, "expected": 0}
        for r in self.query(
            "SELECT state, kind, COUNT(*) n, COALESCE(SUM(size),0) b, SUM(expected) e FROM files"
            " WHERE job_id=? GROUP BY state, kind",
            (job_id,),
        ):
            out["by_state"][r["state"]] = out["by_state"].get(r["state"], 0) + r["n"]
            out["total"] += r["n"]
            out["expected"] += r["e"] or 0
            out["bytes_seen"] += r["b"]
            if r["state"] == DONE:
                out["by_kind_done"][r["kind"]] = out["by_kind_done"].get(r["kind"], 0) + r["n"]
                out["bytes_done"] += r["b"]
            if r["state"] in (SKIPPED_EXISTING, DUPLICATE):
                out["bytes_done"] += r["b"]
        return out

    # -- events -----------------------------------------------------------------
    def log(self, job_id: str | None, level: str, message: str) -> None:
        from .security import REDACTOR

        self.execute(
            "INSERT INTO events(job_id, ts, level, message) VALUES(?,?,?,?)",
            (job_id, time.time(), level, REDACTOR.redact(message)[:2000]),
        )

    def events(self, job_id: str | None, limit: int = 200) -> list[dict]:
        if job_id:
            return self.query("SELECT * FROM events WHERE job_id=? ORDER BY id DESC LIMIT ?", (job_id, limit))
        return self.query("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,))
