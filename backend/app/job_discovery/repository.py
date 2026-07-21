from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from ..config import Settings
from ..errors import AppError, not_found
from ..fit_scoring.service import enqueue_fit_score_task
from .normalization import expand_profile_keyword, split_search_locations
from .schemas import LinkedInJob, ScrapeRunCreate


RUN_PROJECTION = """
  id, source, status, keywords, location_text AS "location", locations, workplace,
  found_count AS "foundCount", inserted_count AS "insertedCount",
  updated_count AS "updatedCount", skipped_count AS "skippedCount",
  error_count AS "errorCount", error_message AS "errorMessage",
  started_at AS "startedAt", finished_at AS "finishedAt",
  created_at AS "createdAt", updated_at AS "updatedAt"
"""


async def create_run(
    connection: AsyncConnection,
    *,
    user_id: UUID,
    body: ScrapeRunCreate,
    settings: Settings,
) -> dict[str, Any]:
    await connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (str(user_id),)
    )
    active = await (
        await connection.execute(
            "SELECT id FROM job_scrape_runs WHERE user_id = %s "
            "AND status IN ('queued', 'running') LIMIT 1",
            (user_id,),
        )
    ).fetchone()
    if active:
        raise AppError(
            409,
            "scrape_already_running",
            "A LinkedIn scrape is already running for this account.",
            {"runId": active["id"]},
        )
    if settings.job_scrape_cooldown_seconds:
        latest = await (
            await connection.execute(
                "SELECT created_at FROM job_scrape_runs WHERE user_id = %s "
                "AND status IN ('completed', 'partial') AND found_count > 0 "
                "ORDER BY created_at DESC LIMIT 1",
                (user_id,),
            )
        ).fetchone()
        if latest:
            elapsed = (datetime.now(timezone.utc) - latest["created_at"]).total_seconds()
            if elapsed < settings.job_scrape_cooldown_seconds:
                retry_after = max(1, int(settings.job_scrape_cooldown_seconds - elapsed))
                raise AppError(
                    429,
                    "scrape_cooldown",
                    "Please wait before starting another LinkedIn scrape.",
                    {"retryAfterSeconds": retry_after},
                )

    keywords, locations, workplace = await resolve_search(
        connection,
        user_id=user_id,
        requested_keywords=body.keywords,
        requested_location=body.location,
        max_queries=settings.job_scrape_max_queries,
        max_locations=settings.job_scrape_max_locations,
    )
    cursor = await connection.execute(
        f"""
        INSERT INTO job_scrape_runs (
          user_id, keywords, location_text, locations, workplace
        ) VALUES (%s, %s, %s, %s, %s)
        RETURNING {RUN_PROJECTION}
        """,
        (
            user_id,
            Jsonb(keywords),
            locations[0] if locations else None,
            Jsonb(locations),
            workplace,
        ),
    )
    return await cursor.fetchone()


async def resolve_search(
    connection: AsyncConnection,
    *,
    user_id: UUID,
    requested_keywords: list[str],
    requested_location: str | None,
    max_queries: int,
    max_locations: int,
) -> tuple[list[str], list[str], str]:
    cursor = await connection.execute(
        """
        SELECT fact_type, label, value FROM profile_facts
        WHERE user_id = %s AND is_verified = true
          AND fact_type IN ('target_preference', 'skill')
        ORDER BY fact_type DESC, sort_order, created_at
        """,
        (user_id,),
    )
    rows = await cursor.fetchall()
    keywords = list(requested_keywords)
    locations: list[str] = []
    for row in rows:
        value = row["value"]
        if row["fact_type"] != "target_preference":
            continue
        if isinstance(value, dict):
            for key in ("keywords", "targetRoles"):
                items = value.get(key)
                if isinstance(items, list):
                    keywords.extend(
                        expand_profile_keyword(str(item))
                        for item in items
                        if str(item).strip()
                    )
            location_values = value.get("locations")
            if isinstance(location_values, list):
                locations.extend(str(item) for item in location_values if str(item).strip())
            preferred = value.get("preferredLocation")
            if isinstance(preferred, str) and preferred.strip():
                locations.append(preferred)
        elif isinstance(value, str):
            label = str(row["label"]).casefold()
            if "location" in label:
                locations.append(value)
            elif "role" in label or "keyword" in label:
                keywords.append(expand_profile_keyword(value))

    normalized: dict[str, str] = {}
    for keyword in keywords:
        cleaned = " ".join(keyword.split())
        if cleaned:
            normalized.setdefault(cleaned.casefold(), cleaned)
    selected = list(normalized.values())[:max_queries]
    if not selected:
        raise AppError(
            422,
            "missing_job_preferences",
            "Add a target role or keyword in Target Preferences before scraping LinkedIn jobs.",
        )
    requested_locations = [requested_location] if requested_location else locations
    geographic, workplace = split_search_locations(
        requested_locations, limit=max_locations
    )
    return selected, geographic, workplace


async def get_run(
    connection: AsyncConnection, *, run_id: UUID, user_id: UUID
) -> dict[str, Any]:
    cursor = await connection.execute(
        f"SELECT {RUN_PROJECTION} FROM job_scrape_runs WHERE id = %s AND user_id = %s",
        (run_id, user_id),
    )
    row = await cursor.fetchone()
    if not row:
        raise not_found("Job scrape run")
    return row


async def get_active_run(
    connection: AsyncConnection, *, user_id: UUID
) -> dict[str, Any] | None:
    cursor = await connection.execute(
        f"""
        SELECT {RUN_PROJECTION} FROM job_scrape_runs
        WHERE user_id = %s AND status IN ('queued', 'running')
        ORDER BY created_at DESC LIMIT 1
        """,
        (user_id,),
    )
    return await cursor.fetchone()


async def get_latest_run(
    connection: AsyncConnection, *, user_id: UUID
) -> dict[str, Any] | None:
    cursor = await connection.execute(
        f"""
        SELECT {RUN_PROJECTION} FROM job_scrape_runs
        WHERE user_id = %s
        ORDER BY created_at DESC LIMIT 1
        """,
        (user_id,),
    )
    return await cursor.fetchone()


async def find_cached_run(
    connection: AsyncConnection,
    *,
    run_id: UUID,
    keywords: list[str],
    locations: list[str],
    workplace: str,
    cache_seconds: int,
) -> UUID | None:
    if not cache_seconds:
        return None
    cursor = await connection.execute(
        """
        SELECT id FROM job_scrape_runs
        WHERE id <> %s AND source = 'linkedin'
          AND status IN ('completed', 'partial')
          AND keywords = %s
          AND locations = %s
          AND workplace = %s
          AND created_at >= now() - (%s * interval '1 second')
          AND EXISTS (
            SELECT 1 FROM user_job_discoveries WHERE scrape_run_id = job_scrape_runs.id
          )
        ORDER BY finished_at DESC LIMIT 1
        """,
        (run_id, Jsonb(keywords), Jsonb(locations), workplace, cache_seconds),
    )
    row = await cursor.fetchone()
    return row["id"] if row else None


async def reuse_cached_run(
    connection: AsyncConnection,
    *,
    cached_run_id: UUID,
    run_id: UUID,
    user_id: UUID,
) -> int:
    cursor = await connection.execute(
        """
        INSERT INTO user_job_discoveries (user_id, job_id, scrape_run_id, state)
        SELECT %s, job_id, %s, 'scraped'
        FROM user_job_discoveries WHERE scrape_run_id = %s
        ON CONFLICT (user_id, job_id) DO UPDATE SET
          scrape_run_id = EXCLUDED.scrape_run_id,
          state = 'scraped',
          discovered_at = now()
        RETURNING job_id
        """,
        (user_id, run_id, cached_run_id),
    )
    rows = await cursor.fetchall()
    for row in rows:
        await enqueue_fit_score_task(
            connection,
            user_id=user_id,
            job_id=row["job_id"],
            scrape_run_id=run_id,
        )
    return len(rows)


async def mark_running(connection: AsyncConnection, run_id: UUID) -> None:
    await connection.execute(
        "UPDATE job_scrape_runs SET status = 'running', started_at = now() WHERE id = %s",
        (run_id,),
    )


async def finish_run(
    connection: AsyncConnection,
    *,
    run_id: UUID,
    status: str,
    found: int,
    inserted: int,
    updated: int,
    skipped: int,
    errors: int,
    error_message: str | None = None,
) -> None:
    await connection.execute(
        """
        UPDATE job_scrape_runs SET status = %s, found_count = %s,
          inserted_count = %s, updated_count = %s, skipped_count = %s,
          error_count = %s, error_message = %s, finished_at = now()
        WHERE id = %s
        """,
        (status, found, inserted, updated, skipped, errors, error_message, run_id),
    )


async def update_progress(
    connection: AsyncConnection,
    *,
    run_id: UUID,
    found: int,
    inserted: int,
    updated: int,
    skipped: int,
    errors: int,
) -> None:
    await connection.execute(
        """
        UPDATE job_scrape_runs SET found_count = %s, inserted_count = %s,
          updated_count = %s, skipped_count = %s, error_count = %s
        WHERE id = %s AND status = 'running'
        """,
        (found, inserted, updated, skipped, errors, run_id),
    )


async def existing_linkedin_external_ids(
    connection: AsyncConnection, external_ids: list[str]
) -> set[str]:
    if not external_ids:
        return set()
    cursor = await connection.execute(
        """
        SELECT external_id FROM jobs
        WHERE source = 'linkedin' AND external_id = ANY(%s)
        """,
        (external_ids,),
    )
    rows = await cursor.fetchall()
    return {str(row["external_id"]) for row in rows if row["external_id"]}


async def upsert_job(
    connection: AsyncConnection,
    *,
    user_id: UUID,
    run_id: UUID,
    job: LinkedInJob,
) -> dict[str, Any]:
    await connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
        (f"linkedin:{job.external_id}",),
    )
    existing = await (
        await connection.execute(
            "SELECT id FROM jobs WHERE (source = 'linkedin' AND external_id = %s) "
            "OR source_url = %s LIMIT 1 FOR UPDATE",
            (job.external_id, job.source_url),
        )
    ).fetchone()
    values = (
        job.source_url,
        job.application_url,
        job.company_name,
        job.title,
        job.description,
        job.location_text,
        job.workplace,
        job.employment_type,
        job.posted_at,
        Jsonb(job.raw_payload),
    )
    if existing:
        job_id = existing["id"]
        await connection.execute(
            """
            UPDATE jobs SET source_url = %s, application_url = %s,
              company_name = %s, title = %s, description = %s,
              location_text = %s, workplace = %s, employment_type = %s,
              posted_at = COALESCE(%s, posted_at), raw_payload = %s,
              status = 'active', scraped_at = now()
            WHERE id = %s
            """,
            (*values, job_id),
        )
        inserted = False
    else:
        cursor = await connection.execute(
            """
            INSERT INTO jobs (
              source, external_id, source_url, application_url, company_name,
              title, description, location_text, workplace, employment_type,
              posted_at, raw_payload
            ) VALUES ('linkedin', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (job.external_id, *values),
        )
        job_id = (await cursor.fetchone())["id"]
        inserted = True
    await connection.execute(
        """
        INSERT INTO user_job_discoveries (user_id, job_id, scrape_run_id, state)
        VALUES (%s, %s, %s, 'scraped')
        ON CONFLICT (user_id, job_id) DO UPDATE SET
          scrape_run_id = EXCLUDED.scrape_run_id,
          state = 'scraped',
          discovered_at = now()
        """,
        (user_id, job_id, run_id),
    )
    await enqueue_fit_score_task(
        connection, user_id=user_id, job_id=job_id, scrape_run_id=run_id
    )
    return {"jobId": job_id, "inserted": inserted}
