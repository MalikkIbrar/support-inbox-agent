"""All settings come from environment variables (see .env.example). No secrets live in code."""
import os
from dataclasses import dataclass, field


def _f(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


def _env(name: str, default: str):
    return field(default_factory=lambda: os.environ.get(name, default))


def _num(name: str, default: float):
    return field(default_factory=lambda: _f(name, default))


@dataclass(frozen=True)
class Settings:
    """Every field is read from the environment when Settings() is built (so tests and containers can override)."""
    db_path: str = _env("DB_PATH", "data/inbox.db")
    heartbeat_s: float = _num("HEARTBEAT_S", 1)
    dead_after_s: float = _num("DEAD_AFTER_S", 5)
    stuck_after_s: float = _num("STUCK_AFTER_S", 30)
    lease_s: float = _num("LEASE_S", 30)
    work_delay_s: float = _num("WORK_DELAY_S", 1.2)
    escalate_below: float = _num("ESCALATE_BELOW", 0.55)
    workers: int = field(default_factory=lambda: int(_f("WORKERS", 1)))
    anthropic_key: str = _env("ANTHROPIC_API_KEY", "")
    llm_model: str = _env("LLM_MODEL", "claude-sonnet-5-5")
    kb_dir: str = _env("KB_DIR", "data/kb")


def get_settings() -> Settings:
    return Settings()
