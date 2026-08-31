"""
RSS / Atom source.

Works with any job feed (EthioJobs-style sites, LinkedIn/Indeed RSS,
RSS bridges in front of public Telegram channels, WordPress job boards...).
Feed URLs come from `SOURCE_RSS_FEEDS` in .env.
"""

from __future__ import annotations

from datetime import datetime, timezone
from time import mktime
from urllib.parse import urlparse

import feedparser

from app.sources.base import JobDraft, JobSource


def _slugify_host(url: str) -> str:
    host = (urlparse(url).netloc or url).lower()
    host = host.removeprefix("www.")
    return "".join(ch if ch.isalnum() else "_" for ch in host).strip("_") or "rss"


class RSSSource(JobSource):
    """Fetch and parse a single RSS/Atom feed."""

    def __init__(self, feed_url: str, name: str | None = None, max_items: int = 40) -> None:
        super().__init__(name or f"rss:{_slugify_host(feed_url)}")
        self.feed_url = feed_url
        self.max_items = max_items

    # ------------------------------------------------------------------
    def fetch(self) -> list[JobDraft]:
        # Fetch bytes ourselves so we get retries + a proper User-Agent,
        # then hand the payload to feedparser.
        response = self.http_get(self.feed_url)
        parsed = feedparser.parse(response.content)

        if getattr(parsed, "bozo", 0) and not parsed.entries:
            raise ValueError(f"Unparseable feed {self.feed_url}: {getattr(parsed, 'bozo_exception', '')}")

        feed_title = (parsed.feed.get("title") if getattr(parsed, "feed", None) else "") or ""

        drafts: list[JobDraft] = []
        for entry in parsed.entries[: self.max_items]:
            try:
                drafts.append(self._entry_to_draft(entry, feed_title))
            except Exception as exc:  # noqa: BLE001 - skip one bad entry only
                self.log.warning("Skipping malformed entry in %s: %s", self.feed_url, exc)
        return drafts

    # ------------------------------------------------------------------
    def _entry_to_draft(self, entry, feed_title: str) -> JobDraft:
        title = (entry.get("title") or "").strip()
        link = (entry.get("link") or "").strip()

        description = ""
        if entry.get("content"):
            description = entry["content"][0].get("value", "")
        if not description:
            description = entry.get("summary") or entry.get("description") or ""

        published_at = self._entry_datetime(entry)

        # Feeds sometimes expose author/publisher as the employer.
        company = (
            (entry.get("author") or "")
            or (entry.get("publisher") or "")
            or self._tag_value(entry, ("company", "employer", "organization"))
        )

        return JobDraft(
            title=title,
            company=company.strip(),
            location=self._tag_value(entry, ("location", "city", "region")),
            job_type=self._tag_value(entry, ("job_type", "jobtype", "type", "employment")),
            salary_text=self._tag_value(entry, ("salary", "compensation", "pay")),
            description=description,
            source_name=self.name,
            source_url=link,
            external_id=(entry.get("id") or entry.get("guid") or link or title)[:500],
            published_at=published_at,
            extra={"feed_title": feed_title, "feed_url": self.feed_url},
        )

    @staticmethod
    def _entry_datetime(entry) -> datetime | None:
        for key in ("published_parsed", "updated_parsed", "created_parsed"):
            value = entry.get(key)
            if value:
                try:
                    return datetime.fromtimestamp(mktime(value), tz=timezone.utc).replace(tzinfo=None)
                except (OverflowError, ValueError, TypeError):
                    continue
        return None

    @staticmethod
    def _tag_value(entry, keys: tuple[str, ...]) -> str:
        """Look for custom namespaced fields some job feeds add."""
        for key in keys:
            value = entry.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        # feedparser exposes <category> values as tags.
        tags = entry.get("tags") or []
        for tag in tags:
            term = (tag.get("term") or "").strip()
            if term and any(k in (tag.get("label") or "").lower() for k in keys):
                return term
        return ""


def build_rss_sources(feed_urls: list[str]) -> list[RSSSource]:
    """Helper used by the source registry."""
    return [RSSSource(url) for url in feed_urls if url.strip()]
