"""GeezJobs RSS source for Ethiopian vacancies."""
from __future__ import annotations

import re

from app.sources.base import JobDraft
from app.sources.rss_source import RSSSource

GEEZJOBS_FEED_URL = "https://geezjobs.com/rss"

_TITLE_RE = re.compile(
    r"^(?P<role>.+?)\s+job\s+at\s+(?P<company>.+?)"
    r"(?:\s+-\s+[A-Za-z]+,?\s+\d{4})?\s*$",
    re.IGNORECASE,
)

_BROKEN_ENTITY_RE = re.compile(
    r"\+(nbsp|amp|quot|lt|gt);",
    re.IGNORECASE,
)

_ENTITY_FIX = {
    "nbsp": " ",
    "amp": "&",
    "quot": '"',
    "lt": "<",
    "gt": ">",
}

_LEADING_HEADING_RE = re.compile(
    r"^\s*(?:job\s+summary|job\s+purpose|about\s+the\s+position|position\s+summary)\s*(?=[A-Z])",
    re.IGNORECASE,
)


def _fix_entities(text: str) -> str:
    return _BROKEN_ENTITY_RE.sub(
        lambda match: _ENTITY_FIX[match.group(1).lower()],
        text,
    )


def parse_geezjobs_title(raw_title: str) -> tuple[str, str]:
    """Split GeezJobs role and company from the RSS title."""
    title = " ".join(_fix_entities(raw_title).split())
    match = _TITLE_RE.match(title)

    if not match:
        return title, ""

    return (
        match.group("role").strip(),
        match.group("company").strip(" -"),
    )


class GeezJobsSource(RSSSource):

    def __init__(
        self,
        feed_url: str = GEEZJOBS_FEED_URL,
        max_items: int = 40,
    ) -> None:
        super().__init__(
            feed_url,
            name="geezjobs",
            max_items=max_items,
        )

    def _entry_to_draft(
        self,
        entry,
        feed_title: str,
    ) -> JobDraft:

        draft = super()._entry_to_draft(entry, feed_title)

        role, company = parse_geezjobs_title(draft.title)
        draft.title = role

        if not draft.company:
            draft.company = company

        draft.description = _LEADING_HEADING_RE.sub(
            "",
            _fix_entities(draft.description or ""),
            count=1,
        )

        draft.location = draft.location or "Ethiopia"

        return draft