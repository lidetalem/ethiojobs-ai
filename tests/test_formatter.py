"""Unit tests for the post formatter."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pytest

from app.formatter import (
    DIVIDER,
    HASHTAGS,
    TELEGRAM_MAX_CHARS,
    VERIFIED_BADGE,
    escape_html,
    escape_markdown_v2,
    format_deadline,
    format_job,
)


@dataclass
class FakeJob:
    title: str = "Senior Python Developer"
    company: str = "Adama Tech PLC"
    is_company_verified: bool = True
    company_jobs_posted_count: int = 7
    job_type: str = "Remote, Contractual"
    location: str = "Addis Ababa, Ethiopia"
    salary_text: str = "ETB 45,000 per month"
    deadline: date | None = date(2026, 9, 15)
    description: str = "Build and maintain backend services for a fintech product."


def test_template_structure_and_order():
    text = format_job(FakeJob(), parse_mode="HTML", channel_username="@ethio_freelancer_jobs")
    lines = text.split("\n")

    assert lines[0] == "<b>Job Title:</b> Senior Python Developer"
    assert lines[1] == ""
    assert lines[2] == "<b>Job Type:</b> Remote, Contractual"
    assert lines[4] == "<b>Work Location:</b> Addis Ababa, Ethiopia"
    assert lines[6] == "<b>Salary/Compensation:</b> ETB 45,000 per month"
    assert lines[8] == "<b>Deadline:</b> September 15, 2026"
    assert lines[10] == "<b>Description:</b>"
    assert lines[11].startswith("Build and maintain backend services")
    assert text.count(DIVIDER) == 2
    assert text.endswith(f"<b>From:</b> @ethio_freelancer_jobs {HASHTAGS}")


def test_description_separates_joined_section_headings():
    description = (
        "Responsible for daily operations."
        "EDUCATIONAL REQUIREMENTSBachelor's degree."
        "WORK EXPERIENCE2 years of experience."
        "HOW TO APPLYSubmit your CV."
    )

    text = format_job(FakeJob(description=description), parse_mode="HTML")

    body = text.split("<b>Description:</b>\\n")[1].split(DIVIDER)[0]

    assert "operations.\\n\\nEDUCATIONAL REQUIREMENTS\\nBachelor's degree." in body
    assert "EDUCATIONAL REQUIREMENTS\\nBachelor's degree." in body
    assert "WORK EXPERIENCE\\n2 years of experience." in body
    assert "HOW TO APPLY\\nSubmit your CV." in body


def test_verified_badge_shown_only_when_verified():
    verified = format_job(FakeJob(is_company_verified=True), parse_mode="HTML")
    unverified = format_job(FakeJob(is_company_verified=False), parse_mode="HTML")
    assert VERIFIED_BADGE in verified
    assert VERIFIED_BADGE not in unverified


def test_company_block_contains_company_and_count():
    text = format_job(FakeJob(company_jobs_posted_count=7), parse_mode="HTML")
    assert "<b>Adama Tech PLC</b>" in text
    assert "7 Jobs Posted" in text


def test_singular_job_count():
    text = format_job(FakeJob(company_jobs_posted_count=1), parse_mode="HTML")
    assert "1 Job Posted" in text


def test_missing_fields_get_defaults():
    text = format_job(
        FakeJob(job_type="", location="", salary_text="", deadline=None, description="", company=""),
        parse_mode="HTML",
    )
    assert "<b>Job Type:</b> Not specified" in text
    assert "<b>Work Location:</b> Ethiopia" in text
    assert "<b>Salary/Compensation:</b> Negotiable" in text
    assert "<b>Deadline:</b> Not specified" in text
    assert "No description provided." in text
    assert "Unknown Company" in text


def test_html_special_characters_are_escaped():
    job = FakeJob(title="Dev <script>alert(1)</script> & QA", company="A & B <Ltd>")
    text = format_job(job, parse_mode="HTML")
    assert "<script>" not in text
    assert "&lt;script&gt;" in text
    assert "A &amp; B &lt;Ltd&gt;" in text


def test_markdown_v2_special_characters_are_escaped():
    job = FakeJob(title="Dev_Ops (Senior) *urgent*", company="Acme-Corp. [ET]")
    text = format_job(job, parse_mode="MARKDOWNV2")
    assert r"Dev\_Ops \(Senior\) \*urgent\*" in text
    assert r"Acme\-Corp\." in text
    assert text.startswith("*Job Title:*")


def test_description_truncated_with_ellipsis():
    long_description = "Responsibility number one. " * 200
    text = format_job(FakeJob(description=long_description), description_max_chars=300)
    assert "..." in text
    # Description body must respect the requested budget (plus ellipsis slack).
    body = text.split("<b>Description:</b>\n")[1].split(DIVIDER)[0]
    assert len(body) <= 320


def test_never_exceeds_telegram_limit():
    text = format_job(
        FakeJob(description="x " * 5000, title="T" * 400),
        description_max_chars=4000,
    )
    assert len(text) <= TELEGRAM_MAX_CHARS


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (date(2026, 1, 5), "January 5, 2026"),
        (None, "Not specified"),
        ("", "Not specified"),
        ("Rolling basis", "Rolling basis"),
    ],
)
def test_format_deadline(value, expected):
    assert format_deadline(value) == expected


def test_escape_helpers():
    assert escape_html("<a> & </a>") == "&lt;a&gt; &amp; &lt;/a&gt;"
    assert escape_markdown_v2("a_b*c") == r"a\_b\*c"
