"""
Source plugin interface.

Adding a new job source = subclass `JobSource`, implement `fetch()` and
return `JobDraft` objects. Nothing else in the pipeline changes.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from typing import Any, Callable, TypeVar

import httpx

from app.config import get_settings
from app.logging_config import get_logger

logger = get_logger(__name__)

T = TypeVar("T")


@dataclass
class JobDraft:
    """
    Raw job as returned by a source, before cleaning/normalization.

    Only `title` is strictly required; everything else has a sane default so
    a partially-populated feed item still produces a usable post.
    """

    title: str
    company: str = ""
    job_type: str = ""
    location: str = ""
    salary_text: str = ""
    deadline: date | None = None
    description: str = ""
    source_name: str = ""
    source_url: str = ""
    external_id: str = ""
    published_at: datetime | None = None
    is_company_verified: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class JobSource(ABC):
    """Base class for every ingestion source."""

    #: Short machine name stored on each Job row (used for dedupe).
    name: str = "base"

    def __init__(self, name: str | None = None) -> None:
        if name:
            self.name = name
        self.settings = get_settings()
        self.log = get_logger(f"{__name__}.{self.name}")

    @abstractmethod
    def fetch(self) -> list[JobDraft]:
        """Return job drafts from this source. Must not raise on partial failure."""

    # -- shared helpers -------------------------------------------------

    def safe_fetch(self) -> list[JobDraft]:
        """
        Wrapper used by the pipeline: never lets one broken source kill a run.
        """
        try:
            drafts = self.fetch() or []
        except Exception as exc:  # noqa: BLE001 - deliberate catch-all per source
            self.log.error("Source %s failed: %s", self.name, exc, exc_info=True)
            return []
        cleaned: list[JobDraft] = []
        for draft in drafts:
            if not draft or not (draft.title or "").strip():
                self.log.warning("Source %s produced a draft without a title; skipping", self.name)
                continue
            draft.source_name = draft.source_name or self.name
            cleaned.append(draft)
        self.log.info("Source %s returned %d draft(s)", self.name, len(cleaned))
        return cleaned

    def http_get(self, url: str, **kwargs) -> httpx.Response:
        """GET with timeout, UA header and exponential-backoff retries."""

        def _do_request() -> httpx.Response:
            headers = {"User-Agent": self.settings.user_agent}
            headers.update(kwargs.pop("headers", None) or {})
            with httpx.Client(
                timeout=self.settings.http_timeout_seconds, follow_redirects=True
            ) as client:
                response = client.get(url, headers=headers, **kwargs)
                response.raise_for_status()
                return response

        return retry_with_backoff(_do_request, description=f"GET {url}")


def retry_with_backoff(
    func: Callable[[], T],
    *,
    description: str = "operation",
    max_retries: int | None = None,
    base_delay: float | None = None,
    retry_on: tuple[type[BaseException], ...] = (Exception,),
) -> T:
    """
    Call `func`, retrying transient failures with exponential backoff.

    Raises the final exception if every attempt fails.
    """
    settings = get_settings()
    attempts = max_retries if max_retries is not None else settings.max_retries
    delay = base_delay if base_delay is not None else settings.retry_base_delay_seconds

    last_exc: BaseException | None = None
    for attempt in range(1, max(1, attempts) + 1):
        try:
            return func()
        except retry_on as exc:  # noqa: PERF203 - retry loop is intentional
            last_exc = exc
            if attempt >= attempts:
                break
            sleep_for = delay * (2 ** (attempt - 1))
            logger.warning(
                "%s failed (attempt %d/%d): %s - retrying in %.1fs",
                description,
                attempt,
                attempts,
                exc,
                sleep_for,
            )
            time.sleep(sleep_for)
    assert last_exc is not None
    logger.error("%s failed after %d attempt(s): %s", description, attempts, last_exc)
    raise last_exc
