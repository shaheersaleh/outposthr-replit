from collections.abc import AsyncIterator

from fastapi import Request
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from .config import Settings


def create_pool(settings: Settings) -> AsyncConnectionPool:
    return AsyncConnectionPool(
        conninfo=settings.database_url,
        min_size=1,
        max_size=settings.db_pool_max,
        open=False,
        check=AsyncConnectionPool.check_connection,
        kwargs={"application_name": "outpost-backend", "row_factory": dict_row},
        name="outpost-backend",
    )


async def get_connection(request: Request) -> AsyncIterator[AsyncConnection]:
    async with request.app.state.db.connection() as connection:
        yield connection
