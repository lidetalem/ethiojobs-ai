"""
Central configuration for EthioJobs AI.

Everything is loaded from environment variables (.env in development,
real env vars in production). No secrets ever live in code.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent.parent  # .../ethiojobs-ai
DATABASE_DIR = BASE_DIR / "database"
LOGS_DIR = BASE_DIR / "logs"
DATA_DIR = BASE_DIR / "data"

for _d in (DATABASE_DIR, LOGS_DIR, DATA_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# Load .env from the project root (does not override real env vars).
load_dotenv(BASE_DIR / ".env")


# ---------------------------------------------------------------------------
# Small helpers for parsing env values
# ---------------------------------------------------------------------------


def _env_str(key: str, default: str = "") -> str:
    value = os.getenv(key)
    return default if value is None or value.strip() == "" else value.strip()


def _env_int(key: str, default: int) -> int:
    raw = _env_str(key)
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


def _env_bool(key: str, default: bool = False) -> bool:
    raw = _env_str(key).lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "y", "on"}


def _env_list(key: str, default: list[str] | None = None) -> list[str]:
    """Comma-separated list, e.g. SOURCE_RSS_FEEDS=https://a/rss,https://b/rss"""
    raw = _env_str(key)
    if not raw:
        return list(default or [])
    return [item.strip() for item in raw.split(",") if item.strip()]


def _env_json(key: str, default):
    """JSON-valued env var (used for the REST API source definitions)."""
    raw = _env_str(key)
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Settings:
    """Immutable application settings snapshot."""

    # --- Telegram -------------------------------------------------------
    telegram_bot_token: str = field(default_factory=lambda: _env_str("TELEGRAM_BOT_TOKEN"))
    # Either "@ethio_freelancer_jobs" or a numeric id like "-1001234567890".
    telegram_channel_id: str = field(
        default_factory=lambda: _env_str("TELEGRAM_CHANNEL_ID", "@ethio_freelancer_jobs")
    )
    # Public @username used in the post footer ("From: @...").
    channel_username: str = field(
        default_factory=lambda: _env_str("CHANNEL_USERNAME", "@ethio_freelancer_jobs")
    )
    telegram_parse_mode: str = field(
        default_factory=lambda: _env_str("TELEGRAM_PARSE_MODE", "HTML").upper()
    )
    disable_web_page_preview: bool = field(
        default_factory=lambda: _env_bool("DISABLE_WEB_PAGE_PREVIEW", True)
    )
    # Safety switch: when True nothing is actually sent to Telegram.
    dry_run: bool = field(default_factory=lambda: _env_bool("DRY_RUN", False))

    # --- Database -------------------------------------------------------
    # Swapping to PostgreSQL is a one-line change here / in .env:
    #   DATABASE_URL=postgresql+psycopg://user:pass@host:5432/ethiojobs
    database_url: str = field(
        default_factory=lambda: _env_str(
            "DATABASE_URL", f"sqlite+pysqlite:///{DATABASE_DIR / 'ethiojobs.db'}"
        )
    )
    db_echo: bool = field(default_factory=lambda: _env_bool("DB_ECHO", False))

    # --- Scheduler / posting -------------------------------------------
    poll_interval_minutes: int = field(
        default_factory=lambda: _env_int("POLL_INTERVAL_MINUTES", 30)
    )
    # How many jobs may be published in a single pipeline run.
    posts_per_run: int = field(default_factory=lambda: _env_int("POSTS_PER_RUN", 1))
    # Seconds to sleep between posts when batching (Telegram allows ~20/min).
    seconds_between_posts: int = field(
        default_factory=lambda: _env_int("SECONDS_BETWEEN_POSTS", 5)
    )
    run_on_startup: bool = field(default_factory=lambda: _env_bool("RUN_ON_STARTUP", True))
    scheduler_enabled: bool = field(
        default_factory=lambda: _env_bool("SCHEDULER_ENABLED", True)
    )

    # --- Sources --------------------------------------------------------
    rss_feeds: list[str] = field(default_factory=lambda: _env_list("SOURCE_RSS_FEEDS"))
    # JSON list of REST API source definitions. See .env.example for shape.
    api_sources: list[dict] = field(default_factory=lambda: _env_json("SOURCE_API_JSON", []))
    # GeezJobs is the initial verified Ethiopian RSS source.
    geezjobs_enabled: bool = field(default_factory=lambda: _env_bool("SOURCE_GEEZJOBS", True))
    csv_paths: list[str] = field(
        default_factory=lambda: _env_list("SOURCE_CSV_PATHS", [str(DATA_DIR / "manual_jobs.csv")])
    )

    # --- Processing / filtering ----------------------------------------
    # Only keep jobs whose text matches at least one of these (case-insensitive).
    # Empty list disables the filter.
    keyword_allowlist: list[str] = field(
        default_factory=lambda: _env_list("KEYWORD_ALLOWLIST")
    )
    keyword_blocklist: list[str] = field(
        default_factory=lambda: _env_list("KEYWORD_BLOCKLIST")
    )
    # Jobs older than this many days are ignored.
    max_job_age_days: int = field(default_factory=lambda: _env_int("MAX_JOB_AGE_DAYS", 30))
    description_max_chars: int = field(
        default_factory=lambda: _env_int("DESCRIPTION_MAX_CHARS", 550)
    )
    # 0.0-1.0 similarity threshold for the fuzzy duplicate check.
    fuzzy_dupe_threshold: float = field(
        default_factory=lambda: float(_env_str("FUZZY_DUPE_THRESHOLD", "0.88"))
    )

    # --- HTTP / retries -------------------------------------------------
    http_timeout_seconds: int = field(default_factory=lambda: _env_int("HTTP_TIMEOUT_SECONDS", 20))
    max_retries: int = field(default_factory=lambda: _env_int("MAX_RETRIES", 3))
    retry_base_delay_seconds: float = field(
        default_factory=lambda: float(_env_str("RETRY_BASE_DELAY_SECONDS", "1.5"))
    )
    user_agent: str = field(
        default_factory=lambda: _env_str(
            "HTTP_USER_AGENT",
            "EthioJobsAI/1.0 (+https://t.me/ethio_freelancer_jobs)",
        )
    )

    # --- Logging / API --------------------------------------------------
    log_level: str = field(default_factory=lambda: _env_str("LOG_LEVEL", "INFO").upper())
    log_file: str = field(default_factory=lambda: str(LOGS_DIR / "ethiojobs.log"))
    log_max_bytes: int = field(default_factory=lambda: _env_int("LOG_MAX_BYTES", 2_000_000))
    log_backup_count: int = field(default_factory=lambda: _env_int("LOG_BACKUP_COUNT", 5))
    api_host: str = field(default_factory=lambda: _env_str("API_HOST", "0.0.0.0"))
    api_port: int = field(default_factory=lambda: _env_int("PORT", 8000))
    # Optional shared secret required by the manual-trigger endpoint.
    admin_token: str = field(default_factory=lambda: _env_str("ADMIN_TOKEN"))

    # ------------------------------------------------------------------
    @property
    def telegram_configured(self) -> bool:
        return bool(self.telegram_bot_token and self.telegram_channel_id)


_settings: Settings | None = None


def get_settings() -> Settings:
    """Cached settings accessor (env is read once per process)."""
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def reload_settings() -> Settings:
    """
    Force a re-read of the environment. Mainly useful in tests.

    `override=False` keeps real process env vars authoritative over .env,
    which is what both production platforms and tests expect.
    """
    global _settings
    load_dotenv(BASE_DIR / ".env", override=False)
    _settings = Settings()
    return _settings
