import sys

import psycopg
from psycopg.rows import dict_row

from .config import get_database_settings
from .migration_utils import read_migrations


LOCK_NAME = "outpost_schema_migrations"


def migrate() -> None:
    settings = get_database_settings()

    with psycopg.connect(
        settings.database_url,
        autocommit=True,
        row_factory=dict_row,
        application_name="outpost-db-migrate",
    ) as connection:
        connection.execute("SELECT pg_advisory_lock(hashtext(%s))", (LOCK_NAME,))

        try:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                  id text PRIMARY KEY,
                  checksum text NOT NULL,
                  applied_at timestamptz NOT NULL DEFAULT now()
                )
                """
            )
            rows = connection.execute(
                "SELECT id, checksum FROM schema_migrations ORDER BY id"
            ).fetchall()
            applied = {row["id"]: row["checksum"] for row in rows}

            for migration in read_migrations():
                existing_checksum = applied.get(migration.migration_id)

                if existing_checksum and existing_checksum != migration.checksum:
                    raise RuntimeError(
                        f"Migration {migration.migration_id} was modified after it was "
                        "applied. Create a new migration instead."
                    )

                if existing_checksum:
                    print(f"skip  {migration.migration_id}")
                    continue

                with connection.transaction():
                    connection.execute(migration.sql)
                    connection.execute(
                        "INSERT INTO schema_migrations (id, checksum) VALUES (%s, %s)",
                        (migration.migration_id, migration.checksum),
                    )

                print(f"apply {migration.migration_id}")
        finally:
            connection.execute("SELECT pg_advisory_unlock(hashtext(%s))", (LOCK_NAME,))


def main() -> None:
    try:
        migrate()
    except Exception as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
