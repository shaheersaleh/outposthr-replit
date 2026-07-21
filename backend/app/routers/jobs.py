from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from ..auth.contracts import AuthUser
from ..auth.router import CurrentUserDependency
from ..database import get_connection
from ..errors import not_found
from ..fit_scoring.service import enqueue_fit_score_task
from ..models import JobCreate, JobStatus


Connection = Annotated[AsyncConnection, Depends(get_connection)]

JOB_PROJECTION = """
  j.id, j.source, j.external_id AS "externalId", j.source_url AS "sourceUrl",
  j.application_url AS "applicationUrl", j.company_name AS "companyName", j.title,
  j.description, j.location_text AS "locationText", j.workplace,
  j.employment_type AS "employmentType", j.salary_min AS "salaryMin",
  j.salary_max AS "salaryMax", j.salary_currency AS "salaryCurrency", j.status,
  j.raw_payload AS "rawPayload", d.state AS "discoveryState",
  d.scrape_run_id AS "scrapeRunId",
  d.discovered_at AS "discoveredAt",
  fit.final_score AS "fitScore", fit.route AS "fitRoute",
  fit.assessment AS "fitAssessment", fit.resume_id AS "fitResumeId",
  fit.resume_revision AS "fitResumeRevision", fit.updated_at AS "fitScoredAt",
  fit_task.status AS "fitScoringStatus", fit_task.last_error AS "fitScoringError",
  fit_task.updated_at AS "fitScoringUpdatedAt",
  j.posted_at AS "postedAt", j.closes_at AS "closesAt", j.scraped_at AS "scrapedAt",
  j.created_at AS "createdAt", j.updated_at AS "updatedAt"
"""

FIT_JOIN = """
LEFT JOIN LATERAL (
  SELECT score.final_score, score.route, score.assessment,
    score.resume_id, score.resume_revision, score.updated_at
  FROM user_job_fit_scores AS score
  WHERE score.user_id = d.user_id AND score.job_id = j.id
  ORDER BY score.updated_at DESC LIMIT 1
) AS fit ON true
LEFT JOIN LATERAL (
  SELECT task.status, task.last_error, task.updated_at
  FROM user_job_fit_score_tasks AS task
  WHERE task.user_id = d.user_id AND task.job_id = j.id
  ORDER BY task.updated_at DESC LIMIT 1
) AS fit_task ON true
"""


def create_router(require_user: CurrentUserDependency) -> APIRouter:
    router = APIRouter(prefix="/jobs", tags=["jobs"])
    CurrentUser = Annotated[AuthUser, Depends(require_user)]

    @router.get("/")
    async def list_jobs(
        connection: Connection,
        current_user: CurrentUser,
        job_status: JobStatus = Query(default=JobStatus.active, alias="status"),
        search: str | None = Query(default=None, min_length=1, max_length=200),
        limit: int = Query(default=25, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ):
        parameters: list[object] = [current_user.id, job_status.value]
        search_filter = ""
        if search:
            parameters.append(search)
            search_filter = """
              AND to_tsvector(
                'english',
                coalesce(j.title, '') || ' ' || coalesce(j.company_name, '') || ' ' || coalesce(j.description, '')
              ) @@ websearch_to_tsquery('english', %s)
            """
        parameters.extend((limit, offset))
        cursor = await connection.execute(
            f"""
            SELECT {JOB_PROJECTION}
            FROM user_job_discoveries d
            JOIN jobs j ON j.id = d.job_id
            {FIT_JOIN}
            WHERE d.user_id = %s AND d.state <> 'ignored' AND j.status = %s
              {search_filter}
            ORDER BY d.discovered_at DESC LIMIT %s OFFSET %s
            """,
            parameters,
        )
        return {
            "data": await cursor.fetchall(),
            "pagination": {"limit": limit, "offset": offset},
        }

    @router.get("/{job_id}")
    async def get_job(
        job_id: UUID, connection: Connection, current_user: CurrentUser
    ):
        cursor = await connection.execute(
            f"""
            SELECT {JOB_PROJECTION}
            FROM user_job_discoveries d JOIN jobs j ON j.id = d.job_id
            {FIT_JOIN}
            WHERE j.id = %s AND d.user_id = %s
            """,
            (job_id, current_user.id),
        )
        job = await cursor.fetchone()
        if not job:
            raise not_found("Job")
        return {"data": job}

    @router.post("/", status_code=status.HTTP_201_CREATED)
    async def create_job(
        body: JobCreate, connection: Connection, current_user: CurrentUser
    ):
        cursor = await connection.execute(
            """
            INSERT INTO jobs (
              source, external_id, source_url, application_url, company_name, title,
              description, location_text, workplace, employment_type, salary_min,
              salary_max, salary_currency, posted_at, closes_at, raw_payload
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                body.source,
                body.external_id,
                str(body.source_url) if body.source_url else None,
                str(body.application_url) if body.application_url else None,
                body.company_name,
                body.title,
                body.description,
                body.location_text,
                body.workplace.value,
                body.employment_type,
                body.salary_min,
                body.salary_max,
                body.salary_currency,
                body.posted_at,
                body.closes_at,
                Jsonb(body.raw_payload),
            ),
        )
        job_id = (await cursor.fetchone())["id"]
        await connection.execute(
            """
            INSERT INTO user_job_discoveries (user_id, job_id, state)
            VALUES (%s, %s, 'scraped')
            """,
            (current_user.id, job_id),
        )
        await enqueue_fit_score_task(connection, user_id=current_user.id, job_id=job_id)
        projection = await connection.execute(
            f"""
            SELECT {JOB_PROJECTION}
            FROM user_job_discoveries d JOIN jobs j ON j.id = d.job_id
            {FIT_JOIN}
            WHERE j.id = %s AND d.user_id = %s
            """,
            (job_id, current_user.id),
        )
        return {"data": await projection.fetchone()}

    return router
