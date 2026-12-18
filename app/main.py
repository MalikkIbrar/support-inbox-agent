"""FastAPI app: inbox API + the live Panel (SSE) + a tiny static frontend. Run: uvicorn app.main:app"""
from __future__ import annotations

import asyncio
import json
import random
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.config import get_settings
from app.db import DB
from app.llm import get_llm
from app.supervisor import Supervisor

ROOT = Path(__file__).resolve().parent.parent
state: dict = {}


def _db() -> DB:
    if "db" not in state:
        state["db"] = DB(get_settings().db_path)
    return state["db"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    db = _db()
    sup = Supervisor(db)
    state["sup"] = sup
    for i in range(s.workers):
        sup.spawn(f"worker-{i + 1}")
    sup.start()
    yield
    sup.stop()


app = FastAPI(title="Support Inbox Agent", version="1.0.0", lifespan=lifespan)


class NewEmail(BaseModel):
    sender: str
    subject: str
    body: str


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "llm": get_llm().name, "workers": len(_db().list_workers())}


@app.post("/api/emails")
def add_email(e: NewEmail) -> dict:
    return {"id": _db().add_email(e.sender, e.subject, e.body)}


@app.get("/api/emails")
def list_emails() -> list[dict]:
    return _db().list_emails()


@app.get("/api/emails/{email_id}")
def get_email(email_id: int) -> dict:
    e = _db().get_email(email_id)
    if not e:
        raise HTTPException(404, "no such email")
    return e


def _samples() -> list[dict]:
    return json.loads((ROOT / "data" / "sample_emails.json").read_text(encoding="utf-8"))


@app.post("/api/demo/inject")
def inject(count: int = 5) -> dict:
    """Drop demo emails (from data/sample_emails.json, fictional) into the inbox."""
    ids = [_db().add_email(**e) for e in random.sample(_samples(), min(count, len(_samples())))]
    return {"ids": ids}


@app.post("/api/demo/hang-next")
def hang_next() -> dict:
    """Queue an email that freezes whichever worker takes it (first attempt) - shows STUCK detection + recovery."""
    return {"id": _db().add_email("demo@example.com", "[[HANG]] Where is my order?", "Tracking has not updated for days, where is my package?")}


@app.post("/api/demo/kill-worker")
def kill_worker(worker_id: str | None = None) -> dict:
    """Chaos button: kill -9 a worker process. The supervisor must notice and recover with no human action."""
    ws = [w for w in _db().list_workers() if w["state"] != "stopped"]
    if worker_id:
        ws = [w for w in ws if w["id"] == worker_id]
    if not ws:
        raise HTTPException(404, "no live worker")
    victim = next((w for w in ws if w["state"] == "working"), ws[0])
    state["sup"].kill_pid(victim["pid"])
    return {"killed": victim["id"], "pid": victim["pid"]}


# ── Panel contract (same shape as Foreman / Scrivio) ─────────────────────────────────────────────
def panel_snapshot() -> dict:
    db, s, now = _db(), get_settings(), time.time()
    workers = []
    for w in db.list_workers():
        st = w["state"]
        if st != "stopped" and now - (w["last_heartbeat"] or 0) > s.dead_after_s:
            st = "stopped"
        workers.append({"id": w["id"], "type": "support-agent", "state": st, "current_job_id": str(w["current_email_id"]) if w["current_email_id"] else None,
                        "last_heartbeat": w["last_heartbeat"], "rate_limit_reset_at": None,
                        "processed": w["processed"], "restarts": max(0, w["restarts"] - 1)})
    jobs = []
    for e in db.list_emails(100):
        outcome = {"done": "reply drafted", "escalated": "escalated to human"}.get(e["state"])
        jobs.append({"id": str(e["id"]), "title": e["subject"], "state": "done" if e["state"] == "escalated" else e["state"],
                     "worker_id": e["worker_id"], "claimed_at": e["claimed_at"], "attempts": e["attempts"],
                     "result_summary": (f"{outcome} ({e['category']}, {e['confidence']:.2f})" if outcome else None), "error": e["error"],
                     "category": e["category"], "confidence": e["confidence"], "outcome": e["state"], "sender": e["sender"]})
    return {"workers": workers, "jobs": jobs, "events": db.recent_events(50),
            "llm": get_llm().name}


@app.get("/api/panel/status")
def panel_status() -> dict:
    return panel_snapshot()


@app.get("/api/panel/stream")
async def panel_stream(request: Request) -> StreamingResponse:
    async def gen():
        last, sent = None, 0.0
        loop = asyncio.get_event_loop()
        while not await request.is_disconnected():
            snap = await asyncio.to_thread(panel_snapshot)
            key = json.dumps([[w["id"], w["state"], w["current_job_id"], w["processed"]] for w in snap["workers"]]
                             + [[j["id"], j["state"]] for j in snap["jobs"]] + [snap["events"][-1]["id"] if snap["events"] else 0])
            now = loop.time()
            if key != last or now - sent > 1.0:   # 1 s beat keeps heartbeat ages live in the browser
                last, sent = key, now
                yield f"event: status\ndata: {json.dumps(snap)}\n\n"
            await asyncio.sleep(0.4)
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


app.mount("/", StaticFiles(directory=str(ROOT / "web"), html=True), name="web")
