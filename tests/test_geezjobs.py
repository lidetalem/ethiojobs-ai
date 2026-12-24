from app.processing.cleaner import clean_draft
from app.sources.geezjobs_source import GeezJobsSource, parse_geezjobs_title

SAMPLE = """<?xml version='1.0' encoding='UTF-8'?>
<rss version='2.0'><channel><title>GeezJobs</title>
<item><title>Site Store Clerk job at Ayat Share Company - December, 2026</title>
<link>https://geezjobs.com/job-detail/site-store-clerk-ayat-share-company</link>
<description>Job SummaryWe are seeking a responsible Warehouse Assistant.+nbsp;Apply now.</description></item>
<item><title>Freelance Website Designer &amp; Developer job at Consol Construction Solutions Plc - November, 2026</title>
<link>https://geezjobs.com/job-detail/freelance-website-designer-developer-consol</link>
<description>About the AssignmentReview the website +amp; improve it.</description></item>
</channel></rss>"""


class FakeResponse:
    content = SAMPLE.encode()


def test_title_parsing():
    assert parse_geezjobs_title("Site Store Clerk job at Ayat Share Company - December, 2026") == (
        "Site Store Clerk", "Ayat Share Company"
    )
    assert parse_geezjobs_title("Unstructured listing") == ("Unstructured listing", "")


def test_fetch_and_clean(monkeypatch):
    source = GeezJobsSource()
    monkeypatch.setattr(source, "http_get", lambda url, **kwargs: FakeResponse())
    drafts = source.fetch()
    assert len(drafts) == 2
    first = clean_draft(drafts[0])
    assert first["title"] == "Site Store Clerk"
    assert first["company"] == "Ayat Share Company"
    assert first["location"] == "Ethiopia"
    assert "+nbsp;" not in first["description"]
    second = clean_draft(drafts[1])
    assert second["company"] == "Consol Construction Solutions Plc"
    assert "&" in second["title"]
    assert "+amp;" not in second["description"]
