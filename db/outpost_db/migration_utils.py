from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re


MIGRATIONS_DIRECTORY = Path(__file__).resolve().parents[1] / "migrations"
MIGRATION_FILENAME = re.compile(r"^\d{4}_[a-z0-9_]+\.sql$")


@dataclass(frozen=True)
class Migration:
    migration_id: str
    sql: str
    checksum: str


def read_migrations() -> list[Migration]:
    migrations: list[Migration] = []

    for path in sorted(MIGRATIONS_DIRECTORY.iterdir()):
        if not path.is_file() or not MIGRATION_FILENAME.fullmatch(path.name):
            continue

        contents = path.read_bytes()
        migrations.append(
            Migration(
                migration_id=path.name,
                sql=contents.decode("utf-8"),
                checksum=sha256(contents).hexdigest(),
            )
        )

    return migrations
