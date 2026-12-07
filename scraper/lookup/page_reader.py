from __future__ import annotations

from typing import Any

from bs4 import BeautifulSoup

from ..sites._dates import parse_to_iso
from ..sites._jsonld import find_job_posting_jsonld
from ..sites._markdown import html_to_markdown
from ..types import Job, empty_job

GENERIC_SITE_NAME = "web"
REMOTE_LOCATION_TYPE = "TELECOMMUTE"
REMOTE_WORK_TYPE = "remote"
TITLE_COMPANY_SEPARATOR = " at "
DESCRIPTION_SELECTORS = (
    "[itemprop='description']",
    ".job__description",
    "[class*='job-description']",
    "[class*='jobDescription']",
)


class JobPostingPageReader:
    def read_job_from_html(self, html: str, url: str) -> Job | None:
        soup = BeautifulSoup(html, "lxml")
        job_posting = find_job_posting_jsonld(html) or {}
        title = self._read_title(job_posting, soup)
        if not title:
            return None
        company = self._read_company(job_posting, soup)
        job = empty_job(GENERIC_SITE_NAME, title, company)
        job["url"] = url
        job["location"] = self._read_location(job_posting)
        job["work_type"] = self._read_work_type(job_posting)
        job["employment_type"] = self._read_employment_type(job_posting)
        self._fill_salary(job, job_posting)
        job["posted_at"] = parse_to_iso(_read_text(job_posting.get("datePosted")))
        job["posted_date"] = job["posted_at"]
        job["requirements"] = self._read_description(job_posting, soup)
        return job

    def _read_title(self, job_posting: dict[str, Any], soup: BeautifulSoup) -> str | None:
        jsonld_title = _read_text(job_posting.get("title"))
        if jsonld_title:
            return jsonld_title
        og_title = _read_meta_content(soup, "og:title")
        if og_title:
            return og_title
        page_title = soup.title.get_text(" ", strip=True) if soup.title else None
        if page_title:
            return page_title
        heading = soup.find("h1")
        if heading is not None:
            return heading.get_text(" ", strip=True) or None
        return None

    def _read_company(self, job_posting: dict[str, Any], soup: BeautifulSoup) -> str:
        organization = job_posting.get("hiringOrganization")
        if isinstance(organization, dict):
            organization_name = _read_text(organization.get("name"))
            if organization_name:
                return organization_name
        organization_text = _read_text(organization)
        if organization_text:
            return organization_text
        site_name = _read_meta_content(soup, "og:site_name")
        if site_name:
            return site_name
        return self._read_company_from_page_title(soup) or ""

    def _read_company_from_page_title(self, soup: BeautifulSoup) -> str | None:
        if soup.title is None:
            return None
        page_title = soup.title.get_text(" ", strip=True)
        if TITLE_COMPANY_SEPARATOR not in page_title:
            return None
        company = page_title.rsplit(TITLE_COMPANY_SEPARATOR, 1)[1].strip()
        return company or None

    def _read_location(self, job_posting: dict[str, Any]) -> str | None:
        location_node = job_posting.get("jobLocation")
        if isinstance(location_node, list):
            location_node = location_node[0] if location_node else None
        if not isinstance(location_node, dict):
            return None
        address = location_node.get("address")
        if isinstance(address, str):
            return address.strip() or None
        if not isinstance(address, dict):
            return None
        return _join_address_parts(address)

    def _read_work_type(self, job_posting: dict[str, Any]) -> str | None:
        if job_posting.get("jobLocationType") == REMOTE_LOCATION_TYPE:
            return REMOTE_WORK_TYPE
        return None

    def _read_employment_type(self, job_posting: dict[str, Any]) -> str | None:
        employment_type = job_posting.get("employmentType")
        if isinstance(employment_type, list):
            employment_type = employment_type[0] if employment_type else None
        employment_text = _read_text(employment_type)
        if not employment_text:
            return None
        return employment_text.lower().replace(" ", "_").replace("-", "_")

    def _fill_salary(self, job: Job, job_posting: dict[str, Any]) -> None:
        base_salary = job_posting.get("baseSalary")
        if not isinstance(base_salary, dict):
            return
        currency = _read_text(base_salary.get("currency")) or ""
        value_node = base_salary.get("value")
        if not isinstance(value_node, dict):
            return
        low = _read_number(value_node.get("minValue"))
        high = _read_number(value_node.get("maxValue"))
        exact = _read_number(value_node.get("value"))
        if low is None and high is None:
            low = exact
            high = exact
        if low is None and high is None:
            return
        job["salary_min"] = low
        job["salary_max"] = high
        job["salary"] = _build_salary_text(currency, low, high, value_node.get("unitText"))

    def _read_description(self, job_posting: dict[str, Any], soup: BeautifulSoup) -> str | None:
        description = job_posting.get("description")
        if isinstance(description, str) and description.strip():
            return html_to_markdown(description) or None
        for selector in DESCRIPTION_SELECTORS:
            element = soup.select_one(selector)
            if element is None:
                continue
            markdown = html_to_markdown(str(element))
            if markdown:
                return markdown
        return None


def _read_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    stripped_value = value.strip()
    return stripped_value or None


def _read_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def _read_meta_content(soup: BeautifulSoup, property_name: str) -> str | None:
    meta_tag = soup.find("meta", attrs={"property": property_name})
    if meta_tag is None:
        return None
    content = meta_tag.get("content")
    if isinstance(content, str):
        return content.strip() or None
    return None


def _join_address_parts(address: dict[str, Any]) -> str | None:
    address_parts: list[str] = []
    for key in ("addressLocality", "addressRegion", "addressCountry"):
        part = _read_address_part(address.get(key))
        if part and part not in address_parts:
            address_parts.append(part)
    if not address_parts:
        return None
    return ", ".join(address_parts)


def _read_address_part(value: Any) -> str | None:
    if isinstance(value, dict):
        return _read_text(value.get("name"))
    return _read_text(value)


def _build_salary_text(currency: str, low: float | None, high: float | None, unit_text: Any) -> str:
    amounts = [_format_amount(amount) for amount in (low, high) if amount is not None]
    unique_amounts = list(dict.fromkeys(amounts))
    salary_text = f"{currency} {' - '.join(unique_amounts)}".strip()
    unit = _read_text(unit_text)
    if unit:
        return f"{salary_text} per {unit.lower()}"
    return salary_text


def _format_amount(amount: float) -> str:
    return f"{amount:,.0f}"
