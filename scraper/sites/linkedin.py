from __future__ import annotations

import re

from bs4 import BeautifulSoup, Tag

from ..types import Job, empty_job
from ._dates import parse_to_iso
from ._markdown import html_to_markdown
from .base import Scraper

_NO_SENIORITY_TEXT = "not applicable"
_SENIORITY_HEADING = "seniority level"
_EMPLOYMENT_TYPE_HEADING = "employment type"
_JOB_ID_RE = re.compile(r"/jobs/view/[^/]*?-?(\d{6,})(?:/|\?|$)")


def _extract_job_id(url: str | None) -> str | None:
    if not url:
        return None
    match = _JOB_ID_RE.search(url)
    return match.group(1) if match else None


def _read_text(element: Tag | None) -> str | None:
    if element is None:
        return None
    return element.get_text(" ", strip=True) or None


def _read_job_criteria(soup: BeautifulSoup) -> dict[str, str]:
    criteria: dict[str, str] = {}
    for criterion in soup.select(".description__job-criteria-item"):
        heading = _read_text(criterion.select_one("h3"))
        value = _read_text(criterion.select_one("span"))
        if heading and value:
            criteria[heading.lower()] = value
    return criteria


def _to_lower_snake(value: str | None) -> str | None:
    if not value:
        return None
    return value.lower().replace(" ", "_").replace("-", "_")


class LinkedinScraper(Scraper):
    name = "linkedin"

    def parse_detail(self, html: str) -> str | None:
        soup = BeautifulSoup(html, "lxml")
        for selector in (
            ".show-more-less-html__markup",
            ".description__text",
            ".jobs-box__html-content",
        ):
            el = soup.select_one(selector)
            if el:
                text = html_to_markdown(str(el))
                if text:
                    return text
        return None

    def parse_job_page(self, html: str) -> Job | None:
        soup = BeautifulSoup(html, "lxml")
        title = _read_text(soup.select_one(".top-card-layout__title"))
        company = _read_text(soup.select_one(".topcard__org-name-link"))
        if not title or not company:
            return None
        job = empty_job(self.name, title, company)
        job["location"] = _read_text(soup.select_one(".topcard__flavor--bullet"))
        job["posted_date"] = _read_text(soup.select_one(".posted-time-ago__text"))
        job["posted_at"] = parse_to_iso(job["posted_date"])
        criteria = _read_job_criteria(soup)
        job["employment_type"] = _to_lower_snake(criteria.get(_EMPLOYMENT_TYPE_HEADING))
        seniority = criteria.get(_SENIORITY_HEADING)
        if seniority and seniority.lower() != _NO_SENIORITY_TEXT:
            job["experience_level"] = seniority.lower()
        job["requirements"] = self.parse_detail(html)
        return job

    def parse(self, html: str) -> list[Job]:
        soup = BeautifulSoup(html, "lxml")
        cards = soup.select("li") or soup.select("div.base-search-card")
        results: list[Job] = []
        for card in cards:
            title_el = card.select_one("h3.base-search-card__title") or card.select_one(
                ".base-search-card__title"
            )
            company_el = card.select_one("h4.base-search-card__subtitle a") or card.select_one(
                ".base-search-card__subtitle"
            )
            loc_el = card.select_one(".job-search-card__location")
            link_el = card.select_one("a.base-card__full-link") or card.select_one(
                "a[href*='/jobs/view/']"
            )
            posted_el = card.select_one("time.job-search-card__listdate") or card.select_one(
                "time.job-search-card__listdate--new"
            )

            title = title_el.get_text(" ", strip=True) if title_el else None
            company = company_el.get_text(" ", strip=True) if company_el else None
            location = loc_el.get_text(" ", strip=True) if loc_el else None
            href_value = link_el.get("href") if link_el else None
            href = str(href_value) if href_value else None
            url = href.split("?", 1)[0] if href else None

            posted_date: str | None = None
            if posted_el is not None:
                datetime_attr = posted_el.get("datetime")
                if isinstance(datetime_attr, str) and datetime_attr:
                    posted_date = datetime_attr
                else:
                    posted_date = posted_el.get_text(" ", strip=True) or None

            if title and company:
                job = empty_job(self.name, title, company)
                job["location"] = location
                job["url"] = url
                job["posted_date"] = posted_date
                job["job_id"] = _extract_job_id(url)
                results.append(job)
        return results
