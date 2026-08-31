"""Shared pytest fixtures: isolated in-memory-ish DB per test module."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

# Keep tests fully offline and deterministic.
os.environ.setdefault("DRY_RUN", "true")
os.environ.setdefault("SCHEDULER_ENABLED", "false")
os.environ.setdefault("SOURCE_RSS_FEEDS", "")
os.environ.setdefault("SOURCE_API_JSON", "[]")
os.environ.setdefault("KEYWORD_BLOCKLIST", "")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "0:test")


@pytest.fixture()
def db_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A fresh SQLite database per test."""
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+pysqlite:///{db_file}")
    monkeypatch.setenv("SOURCE_CSV_PATHS", str(tmp_path / "none.csv"))

    from app import config
    from app.db import session as db_session_module

    config.reload_settings()
    db_session_module.reset_engine()
    db_session_module.init_db()

    session = db_session_module.get_session_factory()()
    try:
        yield session
    finally:
        session.close()
        db_session_module.reset_engine()
        config.reload_settings()
