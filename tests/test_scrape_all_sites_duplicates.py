from __future__ import annotations

from typing import Any

import pytest

from scraper import runner
from scraper.config_loader import CONCURRENCY_ENV_VAR, parse_job_settings_into_app_config
from scraper.sites._projection import pick_allowed_fields_from_jobs
from scraper.types import empty_job

KEYWORDS = ["devops", "qa"]
SETTINGS: dict[str, Any] = {
    "sites": {
        "jobstreet": {
            "limit": 3,
            "url_template": "https://id.jobstreet.com/id/{keyword_slug}-jobs",
        },
        "glints": {
            "limit": 3,
            "url_template": "https://glints.com/id/opportunities/jobs/explore?keyword={keyword}",
        },
    },
}


def _fake_scrape_same_job_everywhere(
    scraper: Any,
    html_downloader: Any,
    keyword: str,
    fields: frozenset[str],
    *args: Any,
    **kwargs: Any,
) -> runner.FilteredAndRawPayloads:
    job = empty_job(scraper.name, "Backend Engineer", "PT Foo")
    job["matched_keyword"] = keyword
    job["location"] = "Jakarta Selatan"
    job["url"] = f"https://{scraper.name}.example/foo-backend"
    return runner.FilteredAndRawPayloads(
        filtered={
            "keyword": keyword,
            "fields": sorted(fields),
            "count": 1,
            "jobs": pick_allowed_fields_from_jobs([job], fields),
        },
        raw={"keyword": keyword, "count": 1, "jobs": [dict(job)]},
        kept_jobs=(job,),
    )


@pytest.mark.parametrize("concurrency", [1, 4])
def test_same_job_across_sites_and_keywords_is_listed_once(
    monkeypatch: pytest.MonkeyPatch, concurrency: int
):
    monkeypatch.setattr(runner, "scrape_site_for_keyword", _fake_scrape_same_job_everywhere)
    monkeypatch.setenv(CONCURRENCY_ENV_VAR, str(concurrency))

    scrape_output = runner.scrape_all_sites(
        parse_job_settings_into_app_config(SETTINGS, None), keywords=KEYWORDS
    )

    filtered_counts: dict[tuple[str, str], int] = {}
    for keyword_site_pair, payloads in scrape_output.results.items():
        filtered_counts[keyword_site_pair] = payloads.filtered["count"]
        assert len(payloads.filtered["jobs"]) == payloads.filtered["count"]
        assert payloads.raw["count"] == 1
    assert filtered_counts == {
        ("devops", "jobstreet"): 1,
        ("devops", "glints"): 0,
        ("qa", "jobstreet"): 0,
        ("qa", "glints"): 0,
    }


def test_error_payloads_pass_through_untouched(monkeypatch: pytest.MonkeyPatch):
    error_payloads = runner.build_keyword_site_pair_error_payloads("devops", "crashed: X")
    monkeypatch.setattr(runner, "scrape_site_for_keyword", lambda *args, **kwargs: error_payloads)
    monkeypatch.setenv(CONCURRENCY_ENV_VAR, "1")

    scrape_output = runner.scrape_all_sites(
        parse_job_settings_into_app_config(SETTINGS, None), keywords=["devops"]
    )

    assert scrape_output.get_payloads_for_keyword_and_site("devops", "glints") == error_payloads
