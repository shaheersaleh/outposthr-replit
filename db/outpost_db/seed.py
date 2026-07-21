"""Load idempotent development records into PostgreSQL."""

import sys
from pathlib import Path

import psycopg

from .config import get_database_settings


SEED_FILE = Path(__file__).resolve().parents[1] / "seeds" / "development.sql"


def seed() -> None:
    settings = get_database_settings()
    with psycopg.connect(
        settings.database_url,
        application_name="outpost-db-seed",
    ) as connection:
        connection.execute(SEED_FILE.read_text(encoding="utf-8"))
    print("seed  development jobs")


def main() -> None:
    try:
        seed()
    except Exception as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
