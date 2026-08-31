"""
FastAPI app: health check, manual trigger, small read-only introspection.

Run with:  uvicorn app.main:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.db import crud
from app.db.session import init_db, session_scope
from app.formatter import format_job
from app.logging_config import get_logger, setup_logging
from app.pipeline import run_pipeline
from app.scheduler import next_run_time, shutdown_scheduler, start_scheduler
from app.sources import build_sources
from app.telegram_bot import get_poster

setup_logging()
logger = get_logger(__name__)

APP_STARTED_AT = datetime.now(timezone.utc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Startup: DB + Telegram check + scheduler. Shutdown: stop cleanly."""
    settings = get_settings()
    logger.info("Starting EthioJobs AI (dry_run=%s)", settings.dry_run)
    init_db()

    if settings.telegram_configured:
        try:
            info = await get_poster().verify()
            logger.info("Telegram check: %s", info)
        except Exception as exc:  # noqa: BLE001 - never block startup
            logger.warning("Telegram verification failed: %s", exc)
    else:
        logger.warning("TELEGRAM_BOT_TOKEN / TELEGRAM_CHANNEL_ID missing - posting disabled")

    start_scheduler()
    try:
        yield
    finally:
        shutdown_scheduler()
        await get_poster().close()
        logger.info("EthioJobs AI stopped")


app = FastAPI(
    title="EthioJobs AI",
    description="Automated Ethiopian job-posting pipeline for @ethio_freelancer_jobs",
    version="1.0.0",
    lifespan=lifespan,
)


# ---------------------------------------------------------------------------
# Auth for mutating endpoints
# ---------------------------------------------------------------------------


def require_admin(x_admin_token: str | None = Header(default=None)) -> None:
    """If ADMIN_TOKEN is set, the manual endpoints require it."""
    settings = get_settings()
    if not settings.admin_token:
        return
    if x_admin_token != settings.admin_token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or missing X-Admin-Token header")


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.get("/", tags=["meta"])
async def root() -> dict:
    settings = get_settings()
    return {
        "service": "EthioJobs AI",
        "channel": settings.channel_username,
        "poll_interval_minutes": settings.poll_interval_minutes,
        "docs": "/docs",
        "health": "/health",
    }


@app.get("/health", tags=["meta"])
async def health() -> JSONResponse:
    """Reports last successful run time and job counts."""
    settings = get_settings()
    with session_scope() as session:
        counts = crud.job_counts(session)
        last_ok = crud.last_successful_run(session)
        last = crud.last_run(session)
        posted_24h = crud.posted_since(session, datetime.utcnow() - timedelta(hours=24))

    last_success_at = last_ok.finished_at.isoformat() + "Z" if last_ok and last_ok.finished_at else None
    upcoming = next_run_time()

    stale_after = timedelta(minutes=max(5, settings.poll_interval_minutes) * 3)
    healthy = last_ok is not None and (
        datetime.utcnow() - last_ok.finished_at < stale_after if last_ok.finished_at else False
    )
    # A freshly started instance has not run yet - don't report it as unhealthy.
    if last_ok is None and datetime.now(timezone.utc) - APP_STARTED_AT < timedelta(minutes=5):
        healthy = True

    body = {
        "status": "ok" if healthy else "degraded",
        "started_at": APP_STARTED_AT.isoformat(),
        "dry_run": settings.dry_run,
        "telegram_configured": settings.telegram_configured,
        "scheduler_running": upcoming is not None,
        "next_run_at": upcoming.isoformat() if upcoming else None,
        "last_successful_run_at": last_success_at,
        "last_run": {
            "id": last.id,
            "ok": last.ok,
            "started_at": last.started_at.isoformat() + "Z" if last.started_at else None,
            "fetched": last.fetched_count,
            "new": last.new_count,
            "duplicates": last.duplicate_count,
            "filtered": last.filtered_count,
            "posted": last.posted_count,
            "errors": last.error_count,
            "message": last.message,
        }
        if last
        else None,
        "counts": {**counts, "posted_last_24h": posted_24h},
    }
    return JSONResponse(body, status_code=200 if healthy else 503)


@app.post("/run", tags=["operations"], dependencies=[Depends(require_admin)])
async def trigger_run() -> dict:
    """Manually trigger one pipeline run (fetch + post)."""
    stats = await run_pipeline()
    return {"triggered": True, **stats.as_dict()}


@app.post("/ingest", tags=["operations"], dependencies=[Depends(require_admin)])
async def trigger_ingest() -> dict:
    """Collect and store jobs without publishing anything."""
    from app.pipeline import RunStats, ingest

    stats = RunStats()
    await asyncio.to_thread(ingest, stats)
    return {"triggered": True, **stats.as_dict()}


@app.get("/sources", tags=["operations"])
async def list_sources() -> dict:
    return {"sources": [s.name for s in build_sources()]}


@app.get("/jobs", tags=["operations"])
async def list_jobs(limit: int = 20, pending_only: bool = False) -> dict:
    """Recent jobs, newest first."""
    limit = max(1, min(limit, 100))
    with session_scope() as session:
        if pending_only:
            jobs = crud.get_unposted_jobs(session, limit)
        else:
            from sqlalchemy import select

            from app.db.models import Job

            jobs = list(
                session.scalars(select(Job).order_by(Job.id.desc()).limit(limit)).all()
            )
        return {
            "count": len(jobs),
            "jobs": [
                {
                    "id": j.id,
                    "title": j.title,
                    "company": j.company,
                    "job_type": j.job_type,
                    "location": j.location,
                    "deadline": j.deadline.isoformat() if j.deadline else None,
                    "source_name": j.source_name,
                    "source_url": j.source_url,
                    "posted_at": j.posted_at.isoformat() + "Z" if j.posted_at else None,
                    "posted_message_id": j.posted_message_id,
                }
                for j in jobs
            ],
        }


@app.get("/jobs/{job_id}/preview", tags=["operations"])
async def preview_job(job_id: int) -> dict:
    """Render a job with the channel template without posting it."""
    from app.db.models import Job

    with session_scope() as session:
        job = session.get(Job, job_id)
        if job is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"Job {job_id} not found")
        return {"id": job.id, "parse_mode": get_settings().telegram_parse_mode, "text": format_job(job)}


@app.get("/runs", tags=["operations"])
async def list_runs(limit: int = 10) -> dict:
    with session_scope() as session:
        runs = crud.recent_runs(session, max(1, min(limit, 50)))
        return {
            "runs": [
                {
                    "id": r.id,
                    "ok": r.ok,
                    "started_at": r.started_at.isoformat() + "Z" if r.started_at else None,
                    "finished_at": r.finished_at.isoformat() + "Z" if r.finished_at else None,
                    "fetched": r.fetched_count,
                    "new": r.new_count,
                    "duplicates": r.duplicate_count,
                    "filtered": r.filtered_count,
                    "posted": r.posted_count,
                    "errors": r.error_count,
                    "message": r.message,
                }
                for r in runs
            ]
        }


if __name__ == "__main__":  # pragma: no cover - local convenience
    import uvicorn

    settings = get_settings()
    uvicorn.run("app.main:app", host=settings.api_host, port=settings.api_port, reload=False)
