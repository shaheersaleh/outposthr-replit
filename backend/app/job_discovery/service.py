from __future__ import annotations

import asyncio
import logging
from typing import Any
from uuid import UUID

from fastapi import FastAPI

from ..config import get_settings
from . import repository
from .linkedin_client import LinkedInFetchError, LinkedInGuestClient
from .normalization import job_title_matches_keyword
from .playwright_fallback import PlaywrightDescriptionFallback
from .schemas import LinkedInJob


logger = logging.getLogger("outpost.job_discovery")


async def execute_scrape_run(app: FastAPI, *, run_id: UUID, user_id: UUID) -> None:
    settings = get_settings()
    found = inserted = updated = skipped = errors = 0
    messages: list[str] = []
    try:
        async with app.state.db.connection() as connection:
            run = await repository.get_run(connection, run_id=run_id, user_id=user_id)
            await repository.mark_running(connection, run_id)
            cached_id = await repository.find_cached_run(
                connection,
                run_id=run_id,
                keywords=run["keywords"],
                locations=run["locations"],
                workplace=run["workplace"],
                cache_seconds=settings.job_scrape_cache_seconds,
            )
            if cached_id:
                reused = await repository.reuse_cached_run(
                    connection,
                    cached_run_id=cached_id,
                    run_id=run_id,
                    user_id=user_id,
                )
                await repository.finish_run(
                    connection,
                    run_id=run_id,
                    status="completed",
                    found=reused,
                    inserted=0,
                    updated=reused,
                    skipped=0,
                    errors=0,
                    error_message="Reused a recent equivalent LinkedIn search.",
                )
                return

        candidates: dict[str, LinkedInJob] = {}
        async with LinkedInGuestClient(
            min_delay=settings.job_scrape_min_delay_seconds,
            max_delay=settings.job_scrape_max_delay_seconds,
        ) as client:
            for keyword in run["keywords"]:
                for location in run["locations"] or [None]:
                    page = 0
                    while page < settings.job_scrape_max_pages_per_query:
                        try:
                            results = await client.search(
                                keyword=keyword,
                                location=location,
                                workplace=run["workplace"],
                                start=page * 25,
                            )
                        except LinkedInFetchError as error:
                            errors += 1
                            messages.append(str(error))
                            page += 1
                            continue
                        if not results:
                            break
                        page_jobs: list[LinkedInJob] = []
                        for job in results:
                            if not job_title_matches_keyword(job.title, keyword):
                                logger.info(
                                    "Skipping LinkedIn job %s because title %r does not match %r",
                                    job.external_id,
                                    job.title,
                                    keyword,
                                )
                                continue
                            page_jobs.append(job)
                        async with app.state.db.connection() as connection:
                            existing_ids = await repository.existing_linkedin_external_ids(
                                connection,
                                [job.external_id for job in page_jobs],
                            )
                        page_has_new_jobs = False
                        for job in page_jobs:
                            if (
                                job.external_id not in candidates
                                and job.external_id not in existing_ids
                            ):
                                page_has_new_jobs = True
                            existing = candidates.get(job.external_id)
                            existing_matches = (
                                existing.raw_payload.get("matchedKeywords", [])
                                if existing
                                else []
                            )
                            matched = list(
                                dict.fromkeys(
                                    [*existing_matches, keyword]
                                )
                            )
                            candidates[job.external_id] = job.model_copy(
                                update={
                                    "raw_payload": {
                                        **job.raw_payload,
                                        "matchedKeywords": matched,
                                    }
                                }
                            )
                        page += 1
                        if _should_stop_search_pages(
                            pages_scraped=page,
                            baseline_pages=settings.job_scrape_pages_per_query,
                            page_has_new_jobs=page_has_new_jobs,
                            page_had_matching_jobs=bool(page_jobs),
                        ):
                            break
            found = len(candidates)
            async with app.state.db.connection() as connection:
                await repository.update_progress(
                    connection,
                    run_id=run_id,
                    found=found,
                    inserted=inserted,
                    updated=updated,
                    skipped=skipped,
                    errors=errors,
                )
            semaphore = asyncio.Semaphore(settings.job_scrape_detail_concurrency)

            async with PlaywrightDescriptionFallback(
                settings.job_scrape_playwright_enabled
            ) as fallback:
                async def enrich(job: LinkedInJob) -> tuple[LinkedInJob | None, str | None]:
                    async with semaphore:
                        try:
                            detailed = await client.fetch_detail(job)
                        except LinkedInFetchError as error:
                            detailed = job
                            detail_error = str(error)
                        else:
                            detail_error = None
                        if not detailed.description:
                            description = await fallback.description(job.source_url)
                            detailed = detailed.model_copy(update={"description": description})
                        if not detailed.description:
                            return None, detail_error or "LinkedIn description unavailable"
                        return detailed, detail_error

                tasks = [asyncio.create_task(enrich(job)) for job in candidates.values()]
                for completed in asyncio.as_completed(tasks):
                    job, error_message = await completed
                    if error_message:
                        errors += 1
                        messages.append(error_message)
                    if not job:
                        skipped += 1
                    async with app.state.db.connection() as connection:
                        if job:
                            saved = await repository.upsert_job(
                                connection,
                                user_id=user_id,
                                run_id=run_id,
                                job=job,
                            )
                            if saved["inserted"]:
                                inserted += 1
                            else:
                                updated += 1
                        await repository.update_progress(
                            connection,
                            run_id=run_id,
                            found=found,
                            inserted=inserted,
                            updated=updated,
                            skipped=skipped,
                            errors=errors,
                        )

        async with app.state.db.connection() as connection:
            successful = inserted + updated
            status = "completed" if not errors else "partial" if successful else "failed"
            await repository.finish_run(
                connection,
                run_id=run_id,
                status=status,
                found=found,
                inserted=inserted,
                updated=updated,
                skipped=skipped,
                errors=errors,
                error_message=_summary(messages),
            )
    except asyncio.CancelledError:
        raise
    except Exception as error:
        logger.exception("LinkedIn scrape run %s failed", run_id)
        async with app.state.db.connection() as connection:
            await repository.finish_run(
                connection,
                run_id=run_id,
                status="failed",
                found=found,
                inserted=inserted,
                updated=updated,
                skipped=skipped,
                errors=errors + 1,
                error_message=str(error)[:500],
            )


def _summary(messages: list[str]) -> str | None:
    unique = list(dict.fromkeys(message for message in messages if message))
    return "; ".join(unique)[:500] if unique else None


def _should_stop_search_pages(
    *,
    pages_scraped: int,
    baseline_pages: int,
    page_has_new_jobs: bool,
    page_had_matching_jobs: bool,
) -> bool:
    if pages_scraped < baseline_pages:
        return False
    return page_has_new_jobs or not page_had_matching_jobs
