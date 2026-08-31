"""
APScheduler wiring.

A single AsyncIOScheduler job runs the pipeline every
`POLL_INTERVAL_MINUTES`. `max_instances=1` + `coalesce=True` guarantee runs
never overlap even if one takes longer than the interval.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.config import get_settings
from app.logging_config import get_logger
from app.pipeline import run_pipeline

logger = get_logger(__name__)

JOB_ID = "ethiojobs_pipeline"

_scheduler: AsyncIOScheduler | None = None


async def _job_wrapper() -> None:
    """Scheduler-facing wrapper: swallow errors so the job stays scheduled."""
    try:
        await run_pipeline()
    except Exception as exc:  # noqa: BLE001 - APScheduler jobs must not raise
        logger.error("Scheduled pipeline run raised: %s", exc, exc_info=True)


def get_scheduler() -> AsyncIOScheduler:
    global _scheduler
    if _scheduler is None:
        _scheduler = AsyncIOScheduler(
            timezone="UTC",
            job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 300},
        )
    return _scheduler


def start_scheduler() -> AsyncIOScheduler | None:
    """Register the recurring job and start the scheduler."""
    settings = get_settings()
    if not settings.scheduler_enabled:
        logger.warning("SCHEDULER_ENABLED=false - recurring pipeline disabled")
        return None

    scheduler = get_scheduler()
    interval = max(1, settings.poll_interval_minutes)
    first_run = datetime.now(timezone.utc) + timedelta(
        seconds=10 if settings.run_on_startup else interval * 60
    )

    scheduler.add_job(
        _job_wrapper,
        trigger=IntervalTrigger(minutes=interval),
        id=JOB_ID,
        name="EthioJobs ingestion + posting pipeline",
        next_run_time=first_run,
        replace_existing=True,
    )
    scheduler.start()
    logger.info(
        "Scheduler started: every %d minute(s), first run at %s UTC",
        interval, first_run.strftime("%Y-%m-%d %H:%M:%S"),
    )
    return scheduler


def shutdown_scheduler() -> None:
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("Scheduler stopped")
    _scheduler = None


def next_run_time() -> datetime | None:
    scheduler = _scheduler
    if scheduler is None or not scheduler.running:
        return None
    job = scheduler.get_job(JOB_ID)
    return job.next_run_time if job else None
