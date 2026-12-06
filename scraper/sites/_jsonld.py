from __future__ import annotations

import json
from typing import Any

from bs4 import BeautifulSoup

JOB_POSTING_TYPE = "JobPosting"


def find_job_posting_jsonld(html: str) -> dict[str, Any] | None:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all("script", attrs={"type": "application/ld+json"}):
        if not tag.string:
            continue
        job_posting = _find_job_posting_in_script(tag.string)
        if job_posting is not None:
            return job_posting
    return None


def _find_job_posting_in_script(script_text: str) -> dict[str, Any] | None:
    try:
        payload = json.loads(script_text)
    except json.JSONDecodeError:
        return None
    entries = payload if isinstance(payload, list) else [payload]
    for entry in entries:
        if isinstance(entry, dict) and entry.get("@type") == JOB_POSTING_TYPE:
            return entry
    return None
