"""Database access helpers. All persistence goes through this module."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Job, RunLog, utcnow
from app.logging_config import get_logger

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------


def get_by_source_external_id(session: Session, source_name: str, external_id: str) -> Job | None:
    """Primary dedupe lookup."""
    stmt = select(Job).where(Job.source_name == source_name, Job.external_id == external_id)
    return session.scalars(stmt).first()


def get_by_content_hash(session: Session, content_hash: str) -> Job | None:
    """Catches identical reposts coming from a different source."""
    return session.scalars(select(Job).where(Job.content_hash == content_hash)).first()


def get_recent_fingerprints(session: Session, days: int = 60) -> list[tuple[int, str, str]]:
    """
    Return (id, fingerprint, content_hash) for recently seen jobs.

    Used by the fuzzy matcher; kept small on purpose so it stays cheap.
    """
    cutoff = utcnow() - timedelta(days=days)
    stmt = select(Job.id, Job.fingerprint, Job.content_hash).where(Job.created_at >= cutoff)
    return [(row[0], row[1] or "", row[2] or "") for row in session.execute(stmt).all()]


def insert_job(session: Session, values: dict) -> Job:
    """Insert a new job row and flush so the caller gets an id."""
    job = Job(**values)
    session.add(job)
    session.flush()
    return job


def count_company_jobs(session: Session, company: str) -> int:
    """How many jobs from this company we have already stored."""
    if not company:
        return 0
    stmt = select(func.count(Job.id)).where(func.lower(Job.company) == company.strip().lower())
    return int(session.scalar(stmt) or 0)


def get_unposted_jobs(session: Session, limit: int) -> list[Job]:
    """Oldest-first queue of jobs waiting to be published."""
    stmt = (
        select(Job)
        .where(Job.posted_at.is_(None))
        .order_by(Job.created_at.asc(), Job.id.asc())
        .limit(limit)
    )
    return list(session.scalars(stmt).all())


def mark_posted(session: Session, job_id: int, message_id: int | None) -> None:
    job = session.get(Job, job_id)
    if job is None:
        return
    job.posted_at = utcnow()
    job.posted_message_id = message_id
    job.last_error = None


def mark_post_failure(session: Session, job_id: int, error: str) -> None:
    job = session.get(Job, job_id)
    if job is None:
        return
    job.post_attempts = (job.post_attempts or 0) + 1
    job.last_error = error[:2000]


def job_counts(session: Session) -> dict[str, int]:
    total = int(session.scalar(select(func.count(Job.id))) or 0)
    posted = int(session.scalar(select(func.count(Job.id)).where(Job.posted_at.is_not(None))) or 0)
    return {"total_jobs": total, "posted_jobs": posted, "pending_jobs": total - posted}


# ---------------------------------------------------------------------------
# Run logs
# ---------------------------------------------------------------------------


def start_run(session: Session) -> RunLog:
    run = RunLog(started_at=utcnow())
    session.add(run)
    session.flush()
    return run


def finish_run(session: Session, run_id: int, **fields) -> None:
    run = session.get(RunLog, run_id)
    if run is None:
        return
    for key, value in fields.items():
        if hasattr(run, key):
            setattr(run, key, value)
    run.finished_at = utcnow()


def last_successful_run(session: Session) -> RunLog | None:
    stmt = (
        select(RunLog)
        .where(RunLog.ok.is_(True))
        .order_by(RunLog.finished_at.desc().nulls_last(), RunLog.id.desc())
        .limit(1)
    )
    return session.scalars(stmt).first()


def last_run(session: Session) -> RunLog | None:
    return session.scalars(select(RunLog).order_by(RunLog.id.desc()).limit(1)).first()


def recent_runs(session: Session, limit: int = 10) -> list[RunLog]:
    return list(session.scalars(select(RunLog).order_by(RunLog.id.desc()).limit(limit)).all())


def posted_since(session: Session, since: datetime) -> int:
    stmt = select(func.count(Job.id)).where(Job.posted_at.is_not(None), Job.posted_at >= since)
    return int(session.scalar(stmt) or 0)
