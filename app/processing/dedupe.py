"""
Deduplication.

Three layers, cheapest first:

1. Exact:  (source_name, external_id)  - same listing seen again on the same source
2. Hash:   content_hash                - identical content, possibly another source
3. Fuzzy:  normalized title+company similarity, guarded by a description-hash
           comparison - catches lightly edited reposts across sources
"""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any, Iterable, Sequence

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import crud
from app.logging_config import get_logger
from app.processing.cleaner import normalize_key

logger = get_logger(__name__)


@dataclass(frozen=True)
class DuplicateCheck:
    """Result of a duplicate lookup."""

    is_duplicate: bool
    reason: str = ""
    matched_job_id: int | None = None

    def __bool__(self) -> bool:  # pragma: no cover - convenience
        return self.is_duplicate


# Character-level similarity alone rates "Java Engineer" and "Data Engineer"
# as ~0.9, which caused false-positive duplicates. Blending it with a
# word-set (Jaccard) score makes single-word differences count properly.
_SEQUENCE_WEIGHT = 0.6
_TOKEN_WEIGHT = 0.4


def token_jaccard(left: str, right: str) -> float:
    """Word-set overlap of two normalized strings."""
    a = set(normalize_key(left).split())
    b = set(normalize_key(right).split())
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def similarity(left: str, right: str) -> float:
    """Blended similarity in [0, 1]: character sequence + word overlap."""
    a, b = normalize_key(left), normalize_key(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    sequence_score = SequenceMatcher(None, a, b).ratio()
    return _SEQUENCE_WEIGHT * sequence_score + _TOKEN_WEIGHT * token_jaccard(a, b)


def fuzzy_match(
    fingerprint: str,
    known: Iterable[tuple[int, str, str]],
    threshold: float,
    content_hash: str = "",
) -> tuple[int | None, float]:
    """
    Compare a fingerprint against known (id, fingerprint, content_hash) rows.

    Returns the best matching job id and its score, or (None, best_score).
    """
    best_id: int | None = None
    best_score = 0.0
    for job_id, other_fingerprint, other_hash in known:
        if content_hash and other_hash and content_hash == other_hash:
            return job_id, 1.0
        score = similarity(fingerprint, other_fingerprint)
        if score > best_score:
            best_id, best_score = job_id, score
    if best_score >= threshold:
        return best_id, best_score
    return None, best_score


def is_duplicate(
    session: Session,
    values: dict[str, Any],
    known_fingerprints: Sequence[tuple[int, str, str]] | None = None,
) -> DuplicateCheck:
    """Run all dedupe layers for one candidate job."""
    settings = get_settings()

    source_name = values.get("source_name", "")
    external_id = values.get("external_id", "")
    content_hash = values.get("content_hash", "")
    fingerprint = values.get("fingerprint", "")

    # 1. Exact source + external id
    if source_name and external_id:
        existing = crud.get_by_source_external_id(session, source_name, external_id)
        if existing is not None:
            return DuplicateCheck(True, "exact external_id match", existing.id)

    # 2. Identical content hash (any source)
    if content_hash:
        existing = crud.get_by_content_hash(session, content_hash)
        if existing is not None:
            return DuplicateCheck(True, "identical content_hash", existing.id)

    # 3. Fuzzy title+company match
    if fingerprint:
        known = (
            list(known_fingerprints)
            if known_fingerprints is not None
            else crud.get_recent_fingerprints(session)
        )
        matched_id, score = fuzzy_match(
            fingerprint, known, settings.fuzzy_dupe_threshold, content_hash
        )
        if matched_id is not None:
            return DuplicateCheck(True, f"fuzzy match (score={score:.2f})", matched_id)

    return DuplicateCheck(False)
