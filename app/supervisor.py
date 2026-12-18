"""Supervisor: keeps the worker fleet alive with nobody watching.

DEAD   process gone/zombie, or no heartbeat for DEAD_AFTER_S  -> mark stopped, requeue its email, restart it
STUCK  heartbeat fine but no progress for STUCK_AFTER_S       -> kill it, requeue, restart (an LLM call in flight
       is covered by the generous STUCK_AFTER_S; real work calls heartbeat(progress=True) every step)
It also returns emails whose lease expired to the queue.
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from typing import Optional

import psutil

from app import queue
from app.config import get_settings
from app.db import DB


class Supervisor:
    def __init__(self, db: DB, restart_delay_s: float = 2.0):
        self.db, self.restart_delay_s = db, restart_delay_s
        self.procs: dict[str, subprocess.Popen] = {}
        self._pending: dict[str, float] = {}
        self._last_progress: dict[str, tuple[int, float]] = {}
        self._task: Optional[asyncio.Task] = None

    def spawn(self, worker_id: str) -> None:
        self.procs[worker_id] = subprocess.Popen([sys.executable, "-m", "app.worker", "--id", worker_id],
                                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def kill_pid(self, pid: Optional[int]) -> None:
        if not pid:
            return
        try:
            p = psutil.Process(pid)
            for ch in p.children(recursive=True):
                ch.kill()
            p.kill()
        except psutil.NoSuchProcess:
            pass

    @staticmethod
    def _alive(pid: Optional[int]) -> bool:
        try:
            return bool(pid) and psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
        except psutil.NoSuchProcess:
            return False

    def check_once(self) -> list[str]:
        s, now, actions = get_settings(), time.time(), []
        for p in self.procs.values():
            p.poll()
        for email_id, state in queue.reap_expired(self.db):
            actions.append(f"lease_expired:{email_id}->{state}")
        for w in self.db.list_workers():
            if w["state"] == "stopped":
                continue
            wid, reason = w["id"], None
            alive = self._alive(w["pid"])
            if not alive:
                reason = "process is gone"
            elif now - (w["last_heartbeat"] or 0) > s.dead_after_s:
                reason = f"no heartbeat for {now - (w['last_heartbeat'] or 0):.0f}s"
            if reason is None and w["state"] == "working":
                last = self._last_progress.get(wid)
                if last is None or last[0] != w["progress_counter"]:
                    self._last_progress[wid] = (w["progress_counter"], now)
                elif now - last[1] > s.stuck_after_s:
                    self.db.event("worker_stuck", f"{wid} is alive but made no progress for {now - last[1]:.0f}s - killing it",
                                  level="warn", worker_id=wid)
                    self.kill_pid(w["pid"])
                    reason = "stuck (no progress)"
            if reason:
                self._recover(w, reason)
                actions.append(f"recovered:{wid}:{reason}")
        for wid, due in list(self._pending.items()):
            if now >= due:
                del self._pending[wid]
                self.spawn(wid)
                self.db.event("worker_restarted", f"Supervisor restarted {wid}", worker_id=wid)
                actions.append(f"restarted:{wid}")
        return actions

    def _recover(self, w: dict, reason: str) -> None:
        wid = w["id"]
        with self.db.tx() as c:
            c.execute("UPDATE workers SET state='stopped', current_email_id=NULL WHERE id=?", (wid,))
            self.db.event("worker_stopped", f"{wid} stopped ({reason})", level="error", worker_id=wid, c=c)
        with self.db.conn() as c:
            held = [r["id"] for r in c.execute("SELECT id FROM emails WHERE state='in_progress' AND worker_id=?", (wid,))]
        for email_id in held:
            queue.requeue(self.db, email_id, wid, "worker_dead", reason, expect_worker=wid)
        self._last_progress.pop(wid, None)
        self._pending[wid] = time.time() + self.restart_delay_s

    async def run(self) -> None:
        while True:
            try:
                await asyncio.to_thread(self.check_once)
            except Exception:  # noqa: BLE001 - the supervisor must never die
                pass
            await asyncio.sleep(1)

    def start(self) -> None:
        self._task = asyncio.create_task(self.run())

    def stop(self) -> None:
        if self._task:
            self._task.cancel()
        for p in self.procs.values():
            p.terminate()
