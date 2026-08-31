"""Unit tests for cleaning + deduplication."""

from __future__ import annotations

from app.db import crud
from app.processing.cleaner import build_fingerprint, clean_draft, content_hash, passes_filters
from app.processing.cleaner import split_company_from_title
from app.processing.dedupe import fuzzy_match, is_duplicate, similarity, token_jaccard
from app.sources.base import JobDraft


def make_values(title: str, company: str, description: str = "Great role", source: str = "rss:test",
                external_id: str = "abc-1") -> dict:
    return {
        "title": title,
        "company": company,
        "description": description,
        "source_name": source,
        "external_id": external_id,
        "content_hash": content_hash(title, company, description),
        "fingerprint": build_fingerprint(title, company),
    }


# ---------------------------------------------------------------------------
# similarity / fuzzy_match
# ---------------------------------------------------------------------------


def test_similarity_is_normalized():
    assert similarity("Senior Python Developer", "senior python developer!") == 1.0
    assert similarity("", "anything") == 0.0
    assert similarity("Python Developer", "Truck Driver") < 0.5


def test_fuzzy_match_finds_near_duplicate():
    known = [(1, build_fingerprint("Senior Python Developer", "Adama Tech"), "hash-a")]
    candidate = build_fingerprint("Senior Python Developer!", "Adama Tech PLC")
    matched_id, score = fuzzy_match(candidate, known, threshold=0.85)
    assert matched_id == 1
    assert score >= 0.85


def test_similarity_penalizes_single_word_differences():
    # Regression: character similarity alone rated these as duplicates.
    score = similarity(
        build_fingerprint("Java Engineer - Latin America", "Azumo"),
        build_fingerprint("Data Engineer - Latin America", "Azumo"),
    )
    assert score < 0.88


def test_token_jaccard():
    assert token_jaccard("python developer", "python developer") == 1.0
    assert token_jaccard("python developer", "java developer") == 1 / 3
    assert token_jaccard("", "x") == 0.0


def test_fuzzy_match_rejects_different_job():
    known = [(1, build_fingerprint("Senior Python Developer", "Adama Tech"), "hash-a")]
    candidate = build_fingerprint("Warehouse Guard", "Bahir Dar Logistics")
    matched_id, _ = fuzzy_match(candidate, known, threshold=0.85)
    assert matched_id is None


def test_fuzzy_match_shortcuts_on_identical_content_hash():
    known = [(9, "totally different fingerprint", "same-hash")]
    matched_id, score = fuzzy_match("unrelated", known, threshold=0.99, content_hash="same-hash")
    assert (matched_id, score) == (9, 1.0)


# ---------------------------------------------------------------------------
# is_duplicate against the database
# ---------------------------------------------------------------------------


def test_new_job_is_not_duplicate(db_session):
    assert is_duplicate(db_session, make_values("Data Analyst", "Zemen Co")).is_duplicate is False


def test_exact_external_id_is_duplicate(db_session):
    values = make_values("Data Analyst", "Zemen Co")
    crud.insert_job(db_session, values)
    db_session.commit()

    again = make_values("Data Analyst", "Zemen Co")
    check = is_duplicate(db_session, again)
    assert check.is_duplicate
    assert "external_id" in check.reason


def test_same_content_from_another_source_is_duplicate(db_session):
    crud.insert_job(db_session, make_values("Data Analyst", "Zemen Co"))
    db_session.commit()

    other = make_values("Data Analyst", "Zemen Co", source="rss:other", external_id="xyz-99")
    check = is_duplicate(db_session, other)
    assert check.is_duplicate
    assert "content_hash" in check.reason


def test_edited_repost_caught_by_fuzzy_layer(db_session):
    crud.insert_job(db_session, make_values("Senior Python Developer", "Adama Tech"))
    db_session.commit()

    repost = make_values(
        "Senior Python Developer",
        "Adama Tech",
        description="Great role - updated with extra benefits and details.",
        source="rss:another",
        external_id="different-id",
    )
    check = is_duplicate(db_session, repost)
    assert check.is_duplicate
    assert "fuzzy" in check.reason


def test_distinct_jobs_both_stored(db_session):
    crud.insert_job(db_session, make_values("Senior Python Developer", "Adama Tech"))
    db_session.commit()

    other = make_values(
        "Warehouse Guard", "Bahir Dar Logistics",
        description="Night shift security duties.", external_id="guard-1",
    )
    assert is_duplicate(db_session, other).is_duplicate is False


def test_company_job_count(db_session):
    crud.insert_job(db_session, make_values("Role A", "Zemen Co", external_id="a"))
    crud.insert_job(db_session, make_values("Role B", "zemen co", external_id="b"))
    db_session.commit()
    assert crud.count_company_jobs(db_session, "Zemen Co") == 2


# ---------------------------------------------------------------------------
# cleaner
# ---------------------------------------------------------------------------


def test_clean_draft_strips_html_and_infers_fields():
    draft = JobDraft(
        title="  Remote <b>Python</b> Developer at Zemen Tech  ",
        description="<p>We need a dev.</p><ul><li>Django</li></ul> Salary: ETB 30,000 per month",
        source_name="rss:test",
        source_url="https://example.com/job/1",
    )
    values = clean_draft(draft)
    assert values is not None
    assert values["title"] == "Remote Python Developer at Zemen Tech"
    assert "<" not in values["description"]
    assert "Django" in values["description"]
    assert values["company"] == "Zemen Tech"
    assert "Remote" in values["job_type"]
    assert values["location"] == "Remote"
    assert "30,000" in values["salary_text"]
    assert values["external_id"] == "https://example.com/job/1"


def test_company_colon_title_is_split():
    assert split_company_from_title("Azumo: Data Engineer - Latin America") == (
        "Azumo",
        "Data Engineer - Latin America",
    )
    # Titles that merely contain a colon are left alone.
    assert split_company_from_title("Note: remote only")[0] == ""
    assert split_company_from_title("Data Engineer")[0] == ""


def test_clean_draft_splits_company_from_feed_title():
    values = clean_draft(
        JobDraft(
            title="Azumo: Data Engineer - Latin America",
            description="Remote role.",
            source_name="rss:test",
            source_url="https://example.com/1",
        )
    )
    assert values is not None
    assert values["company"] == "Azumo"
    assert values["title"] == "Data Engineer - Latin America"


def test_clean_draft_rejects_empty_title():
    assert clean_draft(JobDraft(title="   ")) is None


def test_blocklist_filter(monkeypatch):
    monkeypatch.setenv("KEYWORD_BLOCKLIST", "pyramid,forex signals")
    from app import config

    config.reload_settings()
    try:
        keep, reason = passes_filters(
            {"title": "Join our pyramid scheme", "company": "X", "description": "", "job_type": "", "location": ""}
        )
        assert keep is False
        assert "pyramid" in reason
    finally:
        monkeypatch.delenv("KEYWORD_BLOCKLIST", raising=False)
        config.reload_settings()


def test_allowlist_filter(monkeypatch):
    monkeypatch.setenv("KEYWORD_ALLOWLIST", "developer,designer")
    from app import config

    config.reload_settings()
    try:
        base = {"company": "X", "description": "", "job_type": "", "location": ""}
        assert passes_filters({**base, "title": "Backend Developer"})[0] is True
        assert passes_filters({**base, "title": "Truck Driver"})[0] is False
    finally:
        monkeypatch.delenv("KEYWORD_ALLOWLIST", raising=False)
        config.reload_settings()
