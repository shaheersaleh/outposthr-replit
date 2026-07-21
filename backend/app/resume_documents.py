from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb
from pydantic import Field

from .errors import AppError, not_found
from .models import ApiModel
from .onboarding.schemas import ProfileDraft
from .resume_categories import CategoryClassification, ResumeSimilarity
from .resume_pdf import render_resume_latex
from .resume_schemas import ResumeDraft


RESUME_DOCUMENT_PROJECTION = """
  id, user_id AS "userId", source_upload_id AS "sourceUploadId", title,
  full_name AS "fullName", category_key AS "categoryKey",
  category_label AS "categoryLabel", category_confidence AS "categoryConfidence",
  draft, latex_source AS "latexSource", revision, is_active AS "isActive",
  created_at AS "createdAt", updated_at AS "updatedAt"
"""

SESSION_PROJECTION = """
  session.id, session.user_id AS "userId", session.resume_id AS "resumeId",
  session.job_id AS "jobId", session.base_revision AS "baseRevision",
  session.status, session.draft, session.latex_source AS "latexSource",
  session.chat_messages AS "chatMessages", session.chat_summary AS "chatSummary",
  session.update_category_resume AS "updateCategoryResume",
  session.completed_at AS "completedAt", session.created_at AS "createdAt",
  session.updated_at AS "updatedAt", resume.title AS "resumeTitle",
  resume.category_key AS "categoryKey", resume.category_label AS "categoryLabel"
"""

MATCH_PROJECTION = """
  match.id, match.job_id AS "jobId", match.resume_id AS "resumeId",
  match.resume_revision AS "resumeRevision",
  match.similarity_score AS "similarityScore",
  match.content_score AS "contentScore", match.category_score AS "categoryScore",
  match.selected, match.details, match.created_at AS "createdAt",
  match.updated_at AS "updatedAt", resume.title AS "resumeTitle",
  resume.category_key AS "categoryKey", resume.category_label AS "categoryLabel"
"""


class ResumeDocumentUpdate(ApiModel):
    draft: ResumeDraft
    revision: int | None = Field(default=None, ge=1)


class ResumeSelectionRequest(ApiModel):
    job_id: UUID


class TailoringSessionCreate(ApiModel):
    resume_id: UUID
    job_id: UUID | None = None


class TailoringSessionChatMessage(ApiModel):
    role: str = Field(pattern="^(user|assistant)$")
    text: str = Field(min_length=1, max_length=2_000)
    changed: list[str] = Field(default_factory=list, max_length=12)


class TailoringSessionUpdate(ApiModel):
    draft: ResumeDraft
    latex_source: str | None = Field(default=None, min_length=1, max_length=200_000)
    chat_messages: list[TailoringSessionChatMessage] | None = Field(
        default=None, max_length=300
    )
    chat_summary: str | None = Field(default=None, max_length=12_000)


class TailoringSessionComplete(ApiModel):
    update_category_resume: bool = True


def _date_range(start_date: str | None, end_date: str | None) -> str:
    return " - ".join(value for value in (start_date, end_date) if value)


def profile_draft_to_resume_draft(
    profile: ProfileDraft,
    *,
    account_email: str,
    source_reference: str,
) -> ResumeDraft:
    """Normalize reviewed PDF content into the safe editable resume model."""

    headline = (
        next(iter(profile.target_preferences.target_roles), "")
        or next((item.title for item in profile.work_experience if item.title), "")
        or "Professional"
    )
    experiences = [
        {
            "id": f"{source_reference}:experience:{index}",
            "company": item.company,
            "title": item.title or "",
            "dates": _date_range(item.start_date, item.end_date),
            "location": "",
            "description": "",
            "highlights": item.highlights[:20],
        }
        for index, item in enumerate(profile.work_experience[:30])
    ]
    projects: list[dict[str, Any]] = []
    for index, item in enumerate(profile.projects[:30]):
        description = item.description or ""
        if item.technologies:
            technology_line = f"Technologies: {', '.join(item.technologies)}"
            description = f"{description} {technology_line}".strip()
        projects.append(
            {
                "id": f"{source_reference}:project:{index}",
                "name": item.name,
                "role": item.role or "",
                "dates": _date_range(item.start_date, item.end_date),
                "description": description[:5_000],
                "url": item.url or "",
            }
        )
    education = [
        {
            "id": f"{source_reference}:education:{index}",
            "institution": item.institution,
            "degree": " - ".join(
                value for value in (item.degree, item.field_of_study) if value
            )[:300],
            "dates": _date_range(item.start_date, item.end_date),
            "location": "",
            "description": item.description or "",
        }
        for index, item in enumerate(profile.education[:30])
    ]
    return ResumeDraft.model_validate(
        {
            "headline": headline,
            "summary": profile.summary or "",
            "contact": {
                "email": str(profile.contact_info.email or account_email),
                "phone": profile.contact_info.phone or "",
                "linkedin": profile.contact_info.linkedin_url or "",
                "location": "",
                "website": profile.contact_info.website_url or "",
                "showPhone": True,
                "showLinkedin": True,
            },
            "visibility": {
                "summary": bool(profile.summary),
                "experience": True,
                "projects": True,
                "education": True,
                "skills": True,
                "additionalSections": True,
            },
            "skills": profile.skills[:100],
            "experiences": experiences,
            "projects": projects,
            "education": education,
            "additionalSections": [
                {
                    "id": f"{source_reference}:additional:{index}",
                    "title": section.title,
                    "items": section.items[:50],
                }
                for index, section in enumerate(profile.additional_sections[:20])
            ],
        }
    )


async def upsert_resume_document(
    connection: AsyncConnection,
    *,
    user_id: UUID,
    draft: ResumeDraft,
    source_upload_id: UUID,
    source_filename: str,
    full_name: str,
    classification: CategoryClassification,
) -> dict[str, Any]:
    safe_name = full_name.strip()[:200] or "Candidate"
    title = f"{classification.category_label} Resume"
    latex_source = render_resume_latex(safe_name, draft)
    cursor = await connection.execute(
        f"""
        INSERT INTO resume_documents (
          user_id, source_upload_id, title, full_name, category_key,
          category_label, category_confidence, classified_by, draft, latex_source
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (user_id, category_key) DO UPDATE
        SET source_upload_id = EXCLUDED.source_upload_id,
            title = EXCLUDED.title,
            full_name = EXCLUDED.full_name,
            category_label = EXCLUDED.category_label,
            category_confidence = EXCLUDED.category_confidence,
            classified_by = EXCLUDED.classified_by,
            draft = EXCLUDED.draft,
            latex_source = EXCLUDED.latex_source,
            revision = resume_documents.revision + 1,
            is_active = true
        RETURNING {RESUME_DOCUMENT_PROJECTION}
        """,
        (
            user_id,
            source_upload_id,
            title,
            safe_name,
            classification.category_key,
            classification.category_label,
            classification.confidence,
            classification.source,
            Jsonb(draft.model_dump(mode="json", by_alias=True)),
            latex_source,
        ),
    )
    document = await cursor.fetchone()
    document["sourceFilename"] = Path(source_filename).name
    return document


async def list_resume_documents(
    connection: AsyncConnection, user_id: UUID
) -> list[dict[str, Any]]:
    cursor = await connection.execute(
        f"""
        SELECT {RESUME_DOCUMENT_PROJECTION}
        FROM resume_documents
        WHERE user_id = %s AND is_active = true
        ORDER BY updated_at DESC, created_at DESC
        """,
        (user_id,),
    )
    documents = await cursor.fetchall()
    for document in documents:
        if document["latexSource"].strip() == "% OUTPOST_LEGACY_REGENERATE":
            draft = ResumeDraft.model_validate(document["draft"])
            expected_source = render_resume_latex(document["fullName"], draft)
            await connection.execute(
                "UPDATE resume_documents SET latex_source = %s WHERE id = %s",
                (expected_source, document["id"]),
            )
            document["latexSource"] = expected_source
    return documents


async def owned_resume_document(
    connection: AsyncConnection,
    *,
    user_id: UUID,
    resume_id: UUID,
    for_update: bool = False,
) -> dict[str, Any]:
    suffix = " FOR UPDATE" if for_update else ""
    cursor = await connection.execute(
        f"""
        SELECT {RESUME_DOCUMENT_PROJECTION}
        FROM resume_documents
        WHERE id = %s AND user_id = %s AND is_active = true{suffix}
        """,
        (resume_id, user_id),
    )
    document = await cursor.fetchone()
    if not document:
        raise not_found("Resume")
    return document


async def deactivate_resume_document(
    connection: AsyncConnection,
    *,
    user_id: UUID,
    resume_id: UUID,
) -> None:
    """Remove a category resume from the active library without deleting history."""

    cursor = await connection.execute(
        """
        UPDATE resume_documents
        SET is_active = false
        WHERE id = %s AND user_id = %s AND is_active = true
        RETURNING id
        """,
        (resume_id, user_id),
    )
    if not await cursor.fetchone():
        raise not_found("Resume")

    # A removed resume can no longer own a live workspace or remain the selected
    # candidate for a job. Completed sessions and unselected match history stay
    # available for auditability and are re-usable if this category is uploaded
    # again later.
    await connection.execute(
        """
        UPDATE resume_tailoring_sessions
        SET status = 'discarded', completed_at = now()
        WHERE user_id = %s AND resume_id = %s AND status = 'active'
        """,
        (user_id, resume_id),
    )
    await connection.execute(
        """
        UPDATE resume_job_matches
        SET selected = false
        WHERE user_id = %s AND resume_id = %s AND selected = true
        """,
        (user_id, resume_id),
    )


async def update_resume_document(
    connection: AsyncConnection,
    *,
    user_id: UUID,
    resume_id: UUID,
    draft: ResumeDraft,
    expected_revision: int | None,
) -> dict[str, Any] | None:
    document = await owned_resume_document(
        connection, user_id=user_id, resume_id=resume_id
    )
    revision_clause = " AND revision = %s" if expected_revision is not None else ""
    parameters: tuple[Any, ...] = (
        Jsonb(draft.model_dump(mode="json", by_alias=True)),
        render_resume_latex(document["fullName"], draft),
        resume_id,
        user_id,
    )
    if expected_revision is not None:
        parameters += (expected_revision,)
    cursor = await connection.execute(
        f"""
        UPDATE resume_documents
        SET draft = %s, latex_source = %s, revision = revision + 1
        WHERE id = %s AND user_id = %s{revision_clause}
        RETURNING {RESUME_DOCUMENT_PROJECTION}
        """,
        parameters,
    )
    return await cursor.fetchone()


async def _session_by_id(
    connection: AsyncConnection,
    *,
    user_id: UUID,
    session_id: UUID,
) -> dict[str, Any] | None:
    cursor = await connection.execute(
        f"""
        SELECT {SESSION_PROJECTION}
        FROM resume_tailoring_sessions AS session
        JOIN resume_documents AS resume ON resume.id = session.resume_id
        WHERE session.id = %s AND session.user_id = %s
        """,
        (session_id, user_id),
    )
    return await cursor.fetchone()


async def begin_tailoring_session(
    connection: AsyncConnection,
    *,
    user_id: UUID,
    resume_id: UUID,
    job_id: UUID | None,
    reuse_active: bool = True,
) -> dict[str, Any]:
    # Starting a workspace is intentionally idempotent. React development mode
    # can invoke its effect twice, so serialize requests for the same
    # user/resume/job key before checking or creating the active session.
    lock_key = f"resume-tailoring-session:{user_id}:{resume_id}:{job_id or 'no-job'}"
    await connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
        (lock_key,),
    )
    resume = await owned_resume_document(
        connection, user_id=user_id, resume_id=resume_id
    )
    if job_id is not None:
        cursor = await connection.execute("SELECT id FROM jobs WHERE id = %s", (job_id,))
        if not await cursor.fetchone():
            raise not_found("Job")

    cursor = await connection.execute(
        """
        SELECT id, base_revision
        FROM resume_tailoring_sessions
        WHERE user_id = %s AND resume_id = %s AND job_id IS NOT DISTINCT FROM %s
          AND status = 'active'
        """,
        (user_id, resume_id, job_id),
    )
    active = await cursor.fetchone()
    if reuse_active and active and active["base_revision"] == resume["revision"]:
        session = await _session_by_id(
            connection, user_id=user_id, session_id=active["id"]
        )
        if session:
            return session
    if active:
        await connection.execute(
            """
            UPDATE resume_tailoring_sessions
            SET status = 'discarded', completed_at = now()
            WHERE id = %s
            """,
            (active["id"],),
        )

    cursor = await connection.execute(
        """
        INSERT INTO resume_tailoring_sessions (
          user_id, resume_id, job_id, base_revision, draft, latex_source
        ) VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            user_id,
            resume_id,
            job_id,
            resume["revision"],
            Jsonb(resume["draft"]),
            resume["latexSource"],
        ),
    )
    created = await cursor.fetchone()
    session = await _session_by_id(
        connection, user_id=user_id, session_id=created["id"]
    )
    if session is None:  # pragma: no cover - protected by the insert above
        raise RuntimeError("Created tailoring session could not be loaded")
    return session


async def update_tailoring_session(
    connection: AsyncConnection,
    *,
    user_id: UUID,
    session_id: UUID,
    draft: ResumeDraft,
    latex_source: str | None = None,
    chat_messages: list[TailoringSessionChatMessage] | None = None,
    chat_summary: str | None = None,
) -> dict[str, Any]:
    cursor = await connection.execute(
        """
        SELECT session.status, resume.full_name
        FROM resume_tailoring_sessions AS session
        JOIN resume_documents AS resume ON resume.id = session.resume_id
        WHERE session.id = %s AND session.user_id = %s
        FOR UPDATE OF session
        """,
        (session_id, user_id),
    )
    current = await cursor.fetchone()
    if not current:
        raise not_found("Tailoring session")
    if current["status"] != "active":
        raise AppError(409, "tailoring_session_closed", "This tailoring session is already closed.")
    source = latex_source or render_resume_latex(current["full_name"], draft)
    await connection.execute(
        """
        UPDATE resume_tailoring_sessions
        SET draft = %s,
            latex_source = %s,
            chat_messages = COALESCE(%s, chat_messages),
            chat_summary = COALESCE(%s, chat_summary)
        WHERE id = %s
        """,
        (
            Jsonb(draft.model_dump(mode="json", by_alias=True)),
            source,
            Jsonb(
                [
                    message.model_dump(mode="json", by_alias=True)
                    for message in chat_messages
                ]
            )
            if chat_messages is not None
            else None,
            chat_summary,
            session_id,
        ),
    )
    session = await _session_by_id(
        connection, user_id=user_id, session_id=session_id
    )
    if session is None:  # pragma: no cover
        raise RuntimeError("Updated tailoring session could not be loaded")
    return session


async def complete_tailoring_session(
    connection: AsyncConnection,
    *,
    user_id: UUID,
    session_id: UUID,
    update_category_resume: bool,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    cursor = await connection.execute(
        """
        SELECT session.*, resume.revision AS current_resume_revision
        FROM resume_tailoring_sessions AS session
        JOIN resume_documents AS resume ON resume.id = session.resume_id
        WHERE session.id = %s AND session.user_id = %s
        FOR UPDATE OF session, resume
        """,
        (session_id, user_id),
    )
    current = await cursor.fetchone()
    if not current:
        raise not_found("Tailoring session")
    if current["status"] != "active":
        raise AppError(409, "tailoring_session_closed", "This tailoring session is already closed.")
    if update_category_resume and current["base_revision"] != current["current_resume_revision"]:
        raise AppError(
            409,
            "resume_revision_conflict",
            "This category resume changed in another session. Reload before replacing it.",
        )

    resume: dict[str, Any] | None = None
    if update_category_resume:
        cursor = await connection.execute(
            f"""
            UPDATE resume_documents
            SET draft = %s, latex_source = %s, revision = revision + 1
            WHERE id = %s AND user_id = %s
            RETURNING {RESUME_DOCUMENT_PROJECTION}
            """,
            (
                Jsonb(current["draft"]),
                current["latex_source"],
                current["resume_id"],
                user_id,
            ),
        )
        resume = await cursor.fetchone()

    await connection.execute(
        """
        UPDATE resume_tailoring_sessions
        SET status = 'completed', update_category_resume = %s, completed_at = now()
        WHERE id = %s
        """,
        (update_category_resume, session_id),
    )
    session = await _session_by_id(
        connection, user_id=user_id, session_id=session_id
    )
    if session is None:  # pragma: no cover
        raise RuntimeError("Completed tailoring session could not be loaded")
    return session, resume


async def discard_tailoring_session(
    connection: AsyncConnection, *, user_id: UUID, session_id: UUID
) -> None:
    cursor = await connection.execute(
        """
        UPDATE resume_tailoring_sessions
        SET status = 'discarded', completed_at = now()
        WHERE id = %s AND user_id = %s AND status = 'active'
        RETURNING id
        """,
        (session_id, user_id),
    )
    if not await cursor.fetchone():
        raise not_found("Active tailoring session")


async def save_job_matches(
    connection: AsyncConnection,
    *,
    user_id: UUID,
    job_id: UUID,
    scored: list[tuple[dict[str, Any], ResumeSimilarity]],
    selected_resume_id: UUID,
    job_category: CategoryClassification,
    job_content_hash: str | None = None,
) -> list[dict[str, Any]]:
    await connection.execute(
        "UPDATE resume_job_matches SET selected = false WHERE user_id = %s AND job_id = %s",
        (user_id, job_id),
    )
    for resume, score in scored:
        selected = resume["id"] == selected_resume_id
        details = {
            "jobCategoryKey": job_category.category_key,
            "jobCategoryLabel": job_category.category_label,
            "jobCategoryConfidence": job_category.confidence,
            "resumeCategoryKey": resume["categoryKey"],
        }
        if job_content_hash:
            details["jobContentHash"] = job_content_hash
        await connection.execute(
            """
            INSERT INTO resume_job_matches (
              user_id, job_id, resume_id, resume_revision, similarity_score,
              content_score, category_score, selected, details
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (user_id, job_id, resume_id) DO UPDATE
            SET resume_revision = EXCLUDED.resume_revision,
                similarity_score = EXCLUDED.similarity_score,
                content_score = EXCLUDED.content_score,
                category_score = EXCLUDED.category_score,
                selected = EXCLUDED.selected,
                details = EXCLUDED.details
            """,
            (
                user_id,
                job_id,
                resume["id"],
                resume["revision"],
                score.similarity_score,
                score.content_score,
                score.category_score,
                selected,
                Jsonb(details),
            ),
        )
    cursor = await connection.execute(
        f"""
        SELECT {MATCH_PROJECTION}
        FROM resume_job_matches AS match
        JOIN resume_documents AS resume ON resume.id = match.resume_id
        WHERE match.user_id = %s AND match.job_id = %s
        ORDER BY match.similarity_score DESC, resume.updated_at DESC
        """,
        (user_id, job_id),
    )
    return await cursor.fetchall()
