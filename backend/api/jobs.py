from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from backend.api.openapi_docs import (
    JOBS_TAG,
    LOOK_UP_JOB_DOCS,
    PROTECTED_ROUTER_RESPONSES,
)
from backend.dependencies import ServicesDep, require_session
from backend.errors import JobPostUnreadableError, JobUrlRejectedError
from backend.schemas.jobs import LookUpJobRequest
from backend.schemas.response import build_ok_response

STATUS_FOUND = "found"
STATUS_REJECTED = "rejected"

router = APIRouter(
    prefix="/api/jobs",
    tags=[JOBS_TAG],
    dependencies=[Depends(require_session)],
    responses=PROTECTED_ROUTER_RESPONSES,
)


@router.post("/lookup", **LOOK_UP_JOB_DOCS)
async def look_up_job(body: LookUpJobRequest, services: ServicesDep) -> dict[str, Any]:
    lookup_response = await services.scraper.look_up_job(body.url)
    status = lookup_response.get("status")
    message = lookup_response.get("message")
    if status == STATUS_FOUND:
        return build_ok_response(lookup_response["job"])
    if status == STATUS_REJECTED:
        raise JobUrlRejectedError(message)
    raise JobPostUnreadableError(message)
