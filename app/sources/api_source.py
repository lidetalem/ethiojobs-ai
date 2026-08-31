"""
Generic REST/JSON API source.

Configured entirely from JSON in .env (`SOURCE_API_JSON`) so new APIs need
no code. Example definition:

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
      "headers": {"Accept": "application/json"},
      "params": {},
      "max_items": 25
    }

`items_path` and every mapping value support dotted paths and numeric list
indexes, e.g. "data.results", "company.name", "locations.0.city".
"""

from __future__ import annotations

from datetime import datetime, time
from typing import Any

from app.processing.cleaner import parse_date
from app.sources.base import JobDraft, JobSource


def dig(payload: Any, path: str, default: Any = None) -> Any:
    """Resolve a dotted path inside nested dicts/lists."""
    if not path:
        return payload
    current = payload
    for part in path.split("."):
        if current is None:
            return default
        if isinstance(current, list):
            if part.isdigit() and int(part) < len(current):
                current = current[int(part)]
                continue
            return default
        if isinstance(current, dict):
            if part not in current:
                return default
            current = current[part]
            continue
        return default
    return current if current is not None else default


class APISource(JobSource):
    """Pull job records from an arbitrary JSON HTTP endpoint."""

    DEFAULT_MAPPING = {
        "title": "title",
        "company": "company",
        "location": "location",
        "job_type": "job_type",
        "salary_text": "salary",
        "description": "description",
        "deadline": "deadline",
        "source_url": "url",
        "external_id": "id",
        "published_at": "published_at",
    }

    def __init__(self, definition: dict[str, Any]) -> None:
        name = definition.get("name") or "api"
        super().__init__(f"api:{name}" if not str(name).startswith("api:") else str(name))
        self.url: str = definition.get("url", "")
        if not self.url:
            raise ValueError(f"API source '{name}' is missing 'url'")
        self.items_path: str = definition.get("items_path", "")
        self.mapping: dict[str, str] = {**self.DEFAULT_MAPPING, **(definition.get("mapping") or {})}
        self.headers: dict[str, str] = definition.get("headers") or {}
        self.params: dict[str, Any] = definition.get("params") or {}
        self.max_items: int = int(definition.get("max_items", 30))
        self.static: dict[str, Any] = definition.get("static") or {}

    # ------------------------------------------------------------------
    def fetch(self) -> list[JobDraft]:
        response = self.http_get(self.url, headers=self.headers, params=self.params or None)
        payload = response.json()

        items = dig(payload, self.items_path, default=payload) if self.items_path else payload
        if isinstance(items, dict):
            # Some APIs wrap a single page in an object; take the first list found.
            items = next((v for v in items.values() if isinstance(v, list)), [])
        if not isinstance(items, list):
            raise ValueError(f"{self.name}: items_path '{self.items_path}' did not resolve to a list")

        drafts: list[JobDraft] = []
        for item in items[: self.max_items]:
            try:
                drafts.append(self._item_to_draft(item))
            except Exception as exc:  # noqa: BLE001 - skip one bad record only
                self.log.warning("%s: skipping malformed record: %s", self.name, exc)
        return drafts

    # ------------------------------------------------------------------
    def _item_to_draft(self, item: Any) -> JobDraft:
        def field(key: str) -> str:
            value = dig(item, self.mapping.get(key, ""), default="")
            if isinstance(value, (list, tuple)):
                value = ", ".join(str(v) for v in value if v)
            return str(value).strip() if value is not None else ""

        return JobDraft(
            title=field("title"),
            company=field("company") or str(self.static.get("company", "")),
            location=field("location") or str(self.static.get("location", "")),
            job_type=field("job_type") or str(self.static.get("job_type", "")),
            salary_text=field("salary_text"),
            deadline=parse_date(field("deadline")),
            description=field("description"),
            source_name=self.name,
            source_url=field("source_url"),
            external_id=field("external_id") or field("source_url") or field("title"),
            published_at=self._as_datetime(field("published_at")),
            is_company_verified=bool(self.static.get("is_company_verified", False)),
        )

    @staticmethod
    def _as_datetime(raw: str) -> datetime | None:
        parsed = parse_date(raw)
        return datetime.combine(parsed, time.min) if parsed else None


def build_api_sources(definitions: list[dict[str, Any]]) -> list[APISource]:
    sources: list[APISource] = []
    for definition in definitions or []:
        try:
            sources.append(APISource(definition))
        except Exception as exc:  # noqa: BLE001 - bad config shouldn't kill startup
            from app.logging_config import get_logger

            get_logger(__name__).error("Invalid API source definition %s: %s", definition, exc)
    return sources
