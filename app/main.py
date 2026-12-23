"""
FastAPI app: health check, manual trigger, small read-only introspection.

Run with:  uvicorn app.main:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.responses import HTMLResponse, JSONResponse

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


@app.get("/dashboard", response_class=HTMLResponse, tags=["meta"])
async def dashboard() -> HTMLResponse:
    """Read-only dashboard for job counts, recent listings, and pipeline runs."""
    page = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>EthioJobs AI Dashboard</title><style>
:root{color-scheme:dark;--bg:#0b1220;--panel:#111c2e;--line:#26364e;--muted:#9aabc2;--text:#edf4ff;--green:#43c58a}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 system-ui,sans-serif}
main{max-width:1100px;margin:auto;padding:30px 18px}header{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:22px}
h1{margin:0;font-size:25px}h2{font-size:18px;margin:0 0 12px}.muted,small{color:var(--muted)}
button{border:0;border-radius:9px;padding:10px 14px;background:#16865c;color:white;cursor:pointer}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(155px,1fr));gap:12px}.card{background:var(--panel);border:1px solid var(--line);border-radius:13px;padding:16px;margin-bottom:14px}
.metric{font-size:27px;font-weight:700;margin-top:5px}.pill{display:inline-block;border-radius:20px;padding:3px 10px;background:#173c30;color:#9af0c0}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:9px 8px;border-bottom:1px solid var(--line)}th{color:var(--muted)}
a{color:#8ac7ff}.scroll{overflow:auto}#error{color:#ffaaa0;white-space:pre-wrap;margin-bottom:12px}
</style></head><body><main>
<header><div><h1>EthioJobs AI</h1><small>Operations dashboard · @ethio_freelancer_jobs</small></div><button id="refresh">Refresh</button></header>
<div id="error"></div><section class="grid">
<div class="card"><div class="muted">Service status</div><div class="metric" id="status">Loading…</div></div>
<div class="card"><div class="muted">Total jobs</div><div class="metric" id="total">—</div></div>
<div class="card"><div class="muted">Pending</div><div class="metric" id="pending">—</div></div>
<div class="card"><div class="muted">Posted</div><div class="metric" id="posted">—</div></div>
<div class="card"><div class="muted">Posted in 24h</div><div class="metric" id="recent">—</div></div>
</section>
<section class="card"><h2>Recent jobs</h2><div class="scroll"><table><thead><tr><th>Job</th><th>Company</th><th>Source</th><th>State</th></tr></thead><tbody id="jobs"><tr><td colspan="4">Loading…</td></tr></tbody></table></div></section>
<section class="card"><h2>Recent pipeline runs</h2><div class="scroll"><table><thead><tr><th>Started</th><th>Fetched</th><th>New</th><th>Posted</th><th>Errors</th><th>Result</th></tr></thead><tbody id="runs"><tr><td colspan="6">Loading…</td></tr></tbody></table></div></section>
<footer class="muted"><small>Read-only monitoring · <a href="/docs">API documentation</a> · Refreshes every 60 seconds</small></footer>
</main><script>
const $=id=>document.getElementById(id);
function addCell(row,value){const cell=document.createElement("td");cell.textContent=value??"—";row.appendChild(cell)}
async function refresh(){
  $("error").textContent="";
  try{
    const [h,j,r]=await Promise.all([fetch("/health").then(x=>x.json()),fetch("/jobs?limit=12").then(x=>x.json()),fetch("/runs?limit=8").then(x=>x.json())]);
    const c=h.counts||{};
    $("status").textContent=(h.status||"unknown").toUpperCase()+(h.dry_run?" · DRY RUN":"");
    $("total").textContent=c.total_jobs??0;$("pending").textContent=c.pending_jobs??0;
    $("posted").textContent=c.posted_jobs??0;$("recent").textContent=c.posted_last_24h??0;
    const jobs=$("jobs");jobs.replaceChildren();
    (j.jobs||[]).forEach(x=>{const row=document.createElement("tr");const title=document.createElement("td");const link=document.createElement("a");link.href="/jobs/"+x.id+"/preview";link.textContent=x.title;title.appendChild(link);row.appendChild(title);addCell(row,x.company);addCell(row,x.source_name);addCell(row,x.posted_at?"Posted":"Pending");jobs.appendChild(row)});
    if(!jobs.children.length){const row=jobs.insertRow();const cell=row.insertCell();cell.colSpan=4;cell.textContent="No jobs collected yet."}
    const runs=$("runs");runs.replaceChildren();
    (r.runs||[]).forEach(x=>{const row=document.createElement("tr");[x.started_at,x.fetched,x.new,x.posted,x.errors,x.ok?"OK":"Failed"].forEach(v=>addCell(row,v));runs.appendChild(row)});
    if(!runs.children.length){const row=runs.insertRow();const cell=row.insertCell();cell.colSpan=6;cell.textContent="No pipeline runs recorded yet."}
  }catch(error){$("error").textContent="Dashboard refresh failed: "+error.message}
}
$("refresh").addEventListener("click",refresh);refresh();setInterval(refresh,60000);
</script></body></html>"""
    return HTMLResponse(page)


@app.get("/", tags=["meta"])
async def root() -> dict:
    settings = get_settings()
    return {
        "service": "EthioJobs AI",
        "channel": settings.channel_username,
        "poll_interval_minutes": settings.poll_interval_minutes,
        "docs": "/docs",
        "health": "/health",
        "dashboard": "/dashboard",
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
