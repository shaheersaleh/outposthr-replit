from __future__ import annotations

import asyncio
from hashlib import sha256
import logging
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from psycopg import AsyncConnection

from ..auth.context import require_current_user_id
from ..database import get_connection
from ..errors import AppError, not_found
from ..models import ApiModel
from ..onboarding.schemas import ProfileDraft
from ..resume_categories import (
    CATEGORY_LABELS,
    classify_category,
    classify_resume_profile,
    normalize_category_key,
    resume_draft_text,
    score_resume_for_job,
)
from ..resume_pdf import render_resume_latex
from ..resume_documents import (
    RESUME_DOCUMENT_PROJECTION,
    ResumeDocumentUpdate,
    ResumeSelectionRequest,
    TailoringSessionComplete,
    TailoringSessionCreate,
    TailoringSessionUpdate,
    begin_tailoring_session,
    complete_tailoring_session,
    deactivate_resume_document,
    discard_tailoring_session,
    list_resume_documents,
    owned_resume_document,
    profile_draft_to_resume_draft,
    save_job_matches,
    update_resume_document,
    update_tailoring_session,
    upsert_resume_document,
)
from ..resume_schemas import ResumeDraft
from .resume_tailoring import (
    ResumeJobContext,
    ResumeTailoringResponse,
    ResumeTailoringRequest,
    build_resume_tailoring_response,
    generate_resume_tailoring,
)


router = APIRouter(prefix="/users/{user_id}", tags=["resumes"])
Connection = Annotated[AsyncConnection, Depends(get_connection)]
logger = logging.getLogger("outpost.resumes")
AUTO_TAILOR_TIMEOUT_SECONDS = 8


class ResumeJobScoreRequest(ApiModel):
    job_id: UUID
    draft: ResumeDraft
    resume_category_key: str | None = None
    job_category_key: str | None = None


def _log_late_auto_tailoring_result(task: asyncio.Task, request_id: str) -> None:
    try:
        task.result()
    except asyncio.CancelledError:
        logger.info(
            "resume_auto_tailor request_id=%s status=late_cancelled",
            request_id,
        )
    except Exception as error:
        logger.warning(
            "resume_auto_tailor request_id=%s status=late_failed error_type=%s error=%s",
            request_id,
            error.__class__.__name__,
            str(error)[:500],
            exc_info=logger.isEnabledFor(logging.DEBUG),
        )
    else:
        logger.info(
            "resume_auto_tailor request_id=%s status=late_completed_ignored",
            request_id,
        )


async def generate_auto_tailoring(
    body: ResumeTailoringRequest, request_id: str
):
    task = asyncio.create_task(asyncio.to_thread(generate_resume_tailoring, body, request_id))
    try:
        return await asyncio.wait_for(
            asyncio.shield(task),
            timeout=AUTO_TAILOR_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError as error:
        task.add_done_callback(
            lambda completed: _log_late_auto_tailoring_result(completed, request_id)
        )
        logger.warning(
            "resume_auto_tailor request_id=%s status=timeout timeout_seconds=%s",
            request_id,
            AUTO_TAILOR_TIMEOUT_SECONDS,
        )
        raise AppError(
            504,
            "resume_auto_tailor_timeout",
            "Automatic tailoring is taking too long. The resume workspace is ready, so you can continue editing manually and retry the first pass later.",
        ) from error


def build_local_auto_tailoring(
    *,
    full_name: str,
    draft: ResumeDraft,
    job: dict[str, Any],
) -> ResumeTailoringResponse:
    """Create a useful deterministic first pass when AI providers are slow."""

    job_title = str(job["title"]).strip()
    company = str(job["company_name"]).strip()
    job_text = f"{job_title} {job['description']}".casefold()
    skills = list(draft.skills)
    matched_skills = [
        skill for skill in skills if skill.strip() and skill.casefold() in job_text
    ]
    remaining_skills = [skill for skill in skills if skill not in matched_skills]
    next_draft = draft.model_copy(
        deep=True,
        update={
            "skills": [*matched_skills, *remaining_skills],
        },
    )
    changed: list[str] = []
    if matched_skills:
        changed.append("Skills")
        skill_copy = ", ".join(matched_skills[:5])
        summary = next_draft.summary.strip()
        focus_sentence = (
            f"Targeting {job_title} roles with resume-backed experience in "
            f"{skill_copy}."
        )
        if summary:
            if focus_sentence.casefold() not in summary.casefold():
                next_draft = next_draft.model_copy(
                    update={"summary": f"{focus_sentence} {summary}"[:5000]}
                )
                changed.append("Summary")
        else:
            next_draft = next_draft.model_copy(update={"summary": focus_sentence})
            changed.append("Summary")
    unique_changed = list(dict.fromkeys(changed))
    reply_parts = []
    if matched_skills:
        reply_parts.append(
            f"- Moved matched skills to the front: {', '.join(matched_skills[:5])}."
        )
    if "Summary" in unique_changed:
        reply_parts.append(
            f"- Updated the summary to target {job_title} at {company} using existing resume evidence."
        )
    reply = "\n".join(reply_parts) or (
        "- No automatic resume wording changes were applied because the existing "
        "resume already matched the available job evidence."
    )
    return ResumeTailoringResponse(
        draft=next_draft,
        reply=reply,
        changed=unique_changed,
        scope="resume",
        action="edited" if unique_changed else "answered",
        latex_source=render_resume_latex(full_name, next_draft),
    )


async def _upgrade_legacy_category(
    connection: AsyncConnection,
    *,
    user_id: UUID,
    request_id: str,
) -> None:
    cursor = await connection.execute(
        """
        SELECT id, draft
        FROM resume_documents
        WHERE user_id = %s AND category_key = 'general' AND classified_by = 'migration'
        ORDER BY updated_at DESC
        LIMIT 1
        """,
        (user_id,),
    )
    legacy = await cursor.fetchone()
    if not legacy:
        return
    if not isinstance(legacy["draft"], dict):  # pragma: no cover - DB constraint
        return
    category = await asyncio.to_thread(
        classify_category,
        resume_draft_text_from_json(legacy["draft"]),
        request_id,
    )
    conflict = await connection.execute(
        """
        SELECT id FROM resume_documents
        WHERE user_id = %s AND category_key = %s AND id <> %s
        """,
        (user_id, category.category_key, legacy["id"]),
    )
    if await conflict.fetchone():
        category_key = "general"
        category_label = CATEGORY_LABELS["general"]
        confidence = 0
    else:
        category_key = category.category_key
        category_label = category.category_label
        confidence = category.confidence
    await connection.execute(
        """
        UPDATE resume_documents
        SET category_key = %s, category_label = %s, title = %s,
            category_confidence = %s, classified_by = %s
        WHERE id = %s
        """,
        (
            category_key,
            category_label,
            f"{category_label} Resume",
            confidence,
            category.source,
            legacy["id"],
        ),
    )


def resume_draft_text_from_json(value: dict[str, Any]) -> str:
    return resume_draft_text(ResumeDraft.model_validate(value))


async def _ensure_resume_library(
    connection: AsyncConnection,
    *,
    user_id: UUID,
    email: str,
    full_name: str,
    request_id: str,
) -> list[dict[str, Any]]:
    await _upgrade_legacy_category(
        connection, user_id=user_id, request_id=request_id
    )
    documents = await list_resume_documents(connection, user_id)
    if documents:
        return documents

    # An inactive row means the user deliberately removed their last category
    # resume. Do not let the legacy onboarding backfill recreate it on refresh.
    existing = await connection.execute(
        "SELECT id FROM resume_documents WHERE user_id = %s LIMIT 1",
        (user_id,),
    )
    if await existing.fetchone():
        return []

    # Backfill users whose onboarding was finalized before resume_documents existed.
    cursor = await connection.execute(
        """
        SELECT id, original_filename, parsed_draft
        FROM resume_uploads
        WHERE user_id = %s AND finalized_at IS NOT NULL AND parsed_draft IS NOT NULL
        ORDER BY finalized_at DESC
        LIMIT 1
        """,
        (user_id,),
    )
    upload = await cursor.fetchone()
    if not upload:
        return []
    profile = ProfileDraft.model_validate(upload["parsed_draft"])
    classification = await asyncio.to_thread(
        classify_resume_profile, profile, request_id
    )
    draft = profile_draft_to_resume_draft(
        profile,
        account_email=email,
        source_reference=f"resume-upload:{upload['id']}",
    )
    candidate_name = profile.contact_info.full_name or full_name
    await upsert_resume_document(
        connection,
        user_id=user_id,
        draft=draft,
        source_upload_id=upload["id"],
        source_filename=upload["original_filename"],
        full_name=candidate_name,
        classification=classification,
    )
    return await list_resume_documents(connection, user_id)


@router.get("/resumes")
async def list_resumes(user_id: UUID, connection: Connection, request: Request):
    user = require_current_user_id(request, user_id)
    documents = await _ensure_resume_library(
        connection,
        user_id=user_id,
        email=user.email,
        full_name=user.full_name,
        request_id=getattr(request.state, "request_id", "-"),
    )
    return {"data": documents}


@router.get("/resume-uploads")
async def list_resume_uploads(
    user_id: UUID, connection: Connection, request: Request
):
    require_current_user_id(request, user_id)
    cursor = await connection.execute(
        """
        SELECT upload.id, upload.original_filename AS filename,
          upload.size_bytes AS "sizeBytes", upload.status, upload.progress,
          upload.error_message AS "errorMessage",
          upload.finalized_at AS "finalizedAt", upload.created_at AS "createdAt",
          upload.updated_at AS "updatedAt", document.id AS "resumeId",
          document.title AS "resumeTitle",
          document.category_label AS "categoryLabel",
          coalesce(document.is_active, false) AS "resumeActive"
        FROM resume_uploads upload
        LEFT JOIN LATERAL (
          SELECT id, title, category_label, is_active
          FROM resume_documents
          WHERE user_id = upload.user_id AND source_upload_id = upload.id
          ORDER BY updated_at DESC
          LIMIT 1
        ) document ON true
        WHERE upload.user_id = %s
        ORDER BY upload.created_at DESC
        """,
        (user_id,),
    )
    return {"data": await cursor.fetchall()}


@router.delete(
    "/resume-uploads/{upload_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_resume_upload(
    user_id: UUID,
    upload_id: UUID,
    connection: Connection,
    request: Request,
) -> Response:
    require_current_user_id(request, user_id)
    cursor = await connection.execute(
        """
        SELECT upload.id, document.id AS resume_id, document.is_active
        FROM resume_uploads upload
        LEFT JOIN resume_documents document
          ON document.user_id = upload.user_id
         AND document.source_upload_id = upload.id
        WHERE upload.id = %s AND upload.user_id = %s
        FOR UPDATE OF upload
        """,
        (upload_id, user_id),
    )
    upload = await cursor.fetchone()
    if not upload:
        raise not_found("Resume upload")
    if upload["resume_id"] and upload["is_active"]:
        await deactivate_resume_document(
            connection,
            user_id=user_id,
            resume_id=upload["resume_id"],
        )
    await connection.execute(
        "DELETE FROM resume_uploads WHERE id = %s AND user_id = %s",
        (upload_id, user_id),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/resume-uploads/{upload_id}/file")
async def get_resume_upload_file(
    user_id: UUID,
    upload_id: UUID,
    connection: Connection,
    request: Request,
) -> Response:
    require_current_user_id(request, user_id)
    cursor = await connection.execute(
        """
        SELECT original_filename, content_type, file_content
        FROM resume_uploads
        WHERE id = %s AND user_id = %s
        """,
        (upload_id, user_id),
    )
    upload = await cursor.fetchone()
    if not upload:
        raise not_found("Resume upload")
    if upload["file_content"] is None:
        raise AppError(
            404,
            "original_resume_unavailable",
            "The original uploaded PDF is not available for this resume. Re-upload it to preserve the original format.",
        )
    filename = str(upload["original_filename"]).replace('"', "")
    return Response(
        content=bytes(upload["file_content"]),
        media_type=upload["content_type"] or "application/pdf",
        headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": f'inline; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/resumes/{resume_id}")
async def get_resume(
    user_id: UUID, resume_id: UUID, connection: Connection, request: Request
):
    require_current_user_id(request, user_id)
    return {
        "data": await owned_resume_document(
            connection, user_id=user_id, resume_id=resume_id
        )
    }


@router.put("/resumes/{resume_id}")
async def replace_resume(
    user_id: UUID,
    resume_id: UUID,
    body: ResumeDocumentUpdate,
    connection: Connection,
    request: Request,
):
    require_current_user_id(request, user_id)
    document = await update_resume_document(
        connection,
        user_id=user_id,
        resume_id=resume_id,
        draft=body.draft,
        expected_revision=body.revision,
    )
    if document is None:
        raise AppError(
            409,
            "resume_revision_conflict",
            "This category resume changed in another session. Reload before replacing it.",
        )
    return {"data": document}


@router.delete(
    "/resumes/{resume_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_resume(
    user_id: UUID,
    resume_id: UUID,
    connection: Connection,
    request: Request,
) -> Response:
    require_current_user_id(request, user_id)
    await deactivate_resume_document(
        connection,
        user_id=user_id,
        resume_id=resume_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _selection_content_hash(job: dict[str, Any]) -> str:
    content = f"{job['title']}\n{job['description']}".encode("utf-8")
    return sha256(content).hexdigest()


def _category_response(
    category_key: str,
    *,
    confidence: float | None = None,
    source: str | None = None,
) -> dict[str, Any]:
    normalized = normalize_category_key(category_key)
    payload: dict[str, Any] = {
        "categoryKey": normalized,
        "categoryLabel": CATEGORY_LABELS.get(normalized, CATEGORY_LABELS["general"]),
    }
    if confidence is not None:
        payload["confidence"] = confidence
    if source:
        payload["source"] = source
    return payload


async def _category_for_scoring(
    text: str,
    provided_key: str | None,
    request_id: str,
) -> dict[str, Any]:
    if provided_key:
        return _category_response(provided_key, source="provided")
    classification = await asyncio.to_thread(classify_category, text, request_id)
    return _category_response(
        classification.category_key,
        confidence=classification.confidence,
        source=classification.source,
    )


async def select_resume_for_job_match(
    connection: AsyncConnection,
    *,
    user_id: UUID,
    email: str,
    full_name: str,
    job_id: UUID,
    request_id: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    cursor = await connection.execute(
        """
        SELECT id, title, company_name, description
        FROM jobs
        WHERE id = %s AND status = 'active'
        """,
        (job_id,),
    )
    job = await cursor.fetchone()
    if not job:
        raise not_found("Active job")
    documents = await _ensure_resume_library(
        connection,
        user_id=user_id,
        email=email,
        full_name=full_name,
        request_id=request_id,
    )
    if not documents:
        raise AppError(
            409,
            "resume_library_empty",
            "Upload at least one resume before tailoring it for a job.",
        )

    # Category classification is an external call. Commit read/backfill work first
    # so the database transaction is not kept open while a provider responds.
    await connection.commit()
    job_category = await asyncio.to_thread(
        classify_category,
        f"{job['title']}\n{job['description']}",
        request_id,
    )
    scored = [
        (
            document,
            score_resume_for_job(
                resume_draft_from_json(document["draft"]),
                document["categoryKey"],
                job_title=job["title"],
                job_description=job["description"],
                job_category=job_category.category_key,
            ),
        )
        for document in documents
    ]
    scored.sort(
        key=lambda item: (item[1].similarity_score, item[0]["updatedAt"]),
        reverse=True,
    )
    selected_resume = scored[0][0]
    matches = await save_job_matches(
        connection,
        user_id=user_id,
        job_id=job_id,
        scored=scored,
        selected_resume_id=selected_resume["id"],
        job_category=job_category,
        job_content_hash=_selection_content_hash(job),
    )
    return job, {
        "selectedResume": selected_resume,
        "jobCategory": {
            "categoryKey": job_category.category_key,
            "categoryLabel": job_category.category_label,
            "confidence": job_category.confidence,
        },
        "matches": matches,
    }


@router.post("/resumes/select-for-job")
async def select_resume_for_job(
    user_id: UUID,
    body: ResumeSelectionRequest,
    connection: Connection,
    request: Request,
):
    user = require_current_user_id(request, user_id)
    _, selection = await select_resume_for_job_match(
        connection,
        user_id=user_id,
        email=user.email,
        full_name=user.full_name,
        job_id=body.job_id,
        request_id=getattr(request.state, "request_id", "-"),
    )
    return {"data": selection}


@router.post("/resumes/score-for-job")
async def score_resume_draft_for_job(
    user_id: UUID,
    body: ResumeJobScoreRequest,
    connection: Connection,
    request: Request,
):
    require_current_user_id(request, user_id)
    request_id = getattr(request.state, "request_id", "-")
    cursor = await connection.execute(
        """
        SELECT id, title, company_name, description
        FROM jobs
        WHERE id = %s AND status = 'active'
        """,
        (body.job_id,),
    )
    job = await cursor.fetchone()
    if not job:
        raise not_found("Active job")

    # Category classification can call an external provider. Release any read
    # transaction before doing that work.
    await connection.commit()
    resume_category, job_category = await asyncio.gather(
        _category_for_scoring(
            resume_draft_text(body.draft),
            body.resume_category_key,
            request_id,
        ),
        _category_for_scoring(
            f"{job['title']}\n{job['description']}",
            body.job_category_key,
            request_id,
        ),
    )
    score = score_resume_for_job(
        body.draft,
        resume_category["categoryKey"],
        job_title=job["title"],
        job_description=job["description"],
        job_category=job_category["categoryKey"],
    )
    return {
        "data": {
            "method": "resume_similarity_v1",
            "similarityScore": score.similarity_score,
            "contentScore": score.content_score,
            "categoryScore": score.category_score,
            "resumeCategory": resume_category,
            "jobCategory": job_category,
        }
    }


@router.post("/resumes/prepare-for-job")
async def prepare_resume_for_job(
    user_id: UUID,
    body: ResumeSelectionRequest,
    connection: Connection,
    request: Request,
):
    """Select, automatically tailor, and persist the first job-specific draft."""

    user = require_current_user_id(request, user_id)
    request_id = getattr(request.state, "request_id", "-")
    job, selection = await select_resume_for_job_match(
        connection,
        user_id=user_id,
        email=user.email,
        full_name=user.full_name,
        job_id=body.job_id,
        request_id=request_id,
    )
    selected_resume = selection["selectedResume"]
    resume_full_name = selected_resume.get("fullName") or user.full_name
    session = await begin_tailoring_session(
        connection,
        user_id=user_id,
        resume_id=selected_resume["id"],
        job_id=body.job_id,
        reuse_active=False,
    )
    # Persist the selection and working session before waiting on an AI provider.
    # If every provider fails, the user can safely retry the same active session.
    await connection.commit()
    tailoring_request = ResumeTailoringRequest(
        instruction=(
            "Automatically tailor this resume to the target job. First extract "
            "the target job's required and preferred skills, tools, responsibilities, "
            "seniority signals, domain requirements, and qualifications from the "
            "job description. Then improve the headline, summary, wording, bullet "
            "ordering, project ordering, and skills ordering so existing resume "
            "evidence maps clearly to those requirements and ATS keywords. Use "
            "only facts already present in the resume, do not invent missing "
            "skills or achievements, preserve unrelated factual content, and do "
            "not change the header section, candidate name, contact details, "
            "headline, company names, job titles, project names, dates, or "
            "education titles."
        ),
        full_name=resume_full_name,
        draft=ResumeDraft.model_validate(session["draft"]),
        document_source=session["latexSource"],
        job=ResumeJobContext(
            title=job["title"],
            company=job["company_name"],
            description=job["description"],
            matches=[],
            missing="",
        ),
        messages=[],
    )
    logger.info(
        "resume_auto_tailor request_id=%s user_id=%s job_id=%s resume_id=%s "
        "category=%s status=started",
        request_id,
        user_id,
        body.job_id,
        selected_resume["id"],
        selected_resume["categoryKey"],
    )
    try:
        result = await generate_auto_tailoring(tailoring_request, request_id)
        tailored_response = build_resume_tailoring_response(tailoring_request, result)
    except Exception as error:
        logger.warning(
            "resume_auto_tailor request_id=%s user_id=%s job_id=%s resume_id=%s "
            "status=fallback error_type=%s error=%s",
            request_id,
            user_id,
            body.job_id,
            selected_resume["id"],
            error.__class__.__name__,
            str(error)[:500],
            exc_info=logger.isEnabledFor(logging.DEBUG),
        )
        tailored_response = build_local_auto_tailoring(
            full_name=resume_full_name,
            draft=ResumeDraft.model_validate(session["draft"]),
            job=job,
        )
    session = await update_tailoring_session(
        connection,
        user_id=user_id,
        session_id=session["id"],
        draft=tailored_response.draft,
        latex_source=tailored_response.latex_source,
    )
    logger.info(
        "resume_auto_tailor request_id=%s user_id=%s job_id=%s resume_id=%s "
        "status=succeeded changed_sections=%s",
        request_id,
        user_id,
        body.job_id,
        selected_resume["id"],
        len(tailored_response.changed),
    )
    return {
        "data": {
            **selection,
            "session": session,
            "automaticTailoring": tailored_response.model_dump(by_alias=True),
        }
    }


def resume_draft_from_json(value: dict[str, Any]):
    return ResumeDraft.model_validate(value)


@router.post("/resume-tailoring-sessions", status_code=status.HTTP_201_CREATED)
async def create_tailoring_session(
    user_id: UUID,
    body: TailoringSessionCreate,
    connection: Connection,
    request: Request,
):
    require_current_user_id(request, user_id)
    session = await begin_tailoring_session(
        connection,
        user_id=user_id,
        resume_id=body.resume_id,
        job_id=body.job_id,
    )
    return {"data": session}


@router.put("/resume-tailoring-sessions/{session_id}")
async def save_tailoring_session(
    user_id: UUID,
    session_id: UUID,
    body: TailoringSessionUpdate,
    connection: Connection,
    request: Request,
):
    require_current_user_id(request, user_id)
    return {
        "data": await update_tailoring_session(
            connection,
            user_id=user_id,
            session_id=session_id,
            draft=body.draft,
            latex_source=body.latex_source,
            chat_messages=body.chat_messages,
            chat_summary=body.chat_summary,
        )
    }


@router.post("/resume-tailoring-sessions/{session_id}/complete")
async def complete_session(
    user_id: UUID,
    session_id: UUID,
    body: TailoringSessionComplete,
    connection: Connection,
    request: Request,
):
    require_current_user_id(request, user_id)
    session, resume = await complete_tailoring_session(
        connection,
        user_id=user_id,
        session_id=session_id,
        update_category_resume=body.update_category_resume,
    )
    return {"data": {"session": session, "resume": resume}}


@router.delete(
    "/resume-tailoring-sessions/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def discard_session(
    user_id: UUID,
    session_id: UUID,
    connection: Connection,
    request: Request,
) -> Response:
    require_current_user_id(request, user_id)
    await discard_tailoring_session(
        connection, user_id=user_id, session_id=session_id
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# Compatibility for the earlier single-resume frontend during rolling deployment.
@router.get("/resume-document")
async def get_legacy_resume_document(
    user_id: UUID, connection: Connection, request: Request
):
    response = await list_resumes(user_id, connection, request)
    if not response["data"]:
        raise not_found("Resume document")
    return {"data": response["data"][0]}
