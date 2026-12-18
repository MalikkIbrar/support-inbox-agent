"""A worker process: pulls emails, runs the agent, beats a heartbeat from its own thread.

    python -m app.worker --id worker-1

Because the heartbeat runs on a separate thread, a hung agent call shows up as "alive but no progress" (STUCK),
while a killed process stops beating entirely (DEAD). The supervisor tells the two apart.
"""
from __future__ import annotations

import argparse
import os
import threading
import time
import traceback

from app import queue
from app.agent import process_email
from app.config import get_settings
from app.db import DB
from app.kb import KnowledgeBase
from app.llm import get_llm


def run(worker_id: str, max_emails: int | None = None) -> None:
    s = get_settings()
    db, kb, llm = DB(s.db_path), KnowledgeBase.load(s.kb_dir), get_llm()
    queue.register_worker(db, worker_id, os.getpid())
    current: dict = {"id": None}
    stop = threading.Event()

    def beat() -> None:
        while not stop.is_set():
            try:
                queue.heartbeat(db, worker_id, current["id"], s.lease_s)
            except Exception:  # noqa: BLE001 - DB briefly busy; next beat retries
                pass
            stop.wait(s.heartbeat_s)

    threading.Thread(target=beat, daemon=True).start()
    done = 0
    try:
        while max_emails is None or done < max_emails:
            email = queue.claim(db, worker_id, s.lease_s)
            if not email:
                time.sleep(0.3)
                continue
            current["id"] = email["id"]
            try:
                _hang_if_requested(email)
                queue.heartbeat(db, worker_id, email["id"], s.lease_s, progress=True)   # read + classify
                time.sleep(s.work_delay_s / 2)
                result = process_email(email, kb, llm)
                queue.heartbeat(db, worker_id, email["id"], s.lease_s, progress=True)   # retrieved + drafted
                time.sleep(s.work_delay_s / 2)
                queue.finish(db, worker_id, email["id"], result)
                done += 1
            except Exception as exc:  # noqa: BLE001 - report, never crash the worker
                queue.fail(db, worker_id, email["id"], f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=2)}")
            finally:
                current["id"] = None
    finally:
        stop.set()


def _hang_if_requested(email: dict) -> None:
    """Demo hook: an email whose subject contains [[HANG]] freezes the worker on its first attempt."""
    if "[[HANG]]" in email["subject"] and email["attempts"] == 0:
        time.sleep(10_000)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", required=True)
    run(ap.parse_args().id)
