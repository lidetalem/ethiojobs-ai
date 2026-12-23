from __future__ import annotations

import asyncio
from contextlib import contextmanager
from datetime import date
from types import SimpleNamespace

from app import pipeline
from app.db import crud
from app.telegram_bot import SendResult


def test_dry_run_does_not_mark_job_as_posted(db_session, monkeypatch):
    values = {
        "title": "Python Developer",
        "company": "Example PLC",
        "is_company_verified": False,
        "company_jobs_posted_count": 1,
        "job_type": "Full-time",
        "location": "Addis Ababa",
        "salary_text": "Negotiable",
        "deadline": date(2027, 1, 31),
        "description": "Build Python services.",
        "source_name": "test",
        "source_url": "https://example.com/jobs/1",
        "external_id": "1",
        "content_hash": "abc123",
        "fingerprint": "python developer|example plc",
    }
    job = crud.insert_job(db_session, values)
    db_session.commit()

    @contextmanager
    def session_scope():
        yield db_session

    class FakePoster:
        async def send_message(self, _text):
            return SendResult(ok=True, message_id=None, dry_run=True)

    settings = SimpleNamespace(
        posts_per_run=1, telegram_configured=False, dry_run=True,
        seconds_between_posts=0,
    )
    monkeypatch.setattr(pipeline, "get_settings", lambda: settings)
    monkeypatch.setattr(pipeline, "session_scope", session_scope)
    monkeypatch.setattr(pipeline, "get_poster", lambda: FakePoster())

    stats = pipeline.RunStats()
    asyncio.run(pipeline.publish(stats))

    db_session.refresh(job)
    assert job.posted_at is None
    assert job.posted_message_id is None
    assert stats.posted == 0
    assert stats.dry_run == 1
    assert stats.errors == 0
