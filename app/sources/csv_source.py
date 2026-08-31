"""
Manual CSV import source.

Drop a CSV in `data/manual_jobs.csv` (path configurable via
`SOURCE_CSV_PATHS`) and the next run picks it up. Headers are matched
case-insensitively and unknown columns are ignored.

Expected headers (all optional except title):
    title, company, is_company_verified, job_type, location,
    salary_text, deadline, description, source_url, external_id
"""

from __future__ import annotations

import csv
from pathlib import Path

from app.processing.cleaner import content_hash, parse_date
from app.sources.base import JobDraft, JobSource

TRUE_VALUES = {"1", "true", "yes", "y", "verified", "✅"}


class CSVSource(JobSource):
    """Read job rows from a local CSV file."""

    def __init__(self, path: str | Path, name: str | None = None) -> None:
        self.path = Path(path)
        super().__init__(name or f"csv:{self.path.stem or 'manual'}")

    # ------------------------------------------------------------------
    def fetch(self) -> list[JobDraft]:
        if not self.path.exists():
            self.log.info("CSV source file not found (skipping): %s", self.path)
            return []

        drafts: list[JobDraft] = []
        with self.path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames:
                self.log.warning("CSV %s has no header row", self.path)
                return []
            for line_no, raw_row in enumerate(reader, start=2):
                row = {
                    (key or "").strip().lower(): (value or "").strip()
                    for key, value in raw_row.items()
                }
                title = row.get("title", "")
                if not title:
                    self.log.warning("%s line %d: missing title, skipped", self.path.name, line_no)
                    continue
                company = row.get("company", "")
                drafts.append(
                    JobDraft(
                        title=title,
                        company=company,
                        job_type=row.get("job_type", ""),
                        location=row.get("location", ""),
                        salary_text=row.get("salary_text", "") or row.get("salary", ""),
                        deadline=parse_date(row.get("deadline", "")),
                        description=row.get("description", ""),
                        source_name=self.name,
                        source_url=row.get("source_url", "") or row.get("url", ""),
                        external_id=row.get("external_id")
                        or content_hash(title, company, row.get("deadline", "")),
                        is_company_verified=row.get("is_company_verified", "").lower() in TRUE_VALUES,
                        extra={"csv_line": line_no},
                    )
                )
        return drafts


def build_csv_sources(paths: list[str]) -> list[CSVSource]:
    return [CSVSource(path) for path in paths if str(path).strip()]
