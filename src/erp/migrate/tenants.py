"""Apply and inspect tenant migrations one registered database at a time."""
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from erp.db import get_session_factory
from erp.models import Business
from erp.config import get_sqlalchemy_url
from erp.tenant_db import TenantDatabaseConfigurationError, tenant_database_url

from .runner import MigrationFailure, applied, checksum, connect, migration_files, run_migrations


class TenantMigrationFailures(RuntimeError):
    def __init__(self, failures: list[str]) -> None:
        self.failures = failures
        super().__init__("; ".join(failures))


def registered_tenants() -> list[tuple[int, str, str]]:
    try:
        with get_session_factory()() as session:
            rows = session.scalars(select(Business).order_by(Business.id)).all()
            tenants = [(row.id, row.name, row.database_name) for row in rows]
    except SQLAlchemyError as exc:
        raise TenantMigrationFailures(
            ["shared database unavailable while loading tenant registry"]
        ) from exc
    owners: dict[str, int] = {}
    for tenant_id, _name, database_name in tenants:
        try:
            tenant_database_url(get_sqlalchemy_url(), database_name)
        except TenantDatabaseConfigurationError as exc:
            raise TenantMigrationFailures(
                [f"tenant {tenant_id}: invalid database configuration"]
            ) from exc
        owner = owners.get(database_name)
        if owner is not None and owner != tenant_id:
            raise TenantMigrationFailures(
                [f"tenants {owner} and {tenant_id}: database assigned more than once"]
            )
        owners[database_name] = tenant_id
    return tenants


def tenant_database_for_id(tenant_id: int) -> tuple[str, str]:
    for registered_id, name, database_name in registered_tenants():
        if registered_id == tenant_id:
            return name, database_name
    raise TenantMigrationFailures([f"tenant {tenant_id}: not registered"])


def run_tenant_migrations(
    base_url: str,
    directory: Path,
    *,
    dry_run: bool = False,
    tenant_ids: set[int] | None = None,
) -> None:
    tenants = registered_tenants()
    failures: list[str] = []
    selected = [tenant for tenant in tenants if tenant_ids is None or tenant[0] in tenant_ids]
    for tenant_id, name, database_name in selected:
        try:
            url = tenant_database_url(base_url, database_name)
            print(f"tenant {tenant_id} ({name}):")
            run_migrations(url, directory, dry_run=dry_run)
        except MigrationFailure as exc:
            failures.append(f"tenant {tenant_id} ({name}): {exc}")
        except (SQLAlchemyError, OSError, TenantDatabaseConfigurationError):
            failures.append(f"tenant {tenant_id} ({name}): database unavailable or invalid")
        except Exception:
            failures.append(f"tenant {tenant_id} ({name}): migration setup failed")
    if tenant_ids is not None:
        found = {tenant[0] for tenant in selected}
        missing = tenant_ids - found
        failures.extend(f"tenant {tenant_id}: not registered" for tenant_id in sorted(missing))
    if failures:
        raise TenantMigrationFailures(failures)


def tenant_migration_status(
    base_url: str, directory: Path, *, tenant_ids: set[int] | None = None
) -> list[tuple[int, str, list[tuple[str, str]]]]:
    statuses = []
    for tenant_id, name, database_name in registered_tenants():
        if tenant_ids is not None and tenant_id not in tenant_ids:
            continue
        try:
            url = tenant_database_url(base_url, database_name)
            with connect(url) as connection:
                done = applied(connection)
            rows = []
            for path in migration_files(directory):
                state = "pending" if path.name not in done else (
                    "checksum mismatch" if done[path.name] != checksum(path) else "applied"
                )
                rows.append((path.name, state))
            statuses.append((tenant_id, name, rows))
        except Exception:
            statuses.append((tenant_id, name, [("database", "unavailable")]))
    return statuses
