import json

from fastapi.testclient import TestClient

from app import main


def client():
    main.state.clear()
    return TestClient(main.app)


def test_health_and_manual_email_roundtrip(monkeypatch):
    monkeypatch.setenv("WORKERS", "1")
    with client() as c:
        assert c.get("/api/health").json()["llm"] == "offline-demo-model"
        eid = c.post("/api/emails", json={"sender": "A <a@x.com>", "subject": "Refund please", "body": "How do I return my order and get a refund?"}).json()["id"]
        from tests.conftest import wait_for
        wait_for(lambda: c.get(f"/api/emails/{eid}").json()["state"] in ("done", "escalated"), 40)
        e = c.get(f"/api/emails/{eid}").json()
        assert e["category"] == "refund" and e["draft"] and e["sources"]


def test_panel_contract_shape(monkeypatch):
    monkeypatch.setenv("WORKERS", "0")
    with client() as c:
        c.post("/api/demo/inject?count=3")
        body = c.get("/api/panel/status").json()
        assert {"workers", "jobs", "events"} <= set(body)
        assert len(body["jobs"]) == 3 and body["jobs"][0]["state"] == "waiting"
        assert set(body["jobs"][0]) >= {"id", "title", "state", "worker_id", "claimed_at", "attempts", "result_summary", "error"}


def test_panel_stream_sends_a_status_event(monkeypatch):
    monkeypatch.setenv("WORKERS", "0")
    with client() as c:
        with c.stream("GET", "/api/panel/stream") as r:
            line = next(l for l in r.iter_lines() if l.startswith("data:"))
            assert "workers" in json.loads(line[5:])


def test_panel_counts_worker_restarts(monkeypatch):
    monkeypatch.setenv("WORKERS", "0")
    with client() as c:
        from app import queue
        queue.register_worker(main._db(), "w1", 111)
        assert c.get("/api/panel/status").json()["workers"][0]["restarts"] == 0
        queue.register_worker(main._db(), "w1", 222)   # the same worker coming back = one restart
        assert c.get("/api/panel/status").json()["workers"][0]["restarts"] == 1
