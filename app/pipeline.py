"""
The pipeline: fetch -> clean -> filter -> dedupe -> store -> post.

One bad source or one bad record never aborts a run; everything is logged
and a `RunLog` row records the outcome for /health.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from app.config import get_settings
from app.db import crud
from app.db.session import init_db, session_scope
from app.formatter import format_job
from app.logging_config import get_logger
from app.processing.cleaner import clean_draft, passes_filters
from app.processing.dedupe import is_duplicate
from app.sources import build_sources
from app.telegram_bot import get_poster

logger = get_logger(__name__)


@dataclass
class RunStats:
    fetched: int = 0
    new: int = 0
    duplicates: int = 0
    filtered: int = 0
    posted: int = 0
    dry_run: int = 0
    errors: int = 0
    messages: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "fetched": self.fetched,
            "new": self.new,
            "duplicates": self.duplicates,
            "filtered": self.filtered,
            "posted": self.posted,
            "dry_run": self.dry_run,
            "errors": self.errors,
        }


# ---------------------------------------------------------------------------
# Stage 1: ingest
# ---------------------------------------------------------------------------


def ingest(stats: RunStats) -> None:
    """Fetch from all sources, normalize, dedupe and persist new jobs."""
    sources = build_sources()

    for source in sources:
        drafts = source.safe_fetch()
        stats.fetched += len(drafts)

        for draft in drafts:
            try:
                values = clean_draft(draft)
                if values is None:
                    stats.filtered += 1
                    logger.debug("Unusable record from %s", source.name)
                    continue

                keep, reason = passes_filters(values)
                if not keep:
                    stats.filtered += 1
                    logger.debug("Filtered out %r: %s", values["title"], reason)
                    continue

                # Each record gets its own transaction so one failure can't
                # roll back the whole source.
                with session_scope() as session:
                    check = is_duplicate(session, values)
                    if check.is_duplicate:
                        stats.duplicates += 1
                        logger.info(
                            "Duplicate skipped: %r (%s, matched job id=%s)",
                            values["title"], check.reason, check.matched_job_id,
                        )
                        continue

                    values["company_jobs_posted_count"] = (
                        crud.count_company_jobs(session, values["company"]) + 1
                    )
                    job = crud.insert_job(session, values)
                    stats.new += 1
                    logger.info("Stored new job id=%s %r (%s)", job.id, job.title, job.source_name)

            except Exception as exc:  # noqa: BLE001 - never let one record kill the run
                stats.errors += 1
                logger.error("Failed to process a record from %s: %s", source.name, exc, exc_info=True)


# ---------------------------------------------------------------------------
# Stage 2: publish
# ---------------------------------------------------------------------------


async def publish(stats: RunStats) -> None:
    """Post up to `POSTS_PER_RUN` pending jobs to the channel."""
    settings = get_settings()
    if settings.posts_per_run <= 0:
        logger.info("POSTS_PER_RUN is 0 - collection only, nothing published")
        return
    if not settings.telegram_configured and not settings.dry_run:
        logger.warning("Telegram is not configured; skipping publish stage")
        stats.messages.append("telegram not configured")
        return

    with session_scope() as session:
        pending = crud.get_unposted_jobs(session, settings.posts_per_run)
        # Detach plain values so we don't touch the DB while awaiting network I/O.
        queue = [
            {
                "id": job.id,
                "text": format_job(job),
                "title": job.title,
            }
            for job in pending
        ]

    if not queue:
        logger.info("No pending jobs to publish")
        return

    poster = get_poster()
    for index, item in enumerate(queue):
        try:
            result = await poster.send_message(item["text"])
        except Exception as exc:  # noqa: BLE001 - defensive
            result = None
            logger.error("Posting job id=%s failed: %s", item["id"], exc, exc_info=True)

        if result is not None and result.ok and result.dry_run:
            # A dry-run is only a preview. Keep the job pending.
            stats.dry_run += 1
            logger.info(
                "[DRY_RUN] Previewed job id=%s %r; left pending",
                item["id"],
                item["title"],
            )
        else:
            with session_scope() as session:
                if result is not None and result.ok:
                    crud.mark_posted(session, item["id"], result.message_id)
                    stats.posted += 1
                    logger.info("Published job id=%s %r", item["id"], item["title"])
                else:
                    error = result.error if result is not None else "exception while posting"
                    crud.mark_post_failure(session, item["id"], error)
                    stats.errors += 1
                    logger.error("Could not publish job id=%s: %s", item["id"], error)

        if index < len(queue) - 1 and settings.seconds_between_posts > 0:
            await asyncio.sleep(settings.seconds_between_posts)


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------


async def run_pipeline() -> RunStats:
    """Run one full cycle. Safe to call concurrently-ish (guarded by scheduler)."""
    init_db()
    stats = RunStats()

    with session_scope() as session:
        run = crud.start_run(session)
        run_id = run.id

    logger.info("=== Pipeline run #%s started ===", run_id)
    ok = True
    try:
        # Blocking I/O (feeds, CSV, SQLite) goes to a worker thread so the
        # FastAPI event loop stays responsive.
        await asyncio.to_thread(ingest, stats)
        await publish(stats)
    except Exception as exc:  # noqa: BLE001 - record and report, never crash the scheduler
        ok = False
        stats.errors += 1
        stats.messages.append(str(exc))
        logger.error("Pipeline run #%s failed: %s", run_id, exc, exc_info=True)
    finally:
        with session_scope() as session:
            crud.finish_run(
                session,
                run_id,
                ok=ok,
                fetched_count=stats.fetched,
                new_count=stats.new,
                duplicate_count=stats.duplicates,
                filtered_count=stats.filtered,
                posted_count=stats.posted,
                error_count=stats.errors,
                message="; ".join(stats.messages)[:2000] or None,
            )
        logger.info(
            "=== Pipeline run #%s finished: fetched=%d new=%d dupes=%d filtered=%d posted=%d errors=%d ===",
            run_id, stats.fetched, stats.new, stats.duplicates, stats.filtered, stats.posted, stats.errors,
        )
    return stats


def run_pipeline_sync() -> RunStats:
    """Entry point for CLI / GitHub Actions / APScheduler thread executors."""
    return asyncio.run(run_pipeline())
