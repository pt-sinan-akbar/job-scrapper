from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

MAX_JOB_URL_CHARS = 2048
LOOK_UP_JOB_EXAMPLE = {"url": "https://id.jobstreet.com/id/job/12345678"}


class LookUpJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [LOOK_UP_JOB_EXAMPLE]})

    url: str = Field(
        max_length=MAX_JOB_URL_CHARS,
        description="Public http or https link to one job post",
    )
