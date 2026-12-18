"""SQLite (WAL) storage shared by the API process, the worker processes and the supervisor."""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS emails (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sender TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'waiting',      -- waiting | in_progress | done | escalated | failed
    worker_id TEXT, claimed_at REAL, lease_expires_at REAL,
    attempts INTEGER NOT NULL DEFAULT 0,
    category TEXT, confidence REAL, draft TEXT, sources TEXT, escalation_reason TEXT, error TEXT,
    received_at REAL NOT NULL, finished_at REAL
);
CREATE TABLE IF NOT EXISTS workers (
    id TEXT PRIMARY KEY, pid INTEGER, state TEXT NOT NULL DEFAULT 'idle',   -- working | idle | stuck | stopped
    current_email_id INTEGER, last_heartbeat REAL, last_progress_at REAL,
    progress_counter INTEGER NOT NULL DEFAULT 0, processed INTEGER NOT NULL DEFAULT 0, started_at REAL, restarts INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, level TEXT NOT NULL DEFAULT 'info',
    kind TEXT NOT NULL, worker_id TEXT, email_id INTEGER, message TEXT NOT NULL
);
"""


class DB:
    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def conn(self) -> Iterator[sqlite3.Connection]:
        c = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA busy_timeout=30000")
        try:
            yield c
        finally:
            c.close()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with self.conn() as c:
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
                c.execute("COMMIT")
            except BaseException:
                c.execute("ROLLBACK")
                raise

    def event(self, kind: str, message: str, *, level: str = "info", worker_id: Optional[str] = None,
              email_id: Optional[int] = None, c: Optional[sqlite3.Connection] = None) -> None:
        sql = "INSERT INTO events(ts,level,kind,worker_id,email_id,message) VALUES (?,?,?,?,?,?)"
        args = (time.time(), level, kind, worker_id, email_id, message)
        if c is not None:
            c.execute(sql, args)
        else:
            with self.tx() as cc:
                cc.execute(sql, args)

    # ── inbox ────────────────────────────────────────────────────────────
    def add_email(self, sender: str, subject: str, body: str) -> int:
        with self.tx() as c:
            cur = c.execute("INSERT INTO emails(sender,subject,body,received_at) VALUES (?,?,?,?)",
                            (sender, subject, body, time.time()))
            self.event("email_received", f"New email from {sender}: {subject}", email_id=cur.lastrowid, c=c)
            return cur.lastrowid

    def get_email(self, email_id: int) -> Optional[dict]:
        with self.conn() as c:
            r = c.execute("SELECT * FROM emails WHERE id=?", (email_id,)).fetchone()
        return self._email(r) if r else None

    @staticmethod
    def _email(r: sqlite3.Row) -> dict:
        d = dict(r)
        d["sources"] = json.loads(d["sources"]) if d.get("sources") else []
        return d

    def list_emails(self, limit: int = 200) -> list[dict]:
        with self.conn() as c:
            return [self._email(r) for r in c.execute("SELECT * FROM emails ORDER BY id DESC LIMIT ?", (limit,))]

    def list_workers(self) -> list[dict]:
        with self.conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM workers ORDER BY id")]

    def recent_events(self, n: int = 50) -> list[dict]:
        with self.conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (n,))][::-1]
