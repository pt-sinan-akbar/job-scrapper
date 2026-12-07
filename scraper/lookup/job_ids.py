from __future__ import annotations

import re
from collections.abc import Callable
from urllib.parse import parse_qs, urlparse

from ..sites.linkedin import _extract_job_id

_JOBSTREET_PATH_ID_RE = re.compile(r"/job/(\d+)")
_GLINTS_PATH_ID_RE = re.compile(
    r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/?$", re.IGNORECASE
)
_DIGITS_RE = re.compile(r"\d+")
_INDEED_JOB_KEY_RE = re.compile(r"[0-9a-f]{16}", re.IGNORECASE)


def read_job_id_for_site(site_name: str, url: str) -> str | None:
    job_id_reader = JOB_ID_READERS.get(site_name)
    if job_id_reader is None:
        return None
    return job_id_reader(url)


def read_jobstreet_job_id(url: str) -> str | None:
    path_match = _JOBSTREET_PATH_ID_RE.search(urlparse(url).path)
    if path_match:
        return path_match.group(1)
    return _read_numeric_query_param(url, "jobId")


def read_glints_job_id(url: str) -> str | None:
    path_match = _GLINTS_PATH_ID_RE.search(urlparse(url).path)
    if path_match:
        return path_match.group(1).lower()
    return None


def read_linkedin_job_id(url: str) -> str | None:
    job_id = _extract_job_id(urlparse(url).path)
    if job_id:
        return job_id
    return _read_numeric_query_param(url, "currentJobId")


def read_indeed_job_id(url: str) -> str | None:
    query_params = parse_qs(urlparse(url).query)
    param_values = query_params.get("jk") or query_params.get("vjk")
    if not param_values:
        return None
    if _INDEED_JOB_KEY_RE.fullmatch(param_values[0]):
        return param_values[0].lower()
    return None


def _read_numeric_query_param(url: str, param_name: str) -> str | None:
    param_values = parse_qs(urlparse(url).query).get(param_name)
    if not param_values:
        return None
    if _DIGITS_RE.fullmatch(param_values[0]):
        return param_values[0]
    return None


JOB_ID_READERS: dict[str, Callable[[str], str | None]] = {
    "jobstreet": read_jobstreet_job_id,
    "glints": read_glints_job_id,
    "linkedin": read_linkedin_job_id,
    "indeed": read_indeed_job_id,
}
