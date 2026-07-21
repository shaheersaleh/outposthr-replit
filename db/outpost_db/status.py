import sys

import psycopg
from psycopg.rows import dict_row

from .config import get_database_settings
from .migration_utils import read_migrations


def show_status() -> None:
    settings = get_database_settings()

    with psycopg.connect(
        settings.database_url,
        row_factory=dict_row,
        application_name="outpost-db-status",
    ) as connection:
        table_exists = connection.execute(
            "SELECT to_regclass('public.schema_migrations') IS NOT NULL AS exists"
        ).fetchone()
        applied: dict[str, str] = {}

        if table_exists and table_exists["exists"]:
            rows = connection.execute(
                "SELECT id, checksum FROM schema_migrations ORDER BY id"
            ).fetchall()
            applied = {row["id"]: row["checksum"] for row in rows}

        for migration in read_migrations():
            checksum = applied.get(migration.migration_id)
            state = (
                "pending"
                if checksum is None
                else "applied"
                if checksum == migration.checksum
                else "changed"
            )
            print(f"{state:<8} {migration.migration_id}")


def main() -> None:
    try:
        show_status()
    except Exception as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
