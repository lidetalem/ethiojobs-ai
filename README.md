# EthioJobs AI

Automated Ethiopian job-posting pipeline for the Telegram channel
**[@ethio_freelancer_jobs](https://t.me/ethio_freelancer_jobs)**, posting through
the bot **@EthioJobsAI_bot**.

It collects job listings from pluggable sources, cleans and normalizes them,
deduplicates against a database of everything ever seen, formats each job into
the channel's post template, and publishes on a schedule — unattended, 24/7.

```
Job sources (RSS / REST API / CSV)
        ↓
Python ingestion layer  (app/sources/*)
        ↓
Processing: clean, normalize, filter, dedupe  (app/processing/*)
        ↓
SQLite via SQLAlchemy: job history + posted status  (app/db/*)
        ↓
Formatter: job record → channel post template  (app/formatter.py)
        ↓
python-telegram-bot → @ethio_freelancer_jobs  (app/telegram_bot.py)
        ↓
APScheduler runs the whole pipeline every N minutes  (app/scheduler.py)
```

---

## What you need to do to run it locally

1. **Install Python 3.11+** and create a virtual environment:

   ```bash
   cd ethiojobs-ai
   python3 -m venv .venv
   source .venv/bin/activate        # Windows: .venv\Scripts\activate
   pip install -r requirements.txt
   ```

2. **Create your `.env`:**

   ```bash
   cp .env.example .env
   ```

3. **Fill in these values in `.env`** (everything else has a working default):

   | Variable | What to put |
   | --- | --- |
   | `TELEGRAM_BOT_TOKEN` | The token @BotFather gave you for `@EthioJobsAI_bot` |
   | `TELEGRAM_CHANNEL_ID` | `@ethio_freelancer_jobs` (or the numeric `-100…` id if the channel is private) |
   | `CHANNEL_USERNAME` | `@ethio_freelancer_jobs` — used in the post footer |
   | `SOURCE_RSS_FEEDS` | Comma-separated job feed URLs (see "Job sources" below) |
   | `SOURCE_API_JSON` | Optional JSON array of REST API sources — leave `[]` to skip |

   The bot must already be an **admin with "Post Messages" permission** in the channel.

4. **Do a safe dry run first** — renders posts to the console, sends nothing:

   ```bash
   python run_once.py --dry-run
   ```

5. **Send one real post** to confirm end-to-end delivery:

   ```bash
   python run_once.py
   ```

6. **Start the always-on service** (FastAPI + scheduler in one process):

   ```bash
   uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```

   Then open <http://localhost:8000/health> and <http://localhost:8000/docs>.

7. **Run the tests** (optional but recommended):

   ```bash
   pytest
   ```

---

## CLI reference

```bash
python run_once.py               # one full cycle: fetch → dedupe → post
python run_once.py --ingest      # collect and store jobs, post nothing
python run_once.py --dry-run     # log the rendered post instead of sending it
python run_once.py --preview     # print the next pending post and exit
```

## HTTP endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Last successful run time, job counts, next run — returns 503 if runs went stale |
| GET | `/` | Service metadata |
| POST | `/run` | Manually trigger one full pipeline run |
| POST | `/ingest` | Collect jobs without posting |
| GET | `/sources` | List active sources |
| GET | `/jobs?limit=20&pending_only=false` | Recent job records |
| GET | `/jobs/{id}/preview` | Render a job with the channel template, without posting |
| GET | `/runs?limit=10` | Recent run history |
| GET | `/docs` | Interactive OpenAPI docs |

If `ADMIN_TOKEN` is set in `.env`, `POST /run` and `POST /ingest` require an
`X-Admin-Token` header with that value.

---

## The post template

Every job renders exactly like this (bold labels, HTML parse mode by default,
all source text escaped so nothing can break Telegram's parser):

```
Job Title: Junior Python Developer

Job Type: On-site, Full-time

Work Location: Bahir Dar, Ethiopia

Salary/Compensation: ETB 18000 per month

Deadline: September 30, 2026

Description:
We are hiring a junior Python developer to work on Django REST APIs…
__________________

Bahir Dar Software House
✅ Verified
1 Job Posted
__________________

From: @ethio_freelancer_jobs #ethiojobs #freelancer #onlinejobs #ethiopianjobs
```

Descriptions are truncated at `DESCRIPTION_MAX_CHARS` (default 550) on a word
boundary with `…`, and there is a hard guard that shrinks the description
further if a post would ever approach Telegram's 4096-character limit.

---

## Job sources

There is no single unified "Ethiopian jobs API", so the ingestion layer is
deliberately pluggable. Three source types ship with the project.

### 1. RSS / Atom (`app/sources/rss_source.py`)

Set `SOURCE_RSS_FEEDS` to a comma-separated list. Anything that emits a feed
works:

- Ethiopian job boards running WordPress / WP Job Manager (`/jobs/feed/`, `/feed/`)
- LinkedIn and Indeed RSS endpoints where still available
- An RSS bridge in front of a public Telegram source channel, e.g.
  `https://rsshub.app/telegram/channel/<channel_name>`
- Remote-job boards with Ethiopia-friendly listings, e.g.
  `https://weworkremotely.com/categories/remote-programming-jobs.rss`

Use `KEYWORD_ALLOWLIST` / `KEYWORD_BLOCKLIST` to keep a broad feed on-topic.

### 2. Generic REST API (`app/sources/api_source.py`)

Configured purely as JSON in `SOURCE_API_JSON` — no code needed for a new API:

```json
[
  {
    "name": "remotive",
    "url": "https://remotive.com/api/remote-jobs?limit=25",
    "items_path": "jobs",
    "mapping": {
      "title": "title",
      "company": "company_name",
      "location": "candidate_required_location",
      "job_type": "job_type",
      "salary_text": "salary",
      "description": "description",
      "source_url": "url",
      "external_id": "id",
      "published_at": "publication_date"
    },
    "headers": { "Accept": "application/json" },
    "max_items": 25
  }
]
```

`items_path` and every mapping value accept dotted paths and list indexes:
`data.results`, `company.name`, `locations.0.city`.

### 3. Manual CSV (`app/sources/csv_source.py`)

Drop rows into `data/manual_jobs.csv` (a working sample is included) and the
next run picks them up. Headers (only `title` is required):

```
title,company,is_company_verified,job_type,location,salary_text,deadline,description,source_url,external_id
```

### How to add a new job source

1. Create `app/sources/my_source.py` and subclass `JobSource`:

   ```python
   from app.sources.base import JobDraft, JobSource

   class MySource(JobSource):
       name = "mysource"

       def fetch(self) -> list[JobDraft]:
           response = self.http_get("https://example.com/jobs.json")  # retries + UA included
           return [
               JobDraft(
                   title=item["position"],
                   company=item.get("employer", ""),
                   location=item.get("city", ""),
                   description=item.get("details", ""),
                   source_url=item.get("link", ""),
                   external_id=str(item["id"]),   # stable id → powers dedupe
               )
               for item in response.json()["data"]
           ]
   ```

2. Register it in `app/sources/__init__.py` inside `build_sources()`:

   ```python
   from app.sources.my_source import MySource
   ...
   sources.append(MySource())
   ```

That's it. Cleaning, field inference, filtering, deduplication, storage,
formatting, rate-limited posting and logging all apply automatically. Return
raw values — `clean_draft()` strips HTML, normalizes whitespace, and infers
job type, location, salary and deadline when a source doesn't provide them.
Never raise from `fetch()` for partial failures; `safe_fetch()` already
isolates a broken source so the rest of the run continues.

---

## Deduplication

Three layers, cheapest first (`app/processing/dedupe.py`):

1. **Exact** — `(source_name, external_id)`: the same listing seen again on the same source.
2. **Content hash** — SHA-256 of normalized title + company + description: an identical repost, even from a different source.
3. **Fuzzy** — blended character-sequence + word-set similarity of the normalized
   `title|company` fingerprint, compared against jobs from the last 60 days.
   Above `FUZZY_DUPE_THRESHOLD` (default `0.88`) the job is treated as a repost.

The blended metric matters: pure character similarity rates "Java Engineer –
Latin America" and "Data Engineer – Latin America" at ~0.9 and would wrongly
merge them. Every skipped duplicate is logged with the matched job id.

Nothing is ever posted twice: a job is published only when `posted_at IS NULL`,
and that column is set in the same transaction as the Telegram message id.

---

## Reliability

- **Logging** — console + rotating file at `logs/ethiojobs.log` (`LOG_MAX_BYTES`, `LOG_BACKUP_COUNT`).
- **Retries** — exponential backoff on source fetches (`retry_with_backoff`) and on Telegram sends, including honoring Telegram's own `RetryAfter` flood-control hints.
- **Rate limiting** — sliding-window cap of 18 messages/minute plus `SECONDS_BETWEEN_POSTS` between batched posts, safely under Telegram's ~20/min per-chat limit.
- **Isolation** — a malformed record is skipped and logged; a broken source is skipped and logged; neither aborts the run. Each record commits in its own transaction.
- **No overlapping runs** — APScheduler uses `max_instances=1` and `coalesce=True`.
- **Observability** — every run writes a `run_logs` row, surfaced by `/health` and `/runs`. `/health` returns 503 once the last successful run is older than 3× the poll interval, so uptime monitors can alert.

## Configuration

Everything is environment-driven; see `.env.example` for the annotated list.
Frequently tuned values:

| Variable | Default | Meaning |
| --- | --- | --- |
| `POLL_INTERVAL_MINUTES` | `30` | How often the pipeline runs |
| `POSTS_PER_RUN` | `1` | Max posts per run (`0` = collect only) |
| `SECONDS_BETWEEN_POSTS` | `5` | Delay between batched posts |
| `DESCRIPTION_MAX_CHARS` | `550` | Description length before truncation |
| `FUZZY_DUPE_THRESHOLD` | `0.88` | Fuzzy duplicate strictness |
| `MAX_JOB_AGE_DAYS` | `30` | Ignore listings older than this |
| `DRY_RUN` | `false` | `true` logs posts instead of sending them |
| `TELEGRAM_PARSE_MODE` | `HTML` | `HTML` or `MarkdownV2` |

### Moving to PostgreSQL

Only the models are used — no SQLite-specific SQL anywhere. Change one line:

```env
DATABASE_URL=postgresql+psycopg://user:password@host:5432/ethiojobs
```

and uncomment `psycopg[binary]` in `requirements.txt`. Tables are created
automatically on startup.

---

## Deployment

### Option A — Render (free tier)

A `render.yaml` blueprint is included.

1. Push this project to GitHub.
2. Render → **New → Blueprint** → pick the repo (or **New → Web Service** with
   Build `pip install -r requirements.txt` and Start
   `uvicorn app.main:app --host 0.0.0.0 --port $PORT`).
3. Add environment variables: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHANNEL_ID`,
   `CHANNEL_USERNAME`, `SOURCE_RSS_FEEDS`, `SOURCE_API_JSON`, and any tuning values.
   Do **not** upload `.env`.
4. Set **Health Check Path** to `/health`.
5. Two free-tier caveats:
   - Free web services **sleep after ~15 minutes of inactivity**, which pauses the
     scheduler. Keep it awake with an external uptime monitor
     (e.g. cron-job.org / UptimeRobot) pinging `/health` every 10 minutes,
     or run it as a paid Background Worker with start command `python -c "from app.scheduler import *; ..."` — simplest is the web service + pinger.
   - The free disk is **ephemeral**: the SQLite file is lost on redeploy, which
     resets dedupe history. Attach a persistent disk at `/var/data` and set
     `DATABASE_URL=sqlite+pysqlite:////var/data/ethiojobs.db`, or point
     `DATABASE_URL` at a free managed Postgres instance.

### Option B — Railway

1. Railway → **New Project → Deploy from GitHub repo**.
2. Railway auto-detects Python and reads the included `Procfile`:
   `web: uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}`
3. Add the same environment variables under **Variables**.
4. For durable dedupe history, either attach a **Volume** mounted at `/data` and set
   `DATABASE_URL=sqlite+pysqlite:////data/ethiojobs.db`, or add Railway's
   Postgres plugin and use its connection string as
   `DATABASE_URL=postgresql+psycopg://…`.
5. Railway containers don't sleep on the usage-based plan, so no keep-alive
   pinger is needed — but watch your monthly usage allowance.

### Option C — GitHub Actions cron (no server at all)

`.github/workflows/ingest.yml` runs `python run_once.py` on a schedule instead
of hosting a long-running process.

1. Push the repo to GitHub.
2. **Settings → Secrets and variables → Actions** → add `TELEGRAM_BOT_TOKEN`,
   `TELEGRAM_CHANNEL_ID`, `SOURCE_RSS_FEEDS`, `SOURCE_API_JSON`.
3. **Settings → Actions → General → Workflow permissions** → *Read and write*
   (the workflow commits the SQLite file back so dedupe history survives).
4. Adjust the `cron:` line (UTC) to your preferred cadence, and trigger a first
   run manually from the **Actions** tab.

Trade-offs: GitHub's scheduled runs can be delayed by several minutes under
load, the shortest practical granularity is ~5 minutes, and there's no `/health`
endpoint. Fine for a few posts an hour; use Render/Railway if you want tight
timing.

### Running under systemd / a VPS

```ini
[Unit]
Description=EthioJobs AI
After=network.target

[Service]
WorkingDirectory=/opt/ethiojobs-ai
EnvironmentFile=/opt/ethiojobs-ai/.env
ExecStart=/opt/ethiojobs-ai/.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
Restart=always
User=ethiojobs

[Install]
WantedBy=multi-user.target
```

---

## Project layout

```
ethiojobs-ai/
  app/
    main.py             # FastAPI app + startup wiring (DB, Telegram check, scheduler)
    config.py           # .env loading, typed settings
    scheduler.py        # APScheduler setup
    pipeline.py         # fetch → clean → filter → dedupe → store → post
    telegram_bot.py     # bot client, retries, rate limiting, dry-run
    formatter.py        # job record → channel post template
    logging_config.py   # console + rotating file logging
    sources/
      base.py           # JobSource interface, JobDraft, retry helper
      rss_source.py     # RSS/Atom feeds
      api_source.py     # generic JSON REST APIs (config-driven mapping)
      csv_source.py     # manual CSV import
    processing/
      cleaner.py        # HTML stripping, normalization, field inference, filters
      dedupe.py         # 3-layer duplicate detection
    db/
      models.py         # Job, RunLog (portable SQLAlchemy types)
      session.py        # engine/session factory, init_db
      crud.py           # all queries live here
  database/             # SQLite file
  logs/                 # rotating logs
  data/manual_jobs.csv  # sample manual source
  tests/                # formatter + dedupe/cleaner unit tests
  run_once.py           # one-shot CLI runner
  render.yaml, Procfile, .github/workflows/ingest.yml
  .env.example, requirements.txt
```

## Troubleshooting

| Symptom | Cause / fix |
| --- | --- |
| `forbidden: … bot is not a member` | Add `@EthioJobsAI_bot` to the channel as admin with Post Messages. |
| `bad request: can't parse entities` | A source injected raw markup. Switch `TELEGRAM_PARSE_MODE=HTML` (the default and most forgiving). |
| `No pending jobs to publish` | All fetched jobs were duplicates or filtered out — check `logs/ethiojobs.log`, loosen `KEYWORD_ALLOWLIST`, or add feeds. |
| `/health` returns 503 | No successful run within 3× the poll interval. Check logs; on Render free tier the instance likely fell asleep. |
| Same job posted twice after redeploy | The SQLite file was on ephemeral disk. Use a persistent volume or Postgres. |
| `No job sources configured` | `SOURCE_RSS_FEEDS`, `SOURCE_API_JSON` and `SOURCE_CSV_PATHS` are all empty. |
