from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from ..api.client import ApiClient
from ..api.glints import GlintsApi
from ..api.indeed import IndeedApi
from ..api.jobstreet import JobstreetApi
from ..api.linkedin import LinkedinApi
from ..config_loader import ConfigError, read_proxy_url_from_env
from ..html_downloaders.base import FallbackHtmlDownloader
from ..html_downloaders.curl_cffi import CurlCffiHtmlDownloader
from ..html_downloaders.playwright import PlaywrightHtmlDownloader
from ..log import get_scraper_logger
from ..types import Job
from .job_ids import read_job_id_for_site
from .page_reader import JobPostingPageReader
from .site_detection import find_site_for_url
from .url_guard import is_public_http_url

_LOG = get_scraper_logger()

STATUS_FOUND = "found"
STATUS_REJECTED = "rejected"
STATUS_UNREADABLE = "unreadable"
REJECTED_MESSAGE = "This link can't be opened. Use a public http or https job link"
UNREADABLE_MESSAGE = "Couldn't read job details from this link. Fill the fields by hand"


class JobLookupApi(Protocol):
    def look_up(self, job_id: str) -> Job: ...


SITE_READER_FACTORIES: dict[str, Callable[[ApiClient], JobLookupApi]] = {
    "jobstreet": JobstreetApi,
    "glints": GlintsApi,
    "linkedin": LinkedinApi,
    "indeed": IndeedApi,
}


@dataclass(frozen=True)
class JobLookupOutcome:
    status: str
    job: Job | None
    message: str | None

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, "job": self.job, "message": self.message}


class JobPostLookup:
    def __init__(self, proxy_url: str | None = None) -> None:
        self._proxy_url = proxy_url
        self._page_reader = JobPostingPageReader()

    def look_up_job(self, url: str) -> JobLookupOutcome:
        job_url = url.strip()
        if not is_public_http_url(job_url):
            return JobLookupOutcome(STATUS_REJECTED, None, REJECTED_MESSAGE)
        job = self._read_job_with_site_reader(job_url)
        if job is None:
            job = self._read_job_with_page_reader(job_url)
        if job is None:
            return JobLookupOutcome(STATUS_UNREADABLE, None, UNREADABLE_MESSAGE)
        return JobLookupOutcome(STATUS_FOUND, job, None)

    def _read_job_with_site_reader(self, job_url: str) -> Job | None:
        site_name = find_site_for_url(job_url)
        if site_name is None:
            return None
        job_id = read_job_id_for_site(site_name, job_url)
        if job_id is None:
            return None
        site_reader = SITE_READER_FACTORIES[site_name](ApiClient(proxy=self._proxy_url))
        try:
            job = site_reader.look_up(job_id)
        except Exception as exc:
            _LOG.warning("[lookup] %s reader failed: %s", site_name, exc)
            return None
        if not _has_title_and_company(job):
            return None
        return {**job, "url": job_url}

    def _read_job_with_page_reader(self, job_url: str) -> Job | None:
        html_downloader = FallbackHtmlDownloader(
            [
                CurlCffiHtmlDownloader(proxy=self._proxy_url, url_guard=is_public_http_url),
                PlaywrightHtmlDownloader(proxy=self._proxy_url, url_guard=is_public_http_url),
            ]
        )
        download = html_downloader.download_html(job_url)
        if not download.html:
            return None
        job = self._page_reader.read_job_from_html(download.html, job_url)
        if job is None:
            return None
        if not _has_title_and_company(job):
            return None
        return job


def build_job_post_lookup() -> JobPostLookup:
    return JobPostLookup(proxy_url=_read_proxy_url())


def _read_proxy_url() -> str | None:
    try:
        return read_proxy_url_from_env()
    except ConfigError:
        return None


def _has_title_and_company(job: Job) -> bool:
    return bool(job["title"].strip()) and bool(job["company"].strip())
