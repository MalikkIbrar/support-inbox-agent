"""The 24/7 promise, with real processes: kill -9 and hang a worker, nobody touches anything."""
import pytest

from app.supervisor import Supervisor
from tests.conftest import wait_for

pytestmark = pytest.mark.slow


@pytest.fixture
def sup(db):
    s = Supervisor(db, restart_delay_s=0.5)
    yield s
    for w in db.list_workers():
        s.kill_pid(w["pid"])
    for p in s.procs.values():
        p.kill()


def test_killed_worker_is_detected_restarted_and_its_email_finished(db, sup):
    ids = [db.add_email("a@example.com", f"Where is my order {i}?", "tracking has not updated for days") for i in range(4)]
    sup.spawn("worker-1")
    wait_for(lambda: db.get_email(ids[0])["state"] == "in_progress", 20)
    victim = db.list_workers()[0]
    sup.kill_pid(victim["pid"])                                   # kill -9
    wait_for(lambda: any(e["kind"] == "worker_stopped" for e in db.recent_events(50)), 15, tick=sup.check_once)
    wait_for(lambda: any(e["kind"] == "worker_restarted" for e in db.recent_events(50)), 15, tick=sup.check_once)
    wait_for(lambda: all(db.get_email(i)["state"] in ("done", "escalated") for i in ids), 60, tick=sup.check_once)
    assert max(db.get_email(i)["attempts"] for i in ids) >= 1     # the interrupted email was retried, not lost


def test_hung_worker_is_detected_as_stuck_killed_and_recovered(db, sup):
    hang = db.add_email("a@example.com", "[[HANG]] Where is my order?", "tracking has not updated for days")
    sup.spawn("worker-1")
    wait_for(lambda: db.get_email(hang)["state"] == "done", 60, tick=sup.check_once)
    kinds = [e["kind"] for e in db.recent_events(100)]
    assert "worker_stuck" in kinds and "worker_restarted" in kinds
    assert db.get_email(hang)["attempts"] == 1
