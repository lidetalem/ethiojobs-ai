
"""
Post formatter: Job record -> Telegram message.

Produces the channel template (bold labels, blank line between
fields, divider lines, company block, hashtag footer). Supports HTML
(default, recommended) and MarkdownV2 parse modes, escaping all
source-provided text so nothing can break Telegram formatting.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Protocol
from urllib.parse import urlparse

from app.config import get_settings
from app.processing.cleaner import normalize_whitespace, truncate

TELEGRAM_MAX_CHARS = 4096
DIVIDER = "__________________"
VERIFIED_BADGE = "✅ Verified"
HASHTAGS = "#ethiojobs #freelancer #onlinejobs #ethiopianjobs"

_MARKDOWN_V2_SPECIALS = r"_*[]()~`>#+-=|{}.!\\"


class JobLike(Protocol):
    """Anything with the job attributes the formatter needs."""

    title: str
    company: str
    is_company_verified: bool
    company_jobs_posted_count: int
    job_type: str
    location: str
    salary_text: str
    deadline: Any
    description: str
    source_url: str


# ---------------------------------------------------------------------------
# Escaping
# ---------------------------------------------------------------------------


def escape_html(value: Any) -> str:
    """Escape the characters Telegram's HTML parser cares about."""
    text = "" if value is None else str(value)
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def escape_markdown_v2(value: Any) -> str:
    """Backslash-escape every MarkdownV2 special character."""
    text = "" if value is None else str(value)
    return re.sub(
        r"([%s])" % re.escape(_MARKDOWN_V2_SPECIALS),
        r"\\\1",
        text,
    )


def escape(value: Any, parse_mode: str) -> str:
    return (
        escape_markdown_v2(value)
        if parse_mode.upper().startswith("MARKDOWN")
        else escape_html(value)
    )


def bold(text: str, parse_mode: str) -> str:
    """Wrap already-escaped text in bold markup."""
    if parse_mode.upper().startswith("MARKDOWN"):
        return f"*{text}*"
    return f"<b>{text}</b>"


# ---------------------------------------------------------------------------
# Field rendering
# ---------------------------------------------------------------------------


def format_deadline(value: Any) -> str:
    """Human-friendly deadline, e.g. 'September 15, 2026'."""
    if value in (None, ""):
        return "Not specified"

    if isinstance(value, datetime):
        value = value.date()

    if isinstance(value, date):
        return value.strftime("%B %d, %Y").replace(" 0", " ")

    return normalize_whitespace(str(value)) or "Not specified"


def _plural_jobs(count: int) -> str:
    return f"{count} Job Posted" if count == 1 else f"{count} Jobs Posted"


def _field(label: str, value: str, parse_mode: str) -> str:
    return f"{bold(escape(label, parse_mode), parse_mode)} {escape(value, parse_mode)}"


def format_description(value: Any) -> str:
<<<<<<< HEAD
    """Separate common uppercase job-description headings from surrounding text."""
=======
    """
    Improve job descriptions by separating common uppercase headings.

    Handles headings joined directly to the preceding text, such as:
    '...CompletionWORK EXPERIENCE2 years...'
    """

>>>>>>> 628c70a (Improve job formatting and GeezJobs parsing)
    text = normalize_whitespace(value) or "No description provided."

    headings = (
        "EDUCATIONAL REQUIREMENTS",
        "EDUCATION REQUIREMENTS",
        "REQUIRED QUALIFICATIONS",
        "MINIMUM QUALIFICATIONS",
        "WORK EXPERIENCE",
        "PROFESSIONAL EXPERIENCE",
        "EXPERIENCE",
        "LICENCE REQUIREMENTS",
        "LICENSE REQUIREMENTS",
        "LANGUAGE REQUIREMENTS",
        "AGE REQUIREMENT",
<<<<<<< HEAD
        "DUTIES AND RESPONSIBILITIES",
        "RESPONSIBILITIES",
=======
        "RESPONSIBILITIES",
        "DUTIES AND RESPONSIBILITIES",
>>>>>>> 628c70a (Improve job formatting and GeezJobs parsing)
        "DUTIES",
        "QUALIFICATIONS",
        "HOW TO APPLY",
        "APPLICATION INSTRUCTIONS",
        "REQUIRED SKILLS",
        "SKILLS",
        "JOB SUMMARY",
        "ABOUT THE JOB",
        "JOB DESCRIPTION",
        "JOB REQUIREMENTS",
        "REQUIRED DOCUMENTS",
        "BENEFITS",
    )

<<<<<<< HEAD
    headings_pattern = "|".join(
        re.escape(heading) for heading in sorted(headings, key=len, reverse=True)
    )

    # Put each heading on its own paragraph, even when joined to prior text.
    text = re.sub(
        r"(?<!^)(?<!\n)(" + headings_pattern + r")",
        r"\n\n\1",
        text,
    )

    # Put the heading's content on the following line.
    text = re.sub(
        r"(" + headings_pattern + r")(:)?[ \t]*(?=\S)",
        lambda match: match.group(1) + (match.group(2) or "") + "\n",
        text,
    )

    return re.sub(r"\n{3,}", "\n\n", text).strip()
=======
    # Sort longest first so longer headings are matched before shorter ones.
    headings = sorted(headings, key=len, reverse=True)

    pattern = (
        r"(?<!^)(?<!\n)("
        + "|".join(re.escape(heading) for heading in headings)
        + r")"
    )

    text = re.sub(pattern, r"\n\n\1", text)

    # Clean excessive blank lines without removing section separation.
    text = re.sub(r"\n{3,}", "\n\n", text)

    return text.strip()
>>>>>>> 628c70a (Improve job formatting and GeezJobs parsing)


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


def format_job(
    job: JobLike,
    *,
    parse_mode: str | None = None,
    channel_username: str | None = None,
    description_max_chars: int | None = None,
) -> str:
    """Render a job into the channel post template."""

    settings = get_settings()

    mode = (parse_mode or settings.telegram_parse_mode or "HTML").upper()
    channel = channel_username or settings.channel_username or "@ethio_freelancer_jobs"

    if not channel.startswith("@"):
        channel = f"@{channel}"

    desc_limit = description_max_chars or settings.description_max_chars

    title = normalize_whitespace(getattr(job, "title", "")) or "Untitled position"
    job_type = normalize_whitespace(getattr(job, "job_type", "")) or "Not specified"
    location = normalize_whitespace(getattr(job, "location", "")) or "Ethiopia"
    salary = normalize_whitespace(getattr(job, "salary_text", "")) or "Negotiable"
    deadline = format_deadline(getattr(job, "deadline", None))
    company = normalize_whitespace(getattr(job, "company", "")) or "Unknown Company"

    count = int(getattr(job, "company_jobs_posted_count", 0) or 0)
    verified = bool(getattr(job, "is_company_verified", False))

<<<<<<< HEAD
=======
    # Format and limit the description.
>>>>>>> 628c70a (Improve job formatting and GeezJobs parsing)
    description = format_description(getattr(job, "description", ""))
    description = truncate(description, desc_limit)

    # Never expose placeholder/example URLs as application links.
    source_url = normalize_whitespace(getattr(job, "source_url", ""))

    if source_url and re.match(r"^https?://", source_url, re.I):
        hostname = urlparse(source_url).hostname

        if hostname and not hostname.lower().endswith("example.com"):
            if mode.startswith("MARKDOWN"):
                apply_link = (
                    f"[View original listing]"
                    f"({escape_markdown_v2(source_url)})"
                )
            else:
                apply_link = (
                    f'<a href="{escape_html(source_url)}">'
                    f"View original listing / Apply</a>"
                )
        else:
            apply_link = ""
    else:
        apply_link = ""

    # Main job information.
    lines: list[str] = [
        _field("Job Title:", title, mode),
        "",
        _field("Job Type:", job_type, mode),
        "",
        _field("Work Location:", location, mode),
        "",
        _field("Salary/Compensation:", salary, mode),
        "",
        _field("Deadline:", deadline, mode),
        "",
        bold(escape("Description:", mode), mode),
        escape(description, mode),
    ]

    if apply_link:
        lines.extend(["", apply_link])

    # Company information.
    lines.extend(
        [
            escape(DIVIDER, mode),
            "",
            bold(escape(company, mode), mode),
        ]
    )

    if verified:
        lines.append(escape(VERIFIED_BADGE, mode))

    lines.extend(
        [
            escape(_plural_jobs(count), mode),
            escape(DIVIDER, mode),
            "",
            (
                f"{bold(escape('From:', mode), mode)} "
                f"{escape(channel, mode)} "
                f"{escape(HASHTAGS, mode)}"
            ),
        ]
    )

    message = "\n".join(lines)

    # Safety net: keep the whole message inside Telegram's limit
    # by shrinking the description rather than rejecting the post.
    if len(message) > TELEGRAM_MAX_CHARS and desc_limit > 120:
        overflow = len(message) - TELEGRAM_MAX_CHARS

        return format_job(
            job,
            parse_mode=mode,
            channel_username=channel,
            description_max_chars=max(120, desc_limit - overflow - 32),
        )

    return message


def format_preview(job: JobLike) -> str:
    """Plain-text version for logs, dry-run output, and CSV previews."""

    rendered = format_job(job, parse_mode="HTML")
    plain = re.sub(r"</?b>", "", rendered)

    return (
        plain.replace("&amp;", "&")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
    )
