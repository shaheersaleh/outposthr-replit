import asyncio
import hashlib
import logging
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, Request, Response, UploadFile, status
from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from ..auth.contracts import AuthUser
from ..auth.router import CurrentUserDependency
from ..config import get_settings
from ..database import get_connection
from ..errors import AppError, not_found
from ..models import FactSource, ProfileFactCreate, normalize_personal_fact_label
from ..resume_categories import classify_resume_profile
from ..resume_documents import (
    RESUME_DOCUMENT_PROJECTION,
    profile_draft_to_resume_draft,
    upsert_resume_document,
)
from .agent import parse_resume_with_agent
from .latex import render_profile_draft_latex
from .parser import extract_pdf_text_result
from .schemas import ProfileDraft


logger = logging.getLogger("outpost.onboarding")
Connection = Annotated[AsyncConnection, Depends(get_connection)]
UPLOAD_PROJECTION = """
  id, original_filename AS "filename", size_bytes AS "sizeBytes", status,
  progress, error_message AS "errorMessage", created_at AS "createdAt",
  updated_at AS "updatedAt", finalized_at AS "finalizedAt",
  (latex_source IS NOT NULL) AS "hasLatex"
"""


async def process_resume(pool: Any, upload_id: UUID) -> None:
    async with pool.connection() as connection:
        lock_cursor = await connection.execute(
            "SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS acquired",
            (str(upload_id),),
        )
        lock = await lock_cursor.fetchone()
        if not lock["acquired"]:
            return
        try:
            cursor = await connection.execute(
                """
                UPDATE resume_uploads
                SET status = 'parsing', progress = 20, error_message = NULL
                WHERE id = %s AND status IN ('queued', 'parsing')
                  AND file_content IS NOT NULL
                RETURNING file_content
                """,
                (upload_id,),
            )
            row = await cursor.fetchone()
            await connection.commit()
            if not row:
                return

            extraction = await asyncio.to_thread(
                extract_pdf_text_result, bytes(row["file_content"])
            )
            text = extraction.text
            logger.info(
                "resume_text_extraction upload_id=%s method=%s quality=%.3f",
                upload_id,
                extraction.method,
                extraction.quality,
            )
            await connection.execute(
                "UPDATE resume_uploads SET progress = 70 WHERE id = %s",
                (upload_id,),
            )
            await connection.commit()
            draft = await parse_resume_with_agent(text)
            latex_source = render_profile_draft_latex(draft)
            await connection.execute(
                """
                UPDATE resume_uploads
                SET status = 'completed', progress = 100, parsed_draft = %s,
                    extracted_text = %s, latex_source = %s,
                    error_message = NULL
                WHERE id = %s
                """,
                (
                    Jsonb(draft.model_dump(mode="json", by_alias=True)),
                    text,
                    latex_source,
                    upload_id,
                ),
            )
            await connection.commit()
        except Exception as exc:
            logger.warning("Resume parsing failed for %s", upload_id, exc_info=True)
            await connection.rollback()
            await connection.execute(
                """
                UPDATE resume_uploads
                SET status = 'failed', error_message = %s
                WHERE id = %s
                """,
                (str(exc)[:1000] or "Resume parsing failed", upload_id),
            )
            await connection.commit()
        finally:
            await connection.execute(
                "SELECT pg_advisory_unlock(hashtextextended(%s, 0))",
                (str(upload_id),),
            )
            await connection.commit()


def enqueue_resume_processing(app: Any, upload_id: UUID) -> asyncio.Task[None]:
    task = asyncio.create_task(
        process_resume(app.state.db, upload_id),
        name=f"resume-parser-{upload_id}",
    )
    app.state.resume_tasks.add(task)
    task.add_done_callback(app.state.resume_tasks.discard)
    return task


async def recover_resume_processing(app: Any) -> None:
    async with app.state.db.connection() as connection:
        cursor = await connection.execute(
            """
            SELECT id
            FROM resume_uploads
            WHERE status IN ('queued', 'parsing') AND file_content IS NOT NULL
            ORDER BY created_at
            """
        )
        uploads = await cursor.fetchall()
    for upload in uploads:
        enqueue_resume_processing(app, upload["id"])


async def stop_resume_processing(app: Any) -> None:
    tasks = tuple(app.state.resume_tasks)
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


async def _owned_upload(
    connection: AsyncConnection, upload_id: UUID, user_id: UUID, *, for_update: bool = False
) -> dict[str, Any]:
    suffix = " FOR UPDATE" if for_update else ""
    cursor = await connection.execute(
        f"SELECT * FROM resume_uploads WHERE id = %s AND user_id = %s{suffix}",
        (upload_id, user_id),
    )
    row = await cursor.fetchone()
    if not row:
        raise not_found("Resume upload")
    return row


def _fact_rows(draft: ProfileDraft, source_reference: str) -> list[tuple[Any, ...]]:
    rows: list[tuple[Any, ...]] = []
    contact = draft.contact_info.model_dump(mode="json", by_alias=True, exclude_none=True)

    def append_fact(
        fact_type: str,
        label: str,
        value: Any,
        sort_order: int,
    ) -> None:
        fact = ProfileFactCreate(
            fact_type=fact_type,
            label=label,
            value=value,
            source=FactSource.resume,
            source_reference=source_reference,
            is_verified=True,
            sort_order=sort_order,
        )
        rows.append(
            (
                fact.fact_type.value,
                fact.label,
                fact.value,
                fact.source_reference,
                fact.sort_order,
            )
        )

    contact_fields = (
        ("fullName", "Full name"),
        ("email", "Email"),
        ("phone", "Phone"),
        ("linkedinUrl", "LinkedIn"),
        ("websiteUrl", "Website"),
    )
    for sort_order, (field, label) in enumerate(contact_fields):
        if value := contact.get(field):
            append_fact("personal", label, value, sort_order)
    for index, item in enumerate(draft.education):
        value = item.model_dump(mode="json", by_alias=True, exclude_none=True)
        append_fact("education", item.degree or item.institution, value, index)
    for index, item in enumerate(draft.work_experience):
        value = item.model_dump(mode="json", by_alias=True, exclude_none=True)
        append_fact("work_experience", item.title or item.company, value, index)
    for index, item in enumerate(draft.projects):
        value = item.model_dump(mode="json", by_alias=True, exclude_none=True)
        append_fact("project", item.name, value, index)
    for index, skill in enumerate(draft.skills):
        append_fact("skill", skill, skill, index)
    preferences: dict[str, Any] = {
        "minimumMatchThreshold": draft.target_preferences.min_match_threshold,
    }
    if draft.target_preferences.target_roles:
        preferences["keywords"] = draft.target_preferences.target_roles
    if draft.target_preferences.preferred_location:
        preferences["locations"] = [draft.target_preferences.preferred_location]
    if draft.target_preferences.target_roles or draft.target_preferences.preferred_location:
        append_fact("target_preference", "Job search preferences", preferences, 0)
    return rows


def create_router(require_user: CurrentUserDependency) -> APIRouter:
    router = APIRouter(prefix="/onboarding/resumes", tags=["onboarding"])
    CurrentUser = Annotated[AuthUser, Depends(require_user)]

    @router.post("", status_code=status.HTTP_202_ACCEPTED)
    async def upload_resume(
        request: Request,
        connection: Connection,
        current_user: CurrentUser,
        file: Annotated[UploadFile, File(description="Resume PDF")],
    ):
        settings = get_settings()
        filename = Path(file.filename or "resume.pdf").name
        if file.content_type not in {"application/pdf", "application/x-pdf"} or not filename.casefold().endswith(".pdf"):
            raise AppError(415, "unsupported_resume_type", "Only PDF resumes are supported.")
        content = bytearray()
        try:
            while chunk := await file.read(1024 * 1024):
                content.extend(chunk)
                if len(content) > settings.resume_max_bytes:
                    raise AppError(
                        413,
                        "resume_too_large",
                        f"Resume must be no larger than {settings.resume_max_bytes} bytes.",
                    )
        finally:
            await file.close()
        if not content.startswith(b"%PDF-"):
            raise AppError(400, "invalid_pdf", "The uploaded file is not a valid PDF.")
        cursor = await connection.execute(
            """
            INSERT INTO resume_uploads (
              user_id, original_filename, content_type, size_bytes, sha256, file_content
            ) VALUES (%s, %s, 'application/pdf', %s, %s, %s)
            RETURNING id, original_filename AS "filename", size_bytes AS "sizeBytes",
                      status, progress, created_at AS "createdAt"
            """,
            (
                current_user.id,
                filename,
                len(content),
                hashlib.sha256(content).hexdigest(),
                bytes(content),
            ),
        )
        upload = await cursor.fetchone()
        await connection.commit()
        enqueue_resume_processing(request.app, upload["id"])
        return {"data": upload}

    @router.get("/{upload_id}/status")
    async def resume_status(upload_id: UUID, connection: Connection, current_user: CurrentUser):
        await _owned_upload(connection, upload_id, current_user.id)
        cursor = await connection.execute(
            f"SELECT {UPLOAD_PROJECTION} FROM resume_uploads WHERE id = %s", (upload_id,)
        )
        return {"data": await cursor.fetchone()}

    @router.get("/{upload_id}/draft")
    async def get_draft(upload_id: UUID, connection: Connection, current_user: CurrentUser):
        upload = await _owned_upload(connection, upload_id, current_user.id)
        if upload["status"] != "completed":
            raise AppError(409, "resume_not_ready", "Resume parsing has not completed.")
        return {"data": ProfileDraft.model_validate(upload["parsed_draft"])}

    @router.get("/{upload_id}/latex")
    async def get_latex_resume(
        upload_id: UUID, connection: Connection, current_user: CurrentUser
    ):
        upload = await _owned_upload(connection, upload_id, current_user.id)
        if upload["status"] != "completed" or not upload["latex_source"]:
            raise AppError(409, "resume_not_ready", "Resume LaTeX is not available yet.")
        return {
            "data": {
                "filename": f"{Path(upload['original_filename']).stem}.tex",
                "latexSource": upload["latex_source"],
            }
        }

    @router.delete("/{upload_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_resume(
        upload_id: UUID, connection: Connection, current_user: CurrentUser
    ) -> Response:
        upload = await _owned_upload(connection, upload_id, current_user.id, for_update=True)
        if upload["finalized_at"] is not None:
            raise AppError(409, "resume_finalized", "A finalized resume cannot be removed.")
        await connection.execute("DELETE FROM resume_uploads WHERE id = %s", (upload_id,))
        await connection.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.put("/{upload_id}/draft")
    async def update_draft(
        upload_id: UUID, body: ProfileDraft, connection: Connection, current_user: CurrentUser
    ):
        upload = await _owned_upload(connection, upload_id, current_user.id)
        if upload["status"] != "completed" or upload["finalized_at"] is not None:
            raise AppError(409, "resume_draft_locked", "This resume draft cannot be edited.")
        latex_source = render_profile_draft_latex(body)
        await connection.execute(
            "UPDATE resume_uploads SET parsed_draft = %s, latex_source = %s WHERE id = %s",
            (
                Jsonb(body.model_dump(mode="json", by_alias=True)),
                latex_source,
                upload_id,
            ),
        )
        return {"data": body}

    @router.post("/{upload_id}/finalize")
    async def finalize_resume(
        upload_id: UUID,
        connection: Connection,
        current_user: CurrentUser,
        request: Request,
    ):
        upload = await _owned_upload(connection, upload_id, current_user.id)
        if upload["status"] != "completed":
            raise AppError(409, "resume_not_ready", "Resume parsing has not completed.")
        source_reference = f"resume-upload:{upload_id}"
        resume = None
        if upload["finalized_at"] is None:
            draft = ProfileDraft.model_validate(upload["parsed_draft"])
            should_complete_onboarding = not current_user.onboarding_complete
            # Do not hold a database row lock while an external classifier responds.
            # The row is locked and checked again before any facts are created.
            await connection.commit()
            classification = await asyncio.to_thread(
                classify_resume_profile,
                draft,
                getattr(request.state, "request_id", "-"),
            )
            upload = await _owned_upload(
                connection, upload_id, current_user.id, for_update=True
            )
            if upload["finalized_at"] is not None:
                cursor = await connection.execute(
                    f"SELECT {RESUME_DOCUMENT_PROJECTION} FROM resume_documents "
                    "WHERE user_id = %s AND source_upload_id = %s",
                    (current_user.id, upload_id),
                )
                resume = await cursor.fetchone()
            else:
                draft = ProfileDraft.model_validate(upload["parsed_draft"])
                rows = _fact_rows(draft, source_reference)
                existing_personal = await connection.execute(
                    """
                    SELECT label
                    FROM profile_facts
                    WHERE user_id = %s AND fact_type = 'personal'
                    """,
                    (current_user.id,),
                )
                existing_personal_labels = {
                    normalize_personal_fact_label(fact["label"])
                    for fact in await existing_personal.fetchall()
                }
                for fact_type, label, value, reference, sort_order in rows:
                    if fact_type == "personal":
                        normalized_label = normalize_personal_fact_label(label)
                        if (
                            normalized_label == "full name"
                            or normalized_label in existing_personal_labels
                        ):
                            continue
                        existing_personal_labels.add(normalized_label)
                    await connection.execute(
                        """
                        INSERT INTO profile_facts (
                          user_id, fact_type, label, value, source, source_reference,
                          is_verified, sort_order
                        ) VALUES (%s, %s, %s, %s, 'resume', %s, true, %s)
                        """,
                        (
                            current_user.id,
                            fact_type,
                            label,
                            Jsonb(value),
                            reference,
                            sort_order,
                        ),
                    )
                await connection.execute(
                    "UPDATE resume_uploads SET finalized_at = now() WHERE id = %s",
                    (upload_id,),
                )
                if should_complete_onboarding:
                    await connection.execute(
                        "UPDATE users SET onboarding_completed_at = "
                        "COALESCE(onboarding_completed_at, now()) WHERE id = %s",
                        (current_user.id,),
                    )
                editable_draft = profile_draft_to_resume_draft(
                    draft,
                    account_email=str(current_user.email),
                    source_reference=source_reference,
                )
                resume = await upsert_resume_document(
                    connection,
                    user_id=current_user.id,
                    draft=editable_draft,
                    source_upload_id=upload_id,
                    source_filename=upload["original_filename"],
                    full_name=draft.contact_info.full_name or current_user.full_name,
                    classification=classification,
                )
        if resume is None:
            cursor = await connection.execute(
                f"SELECT {RESUME_DOCUMENT_PROJECTION} FROM resume_documents "
                "WHERE user_id = %s AND source_upload_id = %s",
                (current_user.id, upload_id),
            )
            resume = await cursor.fetchone()
        cursor = await connection.execute(
            """
            SELECT id, fact_type AS "factType", label, value, source,
                   source_reference AS "sourceReference", is_verified AS "isVerified",
                   sort_order AS "sortOrder"
            FROM profile_facts
            WHERE user_id = %s AND source_reference = %s
            ORDER BY fact_type, sort_order
            """,
            (current_user.id, source_reference),
        )
        return {
            "data": {
                "facts": await cursor.fetchall(),
                "resume": resume,
                "onboardingComplete": True,
            }
        }

    return router
