"""
Source registry.

`build_sources()` reads config and returns every enabled source instance.
To add a new source type: create the subclass, then register it here.
"""

from __future__ import annotations

from app.config import get_settings
from app.logging_config import get_logger
from app.sources.api_source import APISource, build_api_sources
from app.sources.base import JobDraft, JobSource
from app.sources.csv_source import CSVSource, build_csv_sources
from app.sources.geezjobs_source import GeezJobsSource
from app.sources.rss_source import RSSSource, build_rss_sources

logger = get_logger(__name__)

__all__ = [
    "APISource",
    "CSVSource",
    "GeezJobsSource",
    "JobDraft",
    "JobSource",
    "RSSSource",
    "build_sources",
]


def build_sources() -> list[JobSource]:
    """Instantiate all configured sources."""
    settings = get_settings()
    sources: list[JobSource] = []
    sources.extend(build_rss_sources(settings.rss_feeds))
    sources.extend(build_api_sources(settings.api_sources))
    sources.extend(build_csv_sources(settings.csv_paths))
    if settings.geezjobs_enabled:
        sources.append(GeezJobsSource())

    if not sources:
        logger.warning(
            "No job sources configured - set SOURCE_RSS_FEEDS / SOURCE_API_JSON / "
            "SOURCE_CSV_PATHS in .env"
        )
    else:
        logger.info("Configured %d source(s): %s", len(sources), ", ".join(s.name for s in sources))
    return sources
