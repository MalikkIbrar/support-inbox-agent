import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    """Isolated DB + fast timers + offline model for every test (child processes inherit these)."""
    monkeypatch.setenv("DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("KB_DIR", os.path.abspath("data/kb"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    for k, v in {"WORK_DELAY_S": "0.2", "HEARTBEAT_S": "0.3", "DEAD_AFTER_S": "2", "STUCK_AFTER_S": "3", "LEASE_S": "20"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("PYTHONPATH", os.path.abspath("."))
    return tmp_path


@pytest.fixture
def db():
    from app.config import get_settings
    from app.db import DB
    return DB(get_settings().db_path)


def wait_for(pred, timeout=30.0, tick=None):
    import time
    end = time.time() + timeout
    while time.time() < end:
        if tick:
            tick()
        v = pred()
        if v:
            return v
        time.sleep(0.2)
    raise AssertionError("condition not met in %.0fs" % timeout)
