import hashlib
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection

LOCK_ID = 727274
SETUP_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    name TEXT PRIMARY KEY,
    checksum TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""


class MigrationFailure(RuntimeError):
    def __init__(self, migration: str, reason: str = "migration failed") -> None:
        self.migration = migration
        super().__init__(f"{reason}: {migration}")


def connect(database_url: str) -> Connection:
    engine = create_engine(database_url, future=True)
    with engine.begin() as connection:
        connection.exec_driver_sql(SETUP_SQL)
    return engine.connect()


def checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def migration_files(directory: Path) -> list[Path]:
    return sorted(directory.glob("*.sql")) if directory.exists() else []


def applied(connection) -> dict[str, str]:
    rows = connection.execute(text("SELECT name, checksum FROM schema_migrations")).all()
    return dict(rows)


def _run_file(connection, path: Path) -> None:
    sql = path.read_text(encoding="utf-8")
    if sql.lstrip().startswith("-- no-transaction"):
        with connection.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as auto:
            auto.exec_driver_sql(sql)
            auto.execute(
                text("INSERT INTO schema_migrations (name, checksum) VALUES (:name, :checksum)"),
                {"name": path.name, "checksum": checksum(path)},
            )
    else:
        with connection.begin():
            connection.exec_driver_sql(sql)
            connection.execute(
                text("INSERT INTO schema_migrations (name, checksum) VALUES (:name, :checksum)"),
                {"name": path.name, "checksum": checksum(path)},
            )


def run_migrations(database_url: str, directory: Path, dry_run: bool = False) -> None:
    engine = create_engine(database_url, future=True)
    active_migration = "migration setup"
    try:
        with engine.connect() as connection:
            connection.exec_driver_sql(SETUP_SQL)
            connection.commit()
            connection.execute(text("SELECT pg_advisory_lock(:lock_id)"), {"lock_id": LOCK_ID})
            connection.commit()
            done = applied(connection)
            connection.commit()
            paths = migration_files(directory)
            for path in paths:
                if path.name in done and done[path.name] != checksum(path):
                    raise MigrationFailure(path.name, "checksum mismatch")
            pending = [path for path in paths if path.name not in done]
            if not pending:
                print("nothing to apply")
                return
            for path in pending:
                active_migration = path.name
                if dry_run:
                    print(f"would apply {path.name}")
                    continue
                try:
                    _run_file(connection, path)
                    print(f"applied {path.name}")
                except Exception as exc:
                    raise MigrationFailure(path.name) from exc
    except MigrationFailure:
        raise
    except Exception as exc:
        raise MigrationFailure(active_migration, "database connection or migration setup failed") from exc
    finally:
        engine.dispose()
