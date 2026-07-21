import json
import logging
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from ..database import get_connection
from ..auth.context import current_user, require_current_user_id
from ..errors import AppError, not_found
from ..models import ApiModel, ApplicationCreate, ApplicationStatus, ApplicationTransition
from ..resume_schemas import ResumeDraft
from pydantic import Field


logger = logging.getLogger("outpost.pipeline")
router = APIRouter(prefix="/applications", tags=["applications"])
Connection = Annotated[AsyncConnection, Depends(get_connection)]

APPLICATION_PROJECTION = """
  a.id, a.user_id AS "userId", a.job_id AS "jobId", a.status,
  a.submission_method AS "submissionMethod", a.raw_match_score AS "rawMatchScore",
  a.tailored_match_score AS "tailoredMatchScore", a.score_improvement AS "scoreImprovement",
  a.match_analysis AS "matchAnalysis", a.tailored_resume_url AS "tailoredResumeUrl",
  a.cover_letter_url AS "coverLetterUrl", a.requires_user_action AS "requiresUserAction",
  a.failure_code AS "failureCode", a.failure_message AS "failureMessage",
  a.applied_at AS "appliedAt", a.version, a.created_at AS "createdAt",
  a.updated_at AS "updatedAt"
"""


class ApplicationEmailDraftUpdate(ApiModel):
    subject: str = Field(min_length=1, max_length=300)
    body: str = Field(min_length=1, max_length=5_000)


class ApplicationTailoredResumeUpdate(ApiModel):
    draft: ResumeDraft
    full_name: str = Field(min_length=1, max_length=120)
    raw_match_score: float | None = Field(default=None, ge=0, le=100)
    tailored_match_score: float | None = Field(default=None, ge=0, le=100)
    raw_score: dict[str, Any] = Field(default_factory=dict)
    tailored_score: dict[str, Any] = Field(default_factory=dict)
    resume_category_key: str | None = Field(default=None, min_length=1, max_length=80)
    job_category_key: str | None = Field(default=None, min_length=1, max_length=80)
    latex_source: str | None = Field(default=None, min_length=1, max_length=200_000)


PENDING_APPROVAL_ROUTE_STEPS = {
    ApplicationStatus.discovered.value: [ApplicationStatus.scored.value],
    ApplicationStatus.scored.value: [],
    ApplicationStatus.tailoring.value: [],
    ApplicationStatus.pending_approval.value: [],
    ApplicationStatus.failed.value: [ApplicationStatus.tailoring.value],
    ApplicationStatus.email_drafted.value: [ApplicationStatus.tailoring.value],
}


@router.get("/")
async def list_applications(
    connection: Connection,
    request: Request,
    user_id: UUID = Query(alias="userId"),
    application_status: ApplicationStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    require_current_user_id(request, user_id)
    parameters = [user_id]
    status_filter = ""
    if application_status:
        parameters.append(application_status.value)
        status_filter = "AND a.status = %s"
    parameters.extend((limit, offset))
    cursor = await connection.execute(
        f"""
        SELECT {APPLICATION_PROJECTION}, j.title AS "jobTitle",
          j.company_name AS "companyName", j.location_text AS "jobLocation"
        FROM applications a JOIN jobs j ON j.id = a.job_id
        WHERE a.user_id = %s {status_filter}
        ORDER BY a.updated_at DESC LIMIT %s OFFSET %s
        """,
        parameters,
    )
    return {"data": await cursor.fetchall(), "pagination": {"limit": limit, "offset": offset}}


@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_application(body: ApplicationCreate, connection: Connection, request: Request):
    require_current_user_id(request, body.user_id)
    cursor = await connection.execute(
        """
        INSERT INTO applications (
          user_id, job_id, status, submission_method, raw_match_score,
          tailored_match_score, match_analysis
        ) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id
        """,
        (
            body.user_id, body.job_id, body.status.value,
            body.submission_method.value if body.submission_method else None,
            body.raw_match_score, body.tailored_match_score, Jsonb(body.match_analysis),
        ),
    )
    created = await cursor.fetchone()
    result = await connection.execute(
        f"SELECT {APPLICATION_PROJECTION} FROM applications a WHERE a.id = %s",
        (created["id"],),
    )
    return {"data": await result.fetchone()}


@router.get("/{application_id}/transitions")
async def list_transitions(application_id: UUID, connection: Connection, request: Request):
    user = current_user(request)
    cursor = await connection.execute(
        "SELECT id FROM applications WHERE id = %s AND user_id = %s",
        (application_id, user.id),
    )
    if not await cursor.fetchone():
        raise not_found("Application")
    transitions = await connection.execute(
        """
        SELECT id, application_id AS "applicationId", from_status AS "fromStatus",
          to_status AS "toStatus", event_type AS "eventType", note,
          actor_type AS "actorType", actor_id AS "actorId", metadata,
          occurred_at AS "occurredAt"
        FROM application_state_transitions
        WHERE application_id = %s ORDER BY occurred_at, id
        """,
        (application_id,),
    )
    return {"data": await transitions.fetchall()}


@router.put("/{application_id}/email-draft")
async def save_application_email_draft(
    application_id: UUID,
    body: ApplicationEmailDraftUpdate,
    connection: Connection,
    request: Request,
):
    user = current_user(request)
    current_cursor = await connection.execute(
        "SELECT status FROM applications WHERE id = %s AND user_id = %s FOR UPDATE",
        (application_id, user.id),
    )
    current = await current_cursor.fetchone()
    if not current:
        raise not_found("Application")
    if current["status"] != ApplicationStatus.pending_approval.value:
        raise AppError(
            409,
            "application_not_pending_approval",
            "An email draft can only be saved while the application is pending approval.",
        )
    cursor = await connection.execute(
        f"""
        UPDATE applications AS a
        SET match_analysis = coalesce(match_analysis, '{{}}'::jsonb)
              || jsonb_build_object('applicationEmail', %s::jsonb),
            submission_method = 'email_draft'
        WHERE id = %s AND user_id = %s
        RETURNING {APPLICATION_PROJECTION}
        """,
        (Jsonb(body.model_dump(mode="json", by_alias=True)), application_id, user.id),
    )
    return {"data": await cursor.fetchone()}


@router.put("/{application_id}/tailored-resume")
async def save_application_tailored_resume(
    application_id: UUID,
    body: ApplicationTailoredResumeUpdate,
    connection: Connection,
    request: Request,
):
    user = current_user(request)
    current_cursor = await connection.execute(
        """
        SELECT status, match_analysis
        FROM applications
        WHERE id = %s AND user_id = %s
        FOR UPDATE
        """,
        (application_id, user.id),
    )
    current = await current_cursor.fetchone()
    if not current:
        raise not_found("Application")
    current_status = current["status"]
    route_steps = PENDING_APPROVAL_ROUTE_STEPS.get(current_status)
    if route_steps is None:
        raise AppError(
            409,
            "application_not_pending_approval",
            "A tailored resume can only be sent to approval from a pre-submission application state.",
        )
    match_analysis = dict(current["match_analysis"] or {})
    match_analysis.update(
        {
            "tailored": True,
            "tailoringSummary": "Resume revised in Outpost before approval.",
            "tailoredResumeDraft": body.draft.model_dump(mode="json", by_alias=True),
            "resumeFullName": body.full_name,
            **({"tailoredLatexSource": body.latex_source} if body.latex_source else {}),
        }
    )
    if body.raw_score:
        match_analysis["rawScore"] = body.raw_score
    if body.tailored_score:
        match_analysis["tailoredScore"] = body.tailored_score
    if body.resume_category_key:
        match_analysis["resumeCategoryKey"] = body.resume_category_key
    if body.job_category_key:
        match_analysis["jobCategoryKey"] = body.job_category_key
    if current_status != ApplicationStatus.pending_approval.value:
        await connection.execute(
            """
            SELECT set_config('outpost.transition_note', %s, true),
              set_config('outpost.transition_event_type', %s, true),
              set_config('outpost.transition_actor_type', %s, true),
              set_config('outpost.transition_actor_id', %s, true),
              set_config('outpost.transition_metadata', %s, true)
            """,
            (
                "Tailored resume sent to approval queue",
                "application.tailored_resume_ready",
                "user",
                str(user.id),
                json.dumps({"source": "resume_tailoring_workspace"}),
            ),
        )
        for status_step in route_steps:
            await connection.execute(
                """
                UPDATE applications
                SET status = %s::application_status
                WHERE id = %s AND user_id = %s
                """,
                (status_step, application_id, user.id),
            )
    cursor = await connection.execute(
        f"""
        UPDATE applications AS a
        SET status = 'pending_approval'::application_status,
            match_analysis = %s,
            raw_match_score = coalesce(%s, raw_match_score),
            tailored_match_score = coalesce(%s, tailored_match_score),
            submission_method = coalesce(submission_method, 'automated_form'::submission_method),
            requires_user_action = false,
            failure_code = NULL,
            failure_message = NULL
        WHERE id = %s AND user_id = %s
        RETURNING {APPLICATION_PROJECTION}
        """,
        (
            Jsonb(match_analysis),
            body.raw_match_score,
            body.tailored_match_score,
            application_id,
            user.id,
        ),
    )
    return {"data": await cursor.fetchone()}


@router.patch("/{application_id}/status")
async def transition_application(
    application_id: UUID,
    body: ApplicationTransition,
    connection: Connection,
    request: Request,
):
    user = current_user(request)
    current_cursor = await connection.execute(
        "SELECT status FROM applications WHERE id = %s AND user_id = %s FOR UPDATE",
        (application_id, user.id),
    )
    current = await current_cursor.fetchone()
    if not current:
        raise not_found("Application")
    if current["status"] == body.status.value:
        raise AppError(409, "application_status_unchanged", f"Application is already in {body.status.value}.")

    await connection.execute(
        """
        SELECT set_config('outpost.transition_note', %s, true),
          set_config('outpost.transition_event_type', %s, true),
          set_config('outpost.transition_actor_type', %s, true),
          set_config('outpost.transition_actor_id', %s, true),
          set_config('outpost.transition_metadata', %s, true)
        """,
        (
            body.note or "", body.event_type, body.actor_type.value,
            str(body.actor_id) if body.actor_id else "", json.dumps(body.metadata),
        ),
    )
    cursor = await connection.execute(
        f"""
        UPDATE applications AS a SET
          status = %s::application_status,
          applied_at = CASE WHEN %s::application_status = 'applied'
            THEN coalesce(applied_at, now()) ELSE applied_at END,
          requires_user_action = CASE
            WHEN %s::application_status = 'needs_action' THEN true
            WHEN %s::application_status IN ('applied', 'rejected', 'withdrawn') THEN false
            ELSE requires_user_action END,
          failure_code = CASE WHEN %s::application_status = 'failed' THEN %s ELSE failure_code END,
          failure_message = CASE WHEN %s::application_status = 'failed' THEN %s ELSE failure_message END
        WHERE id = %s RETURNING {APPLICATION_PROJECTION}
        """,
        (
            body.status.value, body.status.value, body.status.value, body.status.value,
            body.status.value, body.failure_code, body.status.value, body.note, application_id,
        ),
    )
    application = await cursor.fetchone()
    logger.info(
        "Application state changed",
        extra={
            "application_id": str(application_id),
            "from_status": current["status"],
            "to_status": body.status.value,
            "event_type": body.event_type,
            "actor_type": body.actor_type.value,
        },
    )
    return {"data": application}
