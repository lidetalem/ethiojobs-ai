"""
Cleaning / normalization utilities.

Turns messy source data (HTML descriptions, missing fields, odd whitespace)
into the tidy, consistent shape the DB and formatter expect.
"""

from __future__ import annotations

import hashlib
import html
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from app.config import get_settings
from app.logging_config import get_logger

if TYPE_CHECKING:  # avoids a circular import at runtime (sources -> cleaner -> sources)
    from app.sources.base import JobDraft

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[ \t\r\f\v]+")
_MULTI_NL_RE = re.compile(r"\n{3,}")
_URL_RE = re.compile(r"https?://\S+")


def strip_html(value: str | None) -> str:
    """Remove tags/entities from an HTML snippet, keeping paragraph breaks."""
    if not value:
        return ""
    text = value.replace("\r\n", "\n")
    text = re.sub(r"(?i)<\s*br\s*/?\s*>", "\n", text)
    text = re.sub(r"(?i)</\s*(p|div|li|tr|h[1-6])\s*>", "\n", text)
    text = re.sub(r"(?i)<\s*li[^>]*>", "• ", text)
    text = _TAG_RE.sub(" ", text)
    text = html.unescape(text)
    return normalize_whitespace(text)


def normalize_whitespace(value: str | None) -> str:
    if not value:
        return ""
    text = unicodedata.normalize("NFKC", value)
    text = text.replace("\u00a0", " ")
    text = _WS_RE.sub(" ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    text = _MULTI_NL_RE.sub("\n\n", text)
    return text.strip()


def normalize_key(value: str | None) -> str:
    """Lowercase, punctuation-free key used for fuzzy comparison."""
    if not value:
        return ""
    text = unicodedata.normalize("NFKD", value).lower()
    text = re.sub(r"[^a-z0-9\s]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def truncate(value: str, limit: int, suffix: str = "...") -> str:
    """Truncate on a word/sentence boundary where possible."""
    text = (value or "").strip()
    if len(text) <= limit:
        return text
    window = text[: max(0, limit - len(suffix))]
    for sep in ("\n", ". ", "! ", "? ", " "):
        idx = window.rfind(sep)
        if idx >= limit * 0.5:
            window = window[: idx + (1 if sep in {". ", "! ", "? "} else 0)]
            break
    return window.rstrip(" ,;:-•") + suffix


def content_hash(*parts: Any) -> str:
    """Stable SHA-256 over normalized parts - detects edited reposts."""
    joined = "|".join(normalize_key(str(part or "")) for part in parts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def build_fingerprint(title: str, company: str) -> str:
    return f"{normalize_key(title)}|{normalize_key(company)}".strip("|")


# ---------------------------------------------------------------------------
# Field inference (feeds rarely give structured fields)
# ---------------------------------------------------------------------------

_ETHIOPIAN_CITIES = [
    "Addis Ababa", "Bahir Dar", "Hawassa", "Mekelle", "Adama", "Dire Dawa",
    "Gondar", "Jimma", "Dessie", "Bishoftu", "Shashamane", "Debre Birhan",
    "Sodo", "Arba Minch", "Hosaena", "Harar", "Dilla", "Nekemte", "Debre Markos",
    "Asella", "Ambo", "Woldia", "Adigrat", "Semera", "Assosa", "Jijiga", "Gambela",
]

_JOB_TYPE_PATTERNS: list[tuple[str, str]] = [
    (r"\bfull[\s-]?time\b", "Full-time"),
    (r"\bpart[\s-]?time\b", "Part-time"),
    (r"\bcontract(ual|or)?\b", "Contractual"),
    (r"\bfreelance(r|ing)?\b", "Freelance"),
    (r"\binternship\b|\bintern\b", "Internship"),
    (r"\btemporary\b|\bshort[\s-]?term\b", "Temporary"),
    (r"\bvolunteer\b", "Volunteer"),
    (r"\bconsultan(t|cy)\b", "Consultancy"),
    (r"\bpermanent\b", "Permanent"),
]

_WORK_MODE_PATTERNS: list[tuple[str, str]] = [
    (r"\bhybrid\b", "Hybrid"),
    (r"\bremote(ly)?\b|\bwork from home\b|\bwfh\b", "Remote"),
    (r"\bon[\s-]?site\b|\bin[\s-]?office\b", "On-site"),
]

_SALARY_RE = re.compile(
    r"(?:(?:salary|compensation|pay|rate|budget)\s*[:\-]?\s*)?"
    r"(?:ETB|Birr|USD|\$|€|£)\s?[\d,.]+(?:\s?(?:-|to|–)\s?(?:ETB|Birr|USD|\$)?\s?[\d,.]+)?"
    r"(?:\s?(?:per|/)\s?(?:hour|hr|month|mo|year|yr|day|week))?",
    re.IGNORECASE,
)
_SALARY_LABEL_RE = re.compile(
    r"(?:salary|compensation|pay)\s*[:\-]\s*([^\n]{2,80})", re.IGNORECASE
)
_DEADLINE_LABEL_RE = re.compile(
    r"(?:deadline|apply before|closing date|last date|expires?(?:\s+on)?)\s*[:\-]?\s*([^\n]{4,60})",
    re.IGNORECASE,
)

_DATE_FORMATS = (
    "%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%d.%m.%Y",
    "%B %d, %Y", "%B %d %Y", "%d %B %Y", "%b %d, %Y", "%b %d %Y", "%d %b %Y",
    "%Y/%m/%d",
)


def guess_job_type(*texts: str) -> str:
    """Combine employment type + work mode, e.g. 'Remote, Contractual'."""
    blob = " ".join(t for t in texts if t)
    mode = next((label for pattern, label in _WORK_MODE_PATTERNS if re.search(pattern, blob, re.I)), "")
    employment = next(
        (label for pattern, label in _JOB_TYPE_PATTERNS if re.search(pattern, blob, re.I)), ""
    )
    parts = [p for p in (mode, employment) if p]
    return ", ".join(parts) if parts else ""


def guess_location(*texts: str) -> str:
    blob = " ".join(t for t in texts if t)
    for city in _ETHIOPIAN_CITIES:
        if re.search(rf"\b{re.escape(city)}\b", blob, re.I):
            return f"{city}, Ethiopia"
    if re.search(r"\bremote\b|\bwork from home\b|\bworldwide\b|\banywhere\b", blob, re.I):
        return "Remote"
    if re.search(r"\bethiopia\b", blob, re.I):
        return "Ethiopia"
    return ""


def guess_salary(*texts: str) -> str:
    blob = "\n".join(t for t in texts if t)
    labelled = _SALARY_LABEL_RE.search(blob)
    if labelled:
        candidate = normalize_whitespace(labelled.group(1))
        if candidate:
            return truncate(candidate, 120, suffix="")
    match = _SALARY_RE.search(blob)
    if match:
        return normalize_whitespace(match.group(0))
    if re.search(r"\bnegotiable\b", blob, re.I):
        return "Negotiable"
    return ""


def parse_date(value: Any) -> date | None:
    """Best-effort date parsing across the formats feeds actually use."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), tz=timezone.utc).date()
        except (OverflowError, OSError, ValueError):
            return None

    text = normalize_whitespace(str(value))
    if not text:
        return None

    lowered = text.lower()
    today = datetime.now(timezone.utc).date()
    if "today" in lowered:
        return today
    if "tomorrow" in lowered:
        return today + timedelta(days=1)
    rel = re.search(r"in\s+(\d{1,3})\s+day", lowered)
    if rel:
        return today + timedelta(days=int(rel.group(1)))

    # ISO-8601 (with or without timezone)
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        pass

    candidate = re.sub(r"(\d+)(st|nd|rd|th)", r"\1", text, flags=re.I)
    candidate = candidate.replace(",", ", ").strip()
    candidate = re.sub(r"\s+", " ", candidate)
    for fmt in _DATE_FORMATS:
        for attempt in (candidate, candidate.replace(", ", " ")):
            try:
                return datetime.strptime(attempt.strip(), fmt).date()
            except ValueError:
                continue
    return None


def guess_deadline(*texts: str) -> date | None:
    blob = "\n".join(t for t in texts if t)
    match = _DEADLINE_LABEL_RE.search(blob)
    if match:
        parsed = parse_date(match.group(1))
        if parsed:
            return parsed
    return None


def split_company_from_title(title: str) -> tuple[str, str]:
    """
    Many job feeds publish "Company Name: Role Title".

    Returns (company, cleaned_title); company is "" when no split applies.
    """
    match = re.match(r"^([^:]{2,60}?)\s*:\s*(.{4,})$", title.strip())
    if not match:
        return "", title
    company, role = normalize_whitespace(match.group(1)), normalize_whitespace(match.group(2))
    # Guard against real titles that contain a colon ("Note: remote only").
    if len(company.split()) > 6 or company.lower() in {"note", "urgent", "new", "hiring", "job"}:
        return "", title
    return company, role


def guess_company(title: str, description: str, fallback: str = "") -> str:
    """Pull a company out of 'Role at Company' / 'Company is hiring' patterns."""
    if fallback.strip():
        return normalize_whitespace(fallback)
    at_match = re.search(r"\bat\s+([A-Z][\w&.,'\- ]{2,60})$", title.strip())
    if at_match:
        return normalize_whitespace(at_match.group(1)).rstrip(".,")
    hiring = re.search(r"^([A-Z][\w&.,'\- ]{2,60}?)\s+(?:is\s+)?hiring\b", title.strip(), re.I)
    if hiring:
        return normalize_whitespace(hiring.group(1))
    labelled = re.search(r"(?:company|employer|organization)\s*[:\-]\s*([^\n]{2,60})", description, re.I)
    if labelled:
        return normalize_whitespace(labelled.group(1))
    return ""


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

_UNKNOWN_COMPANY = "Unknown Company"


def clean_draft(draft: "JobDraft") -> dict[str, Any] | None:
    """
    Normalize a `JobDraft` into a dict of DB column values.

    Returns None when the record is unusable (no title, or an empty shell).
    """
    settings = get_settings()

    title = normalize_whitespace(strip_html(draft.title))
    if not title:
        return None
    title = truncate(title, 300, suffix="")

    # "Company: Role" feed titles -> separate fields.
    split_company = ""
    if not normalize_whitespace(draft.company):
        split_company, split_title = split_company_from_title(title)
        if split_company:
            title = split_title

    description = normalize_whitespace(strip_html(draft.description))
    # Feed descriptions often repeat the title as the first line - drop it.
    if description.lower().startswith(title.lower()):
        description = description[len(title):].lstrip(" -–:•\n")

    company = (
        guess_company(title, description, draft.company)
        or split_company
        or _UNKNOWN_COMPANY
    )
    company = truncate(company, 200, suffix="")

    job_type = normalize_whitespace(draft.job_type) or guess_job_type(title, description) or "Not specified"
    location = normalize_whitespace(draft.location) or guess_location(title, description) or "Ethiopia"
    salary_text = normalize_whitespace(draft.salary_text) or guess_salary(title, description) or "Negotiable"

    deadline = draft.deadline if isinstance(draft.deadline, date) else parse_date(draft.deadline)
    if deadline is None:
        deadline = guess_deadline(title, description)

    source_url = normalize_whitespace(draft.source_url)
    external_id = normalize_whitespace(draft.external_id) or source_url or content_hash(title, company)

    published_at = draft.published_at
    if isinstance(published_at, datetime):
        published_at = published_at.astimezone(timezone.utc).replace(tzinfo=None) if published_at.tzinfo else published_at

    values: dict[str, Any] = {
        "title": title,
        "company": company,
        "is_company_verified": bool(draft.is_company_verified),
        "company_jobs_posted_count": 0,  # filled in by the pipeline from the DB
        "job_type": truncate(job_type, 150, suffix=""),
        "location": truncate(location, 200, suffix=""),
        "salary_text": truncate(salary_text, 200, suffix=""),
        "deadline": deadline,
        "description": truncate(description, max(200, settings.description_max_chars * 4), suffix="..."),
        "source_name": draft.source_name or "unknown",
        "source_url": source_url[:1000],
        "external_id": external_id[:500],
        "content_hash": content_hash(title, company, description[:1200]),
        "fingerprint": build_fingerprint(title, company),
        "published_at": published_at,
    }
    return values


def passes_filters(values: dict[str, Any]) -> tuple[bool, str]:
    """Apply keyword allow/block lists and the max-age rule."""
    settings = get_settings()
    blob = " ".join(
        str(values.get(key) or "") for key in ("title", "company", "description", "job_type", "location")
    ).lower()

    for word in settings.keyword_blocklist:
        if word.lower() in blob:
            return False, f"blocked keyword '{word}'"

    if settings.keyword_allowlist:
        if not any(word.lower() in blob for word in settings.keyword_allowlist):
            return False, "no allowlist keyword matched"

    published_at = values.get("published_at")
    if isinstance(published_at, datetime) and settings.max_job_age_days > 0:
        age_days = (datetime.utcnow() - published_at).days
        if age_days > settings.max_job_age_days:
            return False, f"too old ({age_days} days)"

    deadline = values.get("deadline")
    if isinstance(deadline, date) and deadline < datetime.now(timezone.utc).date():
        return False, f"deadline passed ({deadline.isoformat()})"

    return True, ""
