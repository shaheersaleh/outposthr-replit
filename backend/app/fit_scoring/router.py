from __future__ import annotations

import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from psycopg import AsyncConnection

from ..auth.context import require_current_user_id
from ..config import get_settings
from ..database import get_connection
from ..errors import AppError, not_found
from ..models import ApiModel
from ..resume_schemas import ResumeDraft
from .agent import assess_fit
from .schemas import final_score, route_for_score
from .service import (
    FitScoringConfigurationError,
    job_snapshot,
    latest_fit_score,
    local_fit_assessment,
    owned_job,
    resume_snapshot,
    score_user_job,
)


router = APIRouter(prefix="/users/{user_id}/jobs", tags=["fit scoring"])
Connection = Annotated[AsyncConnection, Depends(get_connection)]
logger = logging.getLogger("outpost.fit_scoring")


class DraftFitScoreRequest(ApiModel):
    draft: ResumeDraft


@router.get("/{job_id}/fit-score")
async def get_fit_score(
    user_id: UUID, job_id: UUID, connection: Connection, request: Request
):
    require_current_user_id(request, user_id)
    if not await owned_job(connection, user_id=user_id, job_id=job_id):
        raise not_found("Active discovered job")
    score = await latest_fit_score(connection, user_id=user_id, job_id=job_id)
    if not score:
        raise not_found("Fit score")
    return {"data": {**score, "cached": True}}


@router.post("/{job_id}/fit-score")
async def score_job_fit(
    user_id: UUID,
    job_id: UUID,
    connection: Connection,
    request: Request,
    force: bool = Query(default=False),
):
    user = require_current_user_id(request, user_id)
    settings = get_settings()
    try:
        result = await score_user_job(
            connection,
            user_id=user_id,
            job_id=job_id,
            email=user.email,
            full_name=user.full_name,
            settings=settings,
            request_id=getattr(request.state, "request_id", "-"),
            force=force,
        )
    except FitScoringConfigurationError as error:
        raise AppError(503, "fit_scoring_not_configured", str(error)) from error
    except ValueError as error:
        raise not_found("Active discovered job") from error
    except Exception as error:
        logger.warning(
            "fit_scoring_failed request_id=%s user_id=%s job_id=%s error_type=%s",
            getattr(request.state, "request_id", "-"),
            user_id,
            job_id,
            error.__class__.__name__,
            exc_info=logger.isEnabledFor(logging.DEBUG),
        )
        raise AppError(
            502,
            "fit_scoring_failed",
            "The job fit assessment could not be completed. Try again shortly.",
        ) from error
    return {"data": {**result.row, "cached": result.cached}}


@router.post("/{job_id}/fit-score/draft")
async def score_draft_job_fit(
    user_id: UUID,
    job_id: UUID,
    body: DraftFitScoreRequest,
    connection: Connection,
    request: Request,
):
    require_current_user_id(request, user_id)
    settings = get_settings()
    job = await owned_job(connection, user_id=user_id, job_id=job_id)
    if not job:
        raise not_found("Active discovered job")
    safe_job = job_snapshot(job)
    safe_resume = resume_snapshot(body.draft)
    try:
        await connection.commit()
        assessment = await assess_fit(safe_job, safe_resume)
    except FitScoringConfigurationError as error:
        assessment = local_fit_assessment(safe_job, safe_resume, error=error)
    except Exception as error:
        logger.warning(
            "fit_scoring_draft_failed request_id=%s user_id=%s job_id=%s error_type=%s",
            getattr(request.state, "request_id", "-"),
            user_id,
            job_id,
            error.__class__.__name__,
            exc_info=logger.isEnabledFor(logging.DEBUG),
        )
        assessment = local_fit_assessment(safe_job, safe_resume, error=error)
    score = final_score(assessment)
    route = route_for_score(
        score,
        strong_threshold=settings.fit_scoring_strong_threshold,
        tailor_threshold=settings.fit_scoring_tailor_threshold,
    )
    return {
        "data": {
            "method": "job_fit",
            "score": score,
            "route": route,
            "assessment": assessment.model_dump(mode="json", by_alias=True),
            "cached": False,
        }
    }
