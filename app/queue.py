"""Self-claiming work queue with leases. Workers pull; nobody assigns.

* claim() is one atomic transaction -> an email is never processed by two workers at once.
* The claim is a lease (LEASE_S) renewed by the worker heartbeat; an expired lease returns the email to 'waiting'.
* A dead/stuck worker's email goes back to 'waiting' with attempts+1; after MAX_ATTEMPTS it becomes 'failed'.
* A worker that lost its lease gets False from heartbeat()/finish() and must drop the result (fencing).
"""
from __future__ import annotations

import os
import time
from typing import Optional

from app.db import DB

MAX_ATTEMPTS = 3


def register_worker(db: DB, worker_id: str, pid: Optional[int] = None) -> None:
    now = time.time()
    with db.tx() as c:
        c.execute("INSERT INTO workers(id,pid,state,last_heartbeat,last_progress_at,started_at) VALUES (?,?,?,?,?,?) "
                  "ON CONFLICT(id) DO UPDATE SET pid=excluded.pid, state='idle', current_email_id=NULL, "
                  "last_heartbeat=excluded.last_heartbeat, last_progress_at=excluded.last_progress_at, "
                  "progress_counter=0, started_at=excluded.started_at, restarts=restarts+1",
                  (worker_id, pid or os.getpid(), "idle", now, now, now))
        db.event("worker_started", f"Worker {worker_id} online (pid {pid or os.getpid()})", worker_id=worker_id, c=c)


def claim(db: DB, worker_id: str, lease_s: float) -> Optional[dict]:
    now = time.time()
    with db.tx() as c:
        row = c.execute("SELECT * FROM emails WHERE state='waiting' ORDER BY id LIMIT 1").fetchone()
        if not row:
            return None
        cur = c.execute("UPDATE emails SET state='in_progress', worker_id=?, claimed_at=?, lease_expires_at=? "
                        "WHERE id=? AND state='waiting'", (worker_id, now, now + lease_s, row["id"]))
        if cur.rowcount != 1:
            return None
        c.execute("UPDATE workers SET state='working', current_email_id=?, last_progress_at=? WHERE id=?",
                  (row["id"], now, worker_id))
        db.event("email_claimed", f"{worker_id} picked up '{row['subject']}' (attempt {row['attempts'] + 1}/{MAX_ATTEMPTS})",
                 worker_id=worker_id, email_id=row["id"], c=c)
        return db._email(c.execute("SELECT * FROM emails WHERE id=?", (row["id"],)).fetchone())


def heartbeat(db: DB, worker_id: str, email_id: Optional[int], lease_s: float, progress: bool = False) -> bool:
    """Liveness + lease renewal. False => the lease is gone, abandon the email."""
    now = time.time()
    with db.tx() as c:
        c.execute("UPDATE workers SET last_heartbeat=?" + (", progress_counter=progress_counter+1, last_progress_at=?" if progress else "")
                  + " WHERE id=?", (now, now, worker_id) if progress else (now, worker_id))
        if email_id is None:
            return True
        cur = c.execute("UPDATE emails SET lease_expires_at=? WHERE id=? AND worker_id=? AND state='in_progress'",
                        (now + lease_s, email_id, worker_id))
        return cur.rowcount == 1


def finish(db: DB, worker_id: str, email_id: int, result: dict) -> bool:
    """Store the agent's result. result: category, confidence, draft, sources, escalate(bool), reason."""
    import json
    now = time.time()
    state = "escalated" if result["escalate"] else "done"
    with db.tx() as c:
        cur = c.execute(
            "UPDATE emails SET state=?, category=?, confidence=?, draft=?, sources=?, escalation_reason=?, error=NULL, "
            "finished_at=?, lease_expires_at=NULL WHERE id=? AND worker_id=? AND state='in_progress'",
            (state, result["category"], result["confidence"], result["draft"], json.dumps(result["sources"]),
             result.get("reason"), now, email_id, worker_id))
        if cur.rowcount != 1:
            return False
        c.execute("UPDATE workers SET state='idle', current_email_id=NULL, processed=processed+1 WHERE id=?", (worker_id,))
        verb = "escalated to a human" if result["escalate"] else "drafted a reply for"
        db.event("email_" + state, f"{worker_id} {verb} #{email_id} [{result['category']}, confidence {result['confidence']:.2f}]",
                 level="warn" if result["escalate"] else "info", worker_id=worker_id, email_id=email_id, c=c)
        return True


def fail(db: DB, worker_id: str, email_id: int, error: str) -> Optional[str]:
    return requeue(db, email_id, worker_id, "error", error, expect_worker=worker_id)


def requeue(db: DB, email_id: int, worker_id: str, outcome: str, reason: str, expect_worker: Optional[str] = None) -> Optional[str]:
    with db.tx() as c:
        row = c.execute("SELECT * FROM emails WHERE id=?", (email_id,)).fetchone()
        if not row or row["state"] != "in_progress" or (expect_worker and row["worker_id"] != expect_worker):
            return None
        attempts = row["attempts"] + 1
        if attempts >= MAX_ATTEMPTS:
            c.execute("UPDATE emails SET state='failed', attempts=?, error=?, lease_expires_at=NULL WHERE id=?",
                      (attempts, f"gave up after {attempts} attempts; last: {outcome}: {reason}", email_id))
            db.event("email_failed", f"ALERT: email #{email_id} failed after {attempts} attempts ({outcome})", level="error",
                     worker_id=worker_id, email_id=email_id, c=c)
            new = "failed"
        else:
            c.execute("UPDATE emails SET state='waiting', worker_id=NULL, attempts=?, error=?, lease_expires_at=NULL WHERE id=?",
                      (attempts, f"{outcome}: {reason}", email_id))
            db.event("email_requeued", f"Email #{email_id} back to waiting ({outcome}: {reason}); attempt {attempts}/{MAX_ATTEMPTS}",
                     level="warn", worker_id=worker_id, email_id=email_id, c=c)
            new = "waiting"
        c.execute("UPDATE workers SET current_email_id=NULL WHERE id=? AND current_email_id=?", (worker_id, email_id))
        return new


def reap_expired(db: DB) -> list[tuple[int, str]]:
    now = time.time()
    with db.conn() as c:
        rows = c.execute("SELECT id, worker_id FROM emails WHERE state='in_progress' AND lease_expires_at<?", (now,)).fetchall()
    return [(r["id"], s) for r in rows if (s := requeue(db, r["id"], r["worker_id"], "lease_expired", "lease expired"))]
