from __future__ import annotations

import asyncio
import logging
from uuid import UUID

from fastapi import FastAPI

from ..config import get_settings
from .service import (
    claim_fit_score_tasks,
    complete_fit_score_task,
    enqueue_missing_fit_score_tasks,
    fail_fit_score_task,
    recover_failed_fit_score_tasks,
    score_user_job,
    skip_fit_score_task,
    task_user,
)


logger = logging.getLogger("outpost.fit_scoring.worker")


async def start_fit_scoring_worker(app: FastAPI) -> None:
    app.state.fit_scoring_tasks = set()
    settings = get_settings()
    if not settings.fit_scoring_auto_enabled:
        logger.info("Automated fit scoring worker disabled")
        return
    async with app.state.db.connection() as connection:
        queued = await enqueue_missing_fit_score_tasks(connection)
        recovered = await recover_failed_fit_score_tasks(connection)
        if queued:
            logger.info("Queued %s existing jobs for automated fit scoring", queued)
        if recovered:
            logger.info("Recovered %s failed jobs for automated fit scoring", recovered)
    task = asyncio.create_task(_worker_loop(app), name="fit-scoring-worker")
    app.state.fit_scoring_tasks.add(task)
    task.add_done_callback(app.state.fit_scoring_tasks.discard)


async def stop_fit_scoring_worker(app: FastAPI) -> None:
    tasks = list(getattr(app.state, "fit_scoring_tasks", set()))
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


async def _worker_loop(app: FastAPI) -> None:
    settings = get_settings()
    while True:
        try:
            await _process_once(app)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Automated fit scoring loop failed")
        await asyncio.sleep(settings.fit_scoring_worker_interval_seconds)


async def _process_once(app: FastAPI) -> None:
    settings = get_settings()
    async with app.state.db.connection() as connection:
        await recover_failed_fit_score_tasks(
            connection, limit=settings.fit_scoring_worker_batch_size
        )
        tasks = await claim_fit_score_tasks(
            connection, limit=settings.fit_scoring_worker_batch_size
        )
        await connection.commit()
    if tasks:
        await asyncio.gather(*(_process_task(app, task) for task in tasks))


async def _process_task(app: FastAPI, task: dict) -> None:
    settings = get_settings()
    task_id: UUID = task["id"]
    user_id: UUID = task["userId"]
    job_id: UUID = task["jobId"]
    try:
        async with app.state.db.connection() as connection:
            user = await task_user(connection, user_id=user_id)
            if not user:
                await skip_fit_score_task(
                    connection, task_id=task_id, reason="The user no longer exists."
                )
                return
            result = await score_user_job(
                connection,
                user_id=user_id,
                job_id=job_id,
                email=user["email"],
                full_name=user["fullName"],
                settings=settings,
                request_id=f"fit-task:{task_id}",
            )
            await complete_fit_score_task(
                connection, task_id=task_id, score_id=result.row["id"]
            )
    except Exception as error:
        logger.warning(
            "automated_fit_scoring_failed task_id=%s user_id=%s job_id=%s error_type=%s",
            task_id,
            user_id,
            job_id,
            error.__class__.__name__,
            exc_info=logger.isEnabledFor(logging.DEBUG),
        )
        async with app.state.db.connection() as connection:
            await fail_fit_score_task(
                connection,
                task_id=task_id,
                error_message=str(error),
                attempts=task["attempts"],
                max_attempts=settings.fit_scoring_max_attempts,
            )
