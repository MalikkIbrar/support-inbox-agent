import threading

from app import queue


def test_claim_is_exclusive(db):
    db.add_email("a@x.com", "s", "b")
    for i in range(6):
        queue.register_worker(db, f"w{i}", pid=1)
    wins, barrier = [], threading.Barrier(6)

    def go(i):
        barrier.wait()
        if queue.claim(db, f"w{i}", 30):
            wins.append(i)
    ts = [threading.Thread(target=go, args=(i,)) for i in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(wins) == 1


def test_expired_lease_requeues_and_old_worker_is_fenced(db):
    eid = db.add_email("a@x.com", "s", "b")
    queue.register_worker(db, "a", pid=1)
    queue.register_worker(db, "b", pid=1)
    queue.claim(db, "a", lease_s=-1)                      # already expired
    assert queue.reap_expired(db) == [(eid, "waiting")]
    assert queue.claim(db, "b", 30)["id"] == eid
    res = {"category": "x", "confidence": 1, "draft": "d", "sources": [], "escalate": False}
    assert queue.finish(db, "a", eid, res) is False        # the old holder cannot overwrite
    assert queue.finish(db, "b", eid, res) is True


def test_three_failures_mark_failed(db):
    eid = db.add_email("a@x.com", "s", "b")
    for n in range(queue.MAX_ATTEMPTS):
        queue.register_worker(db, "w", pid=1)
        assert queue.claim(db, "w", 30)
        out = queue.fail(db, "w", eid, "boom")
    assert out == "failed" and db.get_email(eid)["state"] == "failed"
