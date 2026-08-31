"""
SQLAlchemy ORM models.

Only portable column types are used so the same models run on SQLite
(development) and PostgreSQL (production) unchanged.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    """Timezone-aware UTC now (stored naive-UTC for cross-DB portability)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Job(Base):
    """A single job listing collected from a source."""

    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # --- Core job fields ------------------------------------------------
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    company: Mapped[str] = mapped_column(String(300), nullable=False, default="Unknown Company")
    is_company_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    company_jobs_posted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    job_type: Mapped[str] = mapped_column(String(200), nullable=False, default="Not specified")
    location: Mapped[str] = mapped_column(String(300), nullable=False, default="Ethiopia")
    salary_text: Mapped[str] = mapped_column(String(300), nullable=False, default="Negotiable")
    deadline: Mapped[date | None] = mapped_column(Date, nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")

    # --- Provenance / dedupe -------------------------------------------
    source_name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    source_url: Mapped[str] = mapped_column(String(1000), nullable=False, default="")
    external_id: Mapped[str] = mapped_column(String(500), nullable=False, index=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # Normalized "title|company" fingerprint used by the fuzzy matcher.
    fingerprint: Mapped[str] = mapped_column(String(600), nullable=False, default="", index=True)

    # --- Lifecycle ------------------------------------------------------
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    posted_message_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    post_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint("source_name", "external_id", name="uq_jobs_source_external_id"),
        Index("ix_jobs_posted_created", "posted_at", "created_at"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<Job id={self.id} title={self.title!r} source={self.source_name!r}>"


class RunLog(Base):
    """One row per pipeline run - powers the /health endpoint."""

    __tablename__ = "run_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    fetched_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    new_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicate_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    filtered_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    posted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<RunLog id={self.id} ok={self.ok} posted={self.posted_count}>"
