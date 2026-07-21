from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
import logging
import re
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from ..config import Settings
from ..resume_schemas import ResumeDraft
from ..routers.resumes import select_resume_for_job_match
from .agent import FitScoringConfigurationError, assess_fit
from .schemas import FitAssessment, FitRoute, final_score, route_for_score


SCORING_VERSION = "fit-v3"
logger = logging.getLogger("outpost.fit_scoring")

FIT_SCORE_PROJECTION = """
  score.id, score.user_id AS "userId", score.job_id AS "jobId",
  score.resume_id AS "resumeId", score.resume_revision AS "resumeRevision",
  score.job_content_hash AS "jobContentHash",
  score.scoring_version AS "scoringVersion", score.model_name AS "modelName",
  score.final_score AS "score", score.route, score.assessment,
  (SELECT resume.title FROM resume_documents AS resume
    WHERE resume.id = score.resume_id) AS "resumeTitle",
  (SELECT resume.category_key FROM resume_documents AS resume
    WHERE resume.id = score.resume_id) AS "resumeCategoryKey",
  (SELECT resume.category_label FROM resume_documents AS resume
    WHERE resume.id = score.resume_id) AS "resumeCategoryLabel",
  score.created_at AS "createdAt", score.updated_at AS "updatedAt"
"""


def _trim(value: str | None, limit: int) -> str:
    return (value or "").strip()[:limit]


def job_snapshot(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": _trim(job.get("title"), 300),
        "company": _trim(job.get("company_name") or job.get("companyName"), 300),
        "description": _trim(job.get("description"), 24_000),
    }


def resume_snapshot(draft: ResumeDraft) -> dict[str, Any]:
    """Build a bounded, contact-free representation for model input."""

    return {
        "headline": _trim(draft.headline, 300),
        "summary": _trim(draft.summary, 2_500),
        "skills": [_trim(skill, 200) for skill in draft.skills[:100]],
        "experience": [
            {
                "title": _trim(item.title, 300),
                "company": _trim(item.company, 300),
                "dates": _trim(item.dates, 200),
                "description": _trim(item.description, 1_500),
                "highlights": [_trim(value, 500) for value in item.highlights[:10]],
            }
            for item in draft.experiences[:20]
        ],
        "projects": [
            {
                "name": _trim(item.name, 300),
                "role": _trim(item.role, 300),
                "description": _trim(item.description, 1_500),
            }
            for item in draft.projects[:15]
        ],
        "education": [
            {
                "institution": _trim(item.institution, 300),
                "degree": _trim(item.degree, 300),
                "description": _trim(item.description, 750),
            }
            for item in draft.education[:10]
        ],
        "additionalSections": [
            {
                "title": _trim(section.title, 300),
                "items": [_trim(item, 500) for item in section.items[:20]],
            }
            for section in draft.additional_sections[:10]
        ],
    }


def content_hash(value: dict[str, Any]) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return sha256(encoded).hexdigest()


def _tokens(text: str) -> Counter[str]:
    words = re.findall(r"[a-z0-9+#.]{2,}", text.casefold())
    stopwords = {
        "and", "are", "for", "from", "have", "into", "our", "the", "this",
        "that", "with", "you", "your", "will", "work", "role", "team",
        "experience", "skills", "required", "preferred",
    }
    return Counter(word for word in words if word not in stopwords)


def _resume_text(snapshot: dict[str, Any]) -> str:
    chunks: list[str] = [
        str(snapshot.get("headline") or ""),
        str(snapshot.get("summary") or ""),
        " ".join(str(skill) for skill in snapshot.get("skills") or []),
    ]
    for group in ("experience", "projects", "education", "additionalSections"):
        for entry in snapshot.get(group) or []:
            if isinstance(entry, dict):
                chunks.extend(
                    str(value)
                    for value in entry.values()
                    if isinstance(value, str)
                )
                for value in entry.values():
                    if isinstance(value, list):
                        chunks.extend(str(item) for item in value)
    return "\n".join(chunks)


def local_fit_assessment(
    job: dict[str, Any], resume: dict[str, Any], *, error: Exception | None = None
) -> FitAssessment:
    """Conservative deterministic fallback used when the scoring model fails."""

    job_text = f"{job.get('title') or ''}\n{job.get('description') or ''}"
    resume_text = _resume_text(resume)
    job_tokens = _tokens(job_text)
    resume_tokens = _tokens(resume_text)
    overlap = [token for token in job_tokens if token in resume_tokens]
    overlap_score = min(100, round((len(overlap) / max(1, len(job_tokens))) * 140))
    skill_names = [str(skill) for skill in resume.get("skills") or []]
    matched_skills = [
        {
            "skill": skill,
            "evidence": [f"The resume lists {skill}."],
        }
        for skill in skill_names
        if skill and skill.casefold() in job_text.casefold()
    ][:10]
    matched_labels = {item["skill"].casefold() for item in matched_skills}
    missing_skills = [
        {
            "skill": token,
            "importance": "preferred",
            "rationale": f"The job mentions {token}, but the resume snapshot does not show direct evidence for it.",
            "userFriendlyReason": f"{token} appears in this job description and may affect recruiter screening.",
            "recommendedAction": f"Add truthful resume evidence for {token} if you have it, or leave it out until you do.",
            "evidenceGapType": "missing_skill",
            "learningPriority": "near_term",
        }
        for token in job_tokens
        if token not in resume_tokens and token not in matched_labels
    ][:8]
    score = max(35, min(88, overlap_score))
    experience_score = max(35, min(90, score + (8 if resume.get("experience") else -8)))
    education_score = 100 if "degree" not in job_text.casefold() and "bachelor" not in job_text.casefold() else max(50, score)
    rationale = (
        "Generated with local fallback scoring because the AI fit scorer was unavailable."
    )
    if error:
        rationale += f" Provider error: {error.__class__.__name__}."
    return FitAssessment.model_validate(
        {
            "skillsScore": score,
            "experienceScore": experience_score,
            "roleAlignmentScore": score,
            "educationScore": education_score,
            "matchedSkills": matched_skills,
            "missingSkills": missing_skills,
            "evidence": [
                f"Matched {len(overlap)} job terms against the selected resume snapshot.",
                "Fallback scoring uses existing resume text only.",
            ],
            "rationale": rationale,
        }
    )


def selection_hash(job: dict[str, Any]) -> str:
    return sha256(f"{job['title']}\n{job['description']}".encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class FitScoreResult:
    row: dict[str, Any]
    cached: bool


async def owned_job(
    connection: AsyncConnection, *, user_id: UUID, job_id: UUID
) -> dict[str, Any] | None:
    cursor = await connection.execute(
        """
        SELECT job.id, job.title, job.company_name, job.description
        FROM user_job_discoveries AS discovery
        JOIN jobs AS job ON job.id = discovery.job_id
        WHERE discovery.user_id = %s AND job.id = %s
          AND discovery.state <> 'ignored' AND job.status = 'active'
        """,
        (user_id, job_id),
    )
    return await cursor.fetchone()


async def current_selected_resume(
    connection: AsyncConnection,
    *,
    user_id: UUID,
    job_id: UUID,
    job_selection_hash: str,
) -> dict[str, Any] | None:
    cursor = await connection.execute(
        """
        SELECT resume.id, resume.title, resume.category_key AS "categoryKey",
          resume.category_label AS "categoryLabel", resume.draft, resume.revision
        FROM resume_job_matches AS match
        JOIN resume_documents AS resume ON resume.id = match.resume_id
        WHERE match.user_id = %s AND match.job_id = %s AND match.selected = true
          AND resume.user_id = %s AND resume.is_active = true
          AND match.resume_revision = resume.revision
          AND match.details->>'jobContentHash' = %s
          AND NOT EXISTS (
            SELECT 1 FROM resume_documents AS candidate
            WHERE candidate.user_id = %s AND candidate.is_active = true
              AND candidate.updated_at > match.updated_at
          )
        """,
        (user_id, job_id, user_id, job_selection_hash, user_id),
    )
    return await cursor.fetchone()


async def selected_resume(
    connection: AsyncConnection,
    *,
    user_id: UUID,
    email: str,
    full_name: str,
    job: dict[str, Any],
    request_id: str,
) -> dict[str, Any]:
    selected = await current_selected_resume(
        connection,
        user_id=user_id,
        job_id=job["id"],
        job_selection_hash=selection_hash(job),
    )
    if selected:
        return selected
    _, selection = await select_resume_for_job_match(
        connection,
        user_id=user_id,
        email=email,
        full_name=full_name,
        job_id=job["id"],
        request_id=request_id,
    )
    return selection["selectedResume"]


async def cached_fit_score(
    connection: AsyncConnection,
    *,
    user_id: UUID,
    job_id: UUID,
    resume_id: UUID,
    resume_revision: int,
    job_content_hash: str,
    model_name: str,
) -> dict[str, Any] | None:
    cursor = await connection.execute(
        f"""
        SELECT {FIT_SCORE_PROJECTION}
        FROM user_job_fit_scores AS score
        WHERE score.user_id = %s AND score.job_id = %s AND score.resume_id = %s
          AND score.resume_revision = %s AND score.job_content_hash = %s
          AND score.scoring_version = %s AND score.model_name = %s
        """,
        (
            user_id,
            job_id,
            resume_id,
            resume_revision,
            job_content_hash,
            SCORING_VERSION,
            model_name,
        ),
    )
    return await cursor.fetchone()


async def latest_fit_score(
    connection: AsyncConnection, *, user_id: UUID, job_id: UUID
) -> dict[str, Any] | None:
    cursor = await connection.execute(
        f"""
        SELECT {FIT_SCORE_PROJECTION}
        FROM user_job_fit_scores AS score
        WHERE score.user_id = %s AND score.job_id = %s
        ORDER BY score.updated_at DESC LIMIT 1
        """,
        (user_id, job_id),
    )
    return await cursor.fetchone()


async def save_fit_score(
    connection: AsyncConnection,
    *,
    user_id: UUID,
    job_id: UUID,
    resume_id: UUID,
    resume_revision: int,
    job_content_hash: str,
    model_name: str,
    score: float,
    route: FitRoute,
    assessment: FitAssessment,
) -> dict[str, Any]:
    cursor = await connection.execute(
        """
        INSERT INTO user_job_fit_scores (
          user_id, job_id, resume_id, resume_revision, job_content_hash,
          scoring_version, model_name, final_score, route, assessment
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (
          user_id, job_id, resume_id, resume_revision, job_content_hash,
          scoring_version, model_name
        ) DO UPDATE SET final_score = EXCLUDED.final_score,
          route = EXCLUDED.route, assessment = EXCLUDED.assessment
        RETURNING id
        """,
        (
            user_id,
            job_id,
            resume_id,
            resume_revision,
            job_content_hash,
            SCORING_VERSION,
            model_name,
            score,
            route.value,
            Jsonb(assessment.model_dump(mode="json", by_alias=True)),
        ),
    )
    saved = await cursor.fetchone()
    projection = await connection.execute(
        f"""
        SELECT {FIT_SCORE_PROJECTION}
        FROM user_job_fit_scores AS score
        WHERE score.id = %s
        """,
        (saved["id"],),
    )
    return await projection.fetchone()


async def score_user_job(
    connection: AsyncConnection,
    *,
    user_id: UUID,
    job_id: UUID,
    email: str,
    full_name: str,
    settings: Settings,
    request_id: str = "-",
    force: bool = False,
) -> FitScoreResult:
    job = await owned_job(connection, user_id=user_id, job_id=job_id)
    if not job:
        raise ValueError("Active discovered job was not found for this user.")
    selected = await selected_resume(
        connection,
        user_id=user_id,
        email=email,
        full_name=full_name,
        job=job,
        request_id=request_id,
    )
    draft = ResumeDraft.model_validate(selected["draft"])
    safe_job = job_snapshot(job)
    safe_resume = resume_snapshot(draft)
    job_hash = content_hash(safe_job)
    if not force:
        cached = await cached_fit_score(
            connection,
            user_id=user_id,
            job_id=job_id,
            resume_id=selected["id"],
            resume_revision=selected["revision"],
            job_content_hash=job_hash,
            model_name=settings.fit_scoring_model,
        )
        if cached:
            return FitScoreResult(row=cached, cached=True)

    # Never hold a database transaction open while waiting for an external model.
    await connection.commit()
    try:
        assessment = await assess_fit(safe_job, safe_resume)
    except Exception as error:
        logger.warning(
            "fit_scoring_provider_failed request_id=%s user_id=%s job_id=%s "
            "status=fallback error_type=%s",
            request_id,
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
    saved = await save_fit_score(
        connection,
        user_id=user_id,
        job_id=job_id,
        resume_id=selected["id"],
        resume_revision=selected["revision"],
        job_content_hash=job_hash,
        model_name=settings.fit_scoring_model,
        score=score,
        route=route,
        assessment=assessment,
    )
    return FitScoreResult(row=saved, cached=False)


async def enqueue_fit_score_task(
    connection: AsyncConnection,
    *,
    user_id: UUID,
    job_id: UUID,
    scrape_run_id: UUID | None = None,
) -> dict[str, Any]:
    cursor = await connection.execute(
        """
        INSERT INTO user_job_fit_score_tasks (user_id, job_id, scrape_run_id, status)
        VALUES (%s, %s, %s, 'pending')
        ON CONFLICT (user_id, job_id) DO UPDATE SET
          scrape_run_id = COALESCE(EXCLUDED.scrape_run_id, user_job_fit_score_tasks.scrape_run_id),
          status = 'pending',
          attempts = 0,
          last_error = NULL,
          locked_at = NULL
        RETURNING id, user_id AS "userId", job_id AS "jobId", status
        """,
        (user_id, job_id, scrape_run_id),
    )
    return await cursor.fetchone()


async def enqueue_missing_fit_score_tasks(
    connection: AsyncConnection, *, limit: int = 100
) -> int:
    cursor = await connection.execute(
        """
        INSERT INTO user_job_fit_score_tasks (user_id, job_id, scrape_run_id, status)
        SELECT discovery.user_id, discovery.job_id, discovery.scrape_run_id, 'pending'
        FROM user_job_discoveries AS discovery
        JOIN jobs AS job ON job.id = discovery.job_id
        WHERE discovery.state <> 'ignored' AND job.status = 'active'
          AND NOT EXISTS (
            SELECT 1 FROM user_job_fit_score_tasks AS task
            WHERE task.user_id = discovery.user_id AND task.job_id = discovery.job_id
          )
          AND NOT EXISTS (
            SELECT 1 FROM user_job_fit_scores AS score
            WHERE score.user_id = discovery.user_id AND score.job_id = discovery.job_id
          )
        ORDER BY discovery.discovered_at DESC
        LIMIT %s
        ON CONFLICT (user_id, job_id) DO NOTHING
        RETURNING id
        """,
        (limit,),
    )
    return len(await cursor.fetchall())


async def recover_failed_fit_score_tasks(
    connection: AsyncConnection, *, limit: int = 100
) -> int:
    cursor = await connection.execute(
        """
        WITH candidates AS (
          SELECT task.id
          FROM user_job_fit_score_tasks AS task
          JOIN jobs AS job ON job.id = task.job_id
          WHERE task.status = 'failed'
            AND task.completed_score_id IS NULL
            AND job.status = 'active'
            AND NOT EXISTS (
              SELECT 1 FROM user_job_fit_scores AS score
              WHERE score.user_id = task.user_id AND score.job_id = task.job_id
            )
          ORDER BY task.updated_at
          LIMIT %s
        )
        UPDATE user_job_fit_score_tasks AS task
        SET status = 'pending', attempts = 0, last_error = NULL, locked_at = NULL
        FROM candidates
        WHERE task.id = candidates.id
        RETURNING task.id
        """,
        (limit,),
    )
    return len(await cursor.fetchall())


async def claim_fit_score_tasks(
    connection: AsyncConnection, *, limit: int
) -> list[dict[str, Any]]:
    cursor = await connection.execute(
        """
        WITH candidates AS (
          SELECT id FROM user_job_fit_score_tasks
          WHERE status = 'pending'
             OR (status = 'running' AND locked_at < now() - interval '5 minutes')
          ORDER BY updated_at, created_at
          LIMIT %s
          FOR UPDATE SKIP LOCKED
        )
        UPDATE user_job_fit_score_tasks AS task
        SET status = 'running', attempts = attempts + 1, locked_at = now(), last_error = NULL
        FROM candidates
        WHERE task.id = candidates.id
        RETURNING task.id, task.user_id AS "userId", task.job_id AS "jobId", task.attempts
        """,
        (limit,),
    )
    return await cursor.fetchall()


async def complete_fit_score_task(
    connection: AsyncConnection, *, task_id: UUID, score_id: UUID
) -> None:
    await connection.execute(
        """
        UPDATE user_job_fit_score_tasks
        SET status = 'completed', completed_score_id = %s, locked_at = NULL, last_error = NULL
        WHERE id = %s
        """,
        (score_id, task_id),
    )


async def fail_fit_score_task(
    connection: AsyncConnection,
    *,
    task_id: UUID,
    error_message: str,
    attempts: int,
    max_attempts: int,
) -> None:
    status = "failed" if attempts >= max_attempts else "pending"
    await connection.execute(
        """
        UPDATE user_job_fit_score_tasks
        SET status = %s, last_error = %s, locked_at = NULL
        WHERE id = %s
        """,
        (status, error_message[:500], task_id),
    )


async def skip_fit_score_task(
    connection: AsyncConnection, *, task_id: UUID, reason: str
) -> None:
    await connection.execute(
        """
        UPDATE user_job_fit_score_tasks
        SET status = 'skipped', last_error = %s, locked_at = NULL
        WHERE id = %s
        """,
        (reason[:500], task_id),
    )


async def task_user(
    connection: AsyncConnection, *, user_id: UUID
) -> dict[str, Any] | None:
    cursor = await connection.execute(
        "SELECT id, email, full_name AS \"fullName\" FROM users WHERE id = %s",
        (user_id,),
    )
    return await cursor.fetchone()


__all__ = [
    "FitScoringConfigurationError",
    "FitScoreResult",
    "cached_fit_score",
    "claim_fit_score_tasks",
    "complete_fit_score_task",
    "content_hash",
    "enqueue_fit_score_task",
    "enqueue_missing_fit_score_tasks",
    "fail_fit_score_task",
    "recover_failed_fit_score_tasks",
    "job_snapshot",
    "latest_fit_score",
    "local_fit_assessment",
    "owned_job",
    "resume_snapshot",
    "save_fit_score",
    "score_user_job",
    "skip_fit_score_task",
    "task_user",
]
