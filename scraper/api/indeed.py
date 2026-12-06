from __future__ import annotations

from typing import Any

from ..sites._markdown import html_to_markdown
from ..sites.indeed import (
    _INDEED_API_HEADERS,
    _INDEED_API_URL,
    _format_salary,
    _iso_from_millis,
)
from ..types import Job, empty_job
from .client import ApiClient, ApiError, graphql_data

JOB_URL = "https://id.indeed.com/viewjob?jk={job_id}"
LOOKUP_QUERY = """
query GetJob($jobKey: ID!) {
  jobData(input: {jobKeys: [$jobKey]}) {
    results {
      job {
        key
        title
        datePublished
        description { html }
        location { city formatted { long short } }
        employer { name }
        attributes { label }
        compensation {
          estimated {
            currencyCode
            baseSalary { unitOfWork range { ... on Range { min max } } }
          }
        }
      }
    }
  }
}
"""
EMPLOYMENT_TYPE_LABELS = {
    "full-time": "full_time",
    "part-time": "part_time",
    "contract": "contract",
    "internship": "internship",
    "temporary": "temporary",
    "freelance": "freelance",
}
WORK_TYPE_LABELS = {
    "remote": "remote",
    "hybrid": "hybrid",
}


class IndeedApi:
    name = "indeed"

    def __init__(self, client: ApiClient) -> None:
        self._client = client

    def look_up(self, job_id: str) -> Job:
        body = {"query": LOOKUP_QUERY, "variables": {"jobKey": job_id}}
        payload = self._client.post_json(_INDEED_API_URL, body, headers=_INDEED_API_HEADERS)
        job_entry = _read_first_job_entry(graphql_data(payload, "jobData"))
        if job_entry is None:
            raise ApiError("bad_shape", "jobData has no job")
        return _convert_entry_to_job(job_entry, job_id)


def _read_first_job_entry(job_data: Any) -> dict[str, Any] | None:
    if not isinstance(job_data, dict):
        return None
    job_results = job_data.get("results")
    if not isinstance(job_results, list) or not job_results:
        return None
    first_result = job_results[0]
    if not isinstance(first_result, dict):
        return None
    job_entry = first_result.get("job")
    if not isinstance(job_entry, dict):
        return None
    return job_entry


def _convert_entry_to_job(job_entry: dict[str, Any], job_id: str) -> Job:
    title = job_entry.get("title") or ""
    company = _read_company(job_entry)
    attribute_labels = _read_attribute_labels(job_entry)
    posted_at = _iso_from_millis(job_entry.get("datePublished"))
    job = empty_job(IndeedApi.name, title, company)
    job["job_id"] = job_id
    job["url"] = JOB_URL.format(job_id=job_id)
    job["location"] = _read_location(job_entry)
    job["salary"] = _format_salary(job_entry.get("compensation"))
    job["posted_at"] = posted_at
    job["posted_date"] = posted_at
    job["employment_type"] = _find_label_value(attribute_labels, EMPLOYMENT_TYPE_LABELS)
    job["work_type"] = _find_label_value(attribute_labels, WORK_TYPE_LABELS)
    job["requirements"] = html_to_markdown(_read_description_html(job_entry))
    return job


def _read_company(job_entry: dict[str, Any]) -> str:
    employer = job_entry.get("employer")
    if not isinstance(employer, dict):
        return ""
    return employer.get("name") or ""


def _read_location(job_entry: dict[str, Any]) -> str | None:
    location_node = job_entry.get("location")
    if not isinstance(location_node, dict):
        return None
    formatted = location_node.get("formatted")
    if isinstance(formatted, dict) and formatted.get("long"):
        return formatted["long"]
    return location_node.get("city")


def _read_description_html(job_entry: dict[str, Any]) -> str | None:
    description = job_entry.get("description")
    if not isinstance(description, dict):
        return None
    return description.get("html")


def _read_attribute_labels(job_entry: dict[str, Any]) -> list[str]:
    attributes = job_entry.get("attributes")
    if not isinstance(attributes, list):
        return []
    attribute_labels: list[str] = []
    for attribute in attributes:
        if not isinstance(attribute, dict):
            continue
        label = attribute.get("label")
        if isinstance(label, str):
            attribute_labels.append(label.strip().lower())
    return attribute_labels


def _find_label_value(attribute_labels: list[str], label_values: dict[str, str]) -> str | None:
    for label in attribute_labels:
        if label in label_values:
            return label_values[label]
    return None
