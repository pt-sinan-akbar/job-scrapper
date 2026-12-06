from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import patch

import pytest

import scraper.duplicate_jobs as duplicate_jobs
from scraper.duplicate_jobs import (
    ScrapedJob,
    build_company_key,
    build_title_key,
    find_duplicate_job_positions,
    is_same_job_location,
)
from scraper.sites._location import build_wilayah_index
from scraper.types import Job, empty_job
from tests.wilayah_rows import WILAYAH_ROWS

SITE_ORDER = ["jobstreet", "glints", "linkedin"]
KEYWORD_ORDER = ["backend", "python"]
LOCATION_INDEX = build_wilayah_index(WILAYAH_ROWS)


@pytest.fixture(autouse=True)
def _use_test_location_index() -> Iterator[None]:
    with patch.object(duplicate_jobs, "get_location_index", return_value=LOCATION_INDEX):
        yield


def _build_job(
    site: str,
    title: str,
    company: str,
    location: str | None = "Jakarta Selatan",
    url: str | None = None,
    job_id: str | None = None,
) -> Job:
    job = empty_job(site, title, company)
    job["location"] = location
    job["url"] = url or f"https://{site}.example/jobs/{company}/{title}".replace(" ", "-")
    job["job_id"] = job_id
    return job


def _build_scraped_job(job: Job, keyword: str = "backend", position: int = 0) -> ScrapedJob:
    return ScrapedJob((keyword, job["site"]), position, job)


def _find_dropped_positions(scraped_jobs: list[ScrapedJob]) -> set[tuple[tuple[str, str], int]]:
    return find_duplicate_job_positions(scraped_jobs, SITE_ORDER, KEYWORD_ORDER)


def test_no_jobs_drops_nothing():
    assert _find_dropped_positions([]) == set()


def test_same_job_on_two_sites_keeps_the_earlier_site_on_a_tie():
    jobstreet_job = _build_job("jobstreet", "Backend Engineer", "PT Foo Teknologi Tbk")
    glints_job = _build_job("glints", "Backend Engineer", "Foo Teknologi")

    dropped_positions = _find_dropped_positions(
        [_build_scraped_job(glints_job), _build_scraped_job(jobstreet_job)]
    )

    assert dropped_positions == {(("backend", "glints"), 0)}


def test_copy_with_more_filled_fields_stays():
    jobstreet_job = _build_job("jobstreet", "Backend Engineer", "PT Foo")
    glints_job = _build_job("glints", "Backend Engineer", "Foo")
    glints_job["salary"] = "IDR 10jt - 15jt"

    dropped_positions = _find_dropped_positions(
        [_build_scraped_job(jobstreet_job), _build_scraped_job(glints_job)]
    )

    assert dropped_positions == {(("backend", "jobstreet"), 0)}


def test_same_job_id_on_one_site_under_two_keywords_keeps_the_first_keyword():
    backend_copy = _build_job("jobstreet", "Backend Engineer", "Foo", job_id="123")
    python_copy = _build_job("jobstreet", "Python Backend Developer", "Foo", job_id="123")

    dropped_positions = _find_dropped_positions(
        [_build_scraped_job(python_copy, "python"), _build_scraped_job(backend_copy, "backend")]
    )

    assert dropped_positions == {(("python", "jobstreet"), 0)}


def test_same_url_with_different_tracking_params_is_one_job():
    first_copy = _build_job(
        "linkedin", "Backend Engineer", "Foo", url="https://www.linkedin.com/jobs/view/9?refId=a"
    )
    second_copy = _build_job(
        "linkedin", "Data Engineer", "Bar", url="https://linkedin.com/jobs/view/9/?trackingId=b"
    )

    dropped_positions = _find_dropped_positions(
        [_build_scraped_job(first_copy, "backend"), _build_scraped_job(second_copy, "python")]
    )

    assert dropped_positions == {(("python", "linkedin"), 0)}


def test_url_id_param_is_not_treated_as_tracking():
    first_job = _build_job(
        "glints", "QA Engineer", "Foo", location="Jakarta", url="https://x.example/viewjob?jk=1"
    )
    second_job = _build_job(
        "glints", "Data Analyst", "Bar", location="Bandung", url="https://x.example/viewjob?jk=2"
    )

    assert (
        _find_dropped_positions(
            [_build_scraped_job(first_job, position=0), _build_scraped_job(second_job, position=1)]
        )
        == set()
    )


def test_same_title_and_company_in_different_cities_are_kept():
    jakarta_job = _build_job("jobstreet", "Backend Engineer", "Foo", location="Jakarta Selatan")
    bandung_job = _build_job("glints", "Backend Engineer", "Foo", location="Bandung")

    assert (
        _find_dropped_positions([_build_scraped_job(jakarta_job), _build_scraped_job(bandung_job)])
        == set()
    )


def test_different_companies_with_the_same_title_are_kept():
    foo_job = _build_job("jobstreet", "Backend Engineer", "Foo")
    bar_job = _build_job("glints", "Backend Engineer", "Bar")

    assert (
        _find_dropped_positions([_build_scraped_job(foo_job), _build_scraped_job(bar_job)]) == set()
    )


def test_placeholder_company_names_never_merge():
    first_job = _build_job("jobstreet", "Backend Engineer", "Confidential")
    second_job = _build_job("glints", "Backend Engineer", "Confidential")

    assert (
        _find_dropped_positions([_build_scraped_job(first_job), _build_scraped_job(second_job)])
        == set()
    )


def test_blank_location_merges_with_a_located_copy():
    located_job = _build_job("jobstreet", "Backend Engineer", "Foo", location="Jakarta Selatan")
    blank_location_job = _build_job("glints", "Backend Engineer", "Foo", location=None)

    dropped_positions = _find_dropped_positions(
        [_build_scraped_job(located_job), _build_scraped_job(blank_location_job)]
    )

    assert dropped_positions == {(("backend", "glints"), 0)}


@pytest.mark.parametrize(
    ("first_title", "second_title", "is_duplicate"),
    [
        ("Sr. Backend Engineer (Urgent)", "Senior Backend Engineer", True),
        ("Backend Engineer - Jakarta", "Backend Engineer", True),
        ("Backend Engineer | WFH", "backend engineer", True),
        ("Senior Backend Engineer", "Backend Engineer", False),
        ("Backend Engineer (Java)", "Backend Engineer (Go)", False),
        ("C++ Developer", "C# Developer", False),
        ("Hiring Manager", "Manager", False),
    ],
)
def test_title_variants(first_title: str, second_title: str, is_duplicate: bool):
    first_job = _build_job("jobstreet", first_title, "Foo")
    second_job = _build_job("glints", second_title, "Foo")

    dropped_positions = _find_dropped_positions(
        [_build_scraped_job(first_job), _build_scraped_job(second_job)]
    )

    assert (len(dropped_positions) == 1) is is_duplicate


@pytest.mark.parametrize(
    ("first_location", "second_location", "is_same"),
    [
        ("Jakarta", "Jakarta Selatan, DKI Jakarta", True),
        ("Jakarta Selatan, DKI Jakarta", "Jakarta Selatan", True),
        ("Jakarta Barat, DKI Jakarta", "Jakarta Selatan, DKI Jakarta", False),
        ("Jakarta, Indonesia", "Bandung, Indonesia", False),
        ("Indonesia", "Bandung", True),
        ("Kota Tangerang", "Tangerang", True),
        ("Singapore", "Singapore", True),
        ("Remote", "Jakarta", False),
        (None, "Bandung", True),
    ],
)
def test_location_compatibility(first_location: str | None, second_location: str, is_same: bool):
    assert is_same_job_location(first_location, second_location, LOCATION_INDEX) is is_same


def test_without_region_index_only_the_same_city_text_matches():
    assert is_same_job_location("Jakarta Selatan, DKI Jakarta", "Jakarta Selatan", None) is True
    assert is_same_job_location("Jakarta", "Jakarta Selatan", None) is False


@pytest.mark.parametrize(
    ("company", "company_key"),
    [
        ("PT. Foo Teknologi Tbk.", "foo teknologi"),
        ("Foo Pte Ltd", "foo"),
        ("PT", None),
        ("", None),
        (None, None),
        ("Perusahaan Rahasia", None),
        ("Company Confidential", None),
    ],
)
def test_build_company_key(company: str | None, company_key: str | None):
    assert build_company_key(company) == company_key


def test_build_title_key_returns_none_for_noise_only_title():
    assert build_title_key("Urgent!!", LOCATION_INDEX) is None


def test_copy_without_city_never_joins_two_cities():
    jakarta_job = _build_job("jobstreet", "Backend Engineer", "Foo", location="Jakarta Selatan")
    bandung_job = _build_job("linkedin", "Backend Engineer", "Foo", location="Bandung")
    no_city_job = _build_job("glints", "Backend Engineer", "Foo", location="Indonesia")
    no_city_job["salary"] = "IDR 10jt"
    no_city_job["work_type"] = "Full time"

    dropped_positions = _find_dropped_positions(
        [
            _build_scraped_job(no_city_job),
            _build_scraped_job(jakarta_job),
            _build_scraped_job(bandung_job),
        ]
    )

    assert dropped_positions == {(("backend", "glints"), 0)}


@pytest.mark.parametrize(
    ("first_title", "second_title", "is_duplicate"),
    [
        ("Ingénieur Logiciel", "ingénieur logiciel", True),
        ("Ingénieur Logiciel", "Ingenieur Data", False),
        ("ソフトウェアエンジニア", "ソフトウェアエンジニア", True),
        ("snake_case_title", "snake case title", True),
    ],
)
def test_non_ascii_titles(first_title: str, second_title: str, is_duplicate: bool):
    first_job = _build_job("jobstreet", first_title, "Foo")
    second_job = _build_job("glints", second_title, "Foo")

    dropped_positions = _find_dropped_positions(
        [_build_scraped_job(first_job), _build_scraped_job(second_job)]
    )

    assert (len(dropped_positions) == 1) is is_duplicate
