import asyncio
import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Request, status
from psycopg import AsyncConnection

from ..auth.contracts import AuthUser
from ..auth.router import CurrentUserDependency
from ..config import get_settings
from ..database import get_connection
from . import repository
from .schemas import ScrapeRun, ScrapeRunCreate
from .service import execute_scrape_run


logger = logging.getLogger("outpost.job_discovery.router")
Connection = Annotated[AsyncConnection, Depends(get_connection)]


def _scrape_run(row) -> ScrapeRun:
    cooldown_seconds = get_settings().job_scrape_cooldown_seconds
    if row["status"] not in ("queued", "running") and not row["foundCount"]:
        cooldown_seconds = 0
    return ScrapeRun.model_validate(
        {**row, "cooldownSeconds": cooldown_seconds}
    )


def create_router(require_user: CurrentUserDependency) -> APIRouter:
    router = APIRouter(prefix="/job-discovery", tags=["job discovery"])
    CurrentUser = Annotated[AuthUser, Depends(require_user)]

    @router.post("/runs", status_code=status.HTTP_202_ACCEPTED)
    async def start_run(
        request: Request,
        body: ScrapeRunCreate,
        connection: Connection,
        current_user: CurrentUser,
    ) -> dict[str, ScrapeRun]:
        row = await repository.create_run(
            connection,
            user_id=current_user.id,
            body=body,
            settings=get_settings(),
        )
        await connection.commit()
        task = asyncio.create_task(
            execute_scrape_run(
                request.app, run_id=row["id"], user_id=current_user.id
            )
        )
        request.app.state.job_scrape_tasks.add(task)
        task.add_done_callback(request.app.state.job_scrape_tasks.discard)
        return {"data": _scrape_run(row)}

    @router.get("/runs/active")
    async def active_run(
        connection: Connection,
        current_user: CurrentUser,
    ) -> dict[str, ScrapeRun | None]:
        row = await repository.get_active_run(
            connection, user_id=current_user.id
        )
        return {"data": _scrape_run(row) if row else None}

    @router.get("/runs/latest")
    async def latest_run(
        connection: Connection,
        current_user: CurrentUser,
    ) -> dict[str, ScrapeRun | None]:
        row = await repository.get_latest_run(
            connection, user_id=current_user.id
        )
        return {"data": _scrape_run(row) if row else None}

    @router.get("/runs/{run_id}")
    async def run_status(
        run_id: UUID,
        connection: Connection,
        current_user: CurrentUser,
    ) -> dict[str, ScrapeRun]:
        row = await repository.get_run(
            connection, run_id=run_id, user_id=current_user.id
        )
        return {"data": _scrape_run(row)}

    return router


async def recover_job_scrape_runs(app: FastAPI) -> None:
    app.state.job_scrape_tasks = set()
    async with app.state.db.connection() as connection:
        await connection.execute(
            """
            UPDATE job_scrape_runs SET status = 'failed', finished_at = now(),
              error_count = error_count + 1,
              error_message = 'The API restarted before this scrape completed.'
            WHERE status IN ('queued', 'running')
            """
        )


async def stop_job_scrape_runs(app: FastAPI) -> None:
    tasks = list(getattr(app.state, "job_scrape_tasks", set()))
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
