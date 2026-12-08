"""Apply and inspect tenant migrations one registered database at a time."""
from pathlib import Path

from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import SQLAlchemyError

from erp.db import get_session_factory
from erp.models import Business, Company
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


def owner_business_ids() -> set[int]:
    """Registry IDs of businesses belonging to the owner (parent) company."""
    try:
        with get_session_factory()() as session:
            return set(session.scalars(
                select(Business.id).join(Company, Company.id == Business.company_id)
                .where(Company.is_owner.is_(True))
            ).all())
    except SQLAlchemyError as exc:
        raise TenantMigrationFailures(
            ["shared database unavailable while loading the owner company"]
        ) from exc


def parent_directory_for(tenant_directory: Path) -> Path:
    """``migrations/parent`` next to ``migrations/tenants``."""
    return tenant_directory.parent / "parent"


def tenant_database_for_id(tenant_id: int) -> tuple[str, str]:
    for registered_id, name, database_name in registered_tenants():
        if registered_id == tenant_id:
            return name, database_name
    raise TenantMigrationFailures([f"tenant {tenant_id}: not registered"])


def tenant_for_company(company_key: str) -> tuple[int, str, str, int]:
    """Resolve a company by numeric ID or exact name and return its tenant registry row."""
    try:
        with get_session_factory()() as session:
            query = select(Company)
            if company_key.isdecimal():
                query = query.where(Company.id == int(company_key))
            else:
                query = query.where(Company.name == company_key)
            company = session.scalar(query)
            if company is None:
                raise TenantMigrationFailures([f"company {company_key!r}: not found"])
            businesses = session.scalars(
                select(Business).where(Business.company_id == company.id).order_by(Business.id)
            ).all()
            if len(businesses) != 1:
                raise TenantMigrationFailures([
                    f"company {company.id} ({company.name}): expected one registered business, found {len(businesses)}"
                ])
            business = businesses[0]
            return business.id, business.name, business.database_name, company.id
    except SQLAlchemyError as exc:
        raise TenantMigrationFailures(["shared database unavailable while resolving company"]) from exc


def ensure_tenant_database(base_url: str, database_name: str) -> bool:
    """Create a missing PostgreSQL database; return True if this call created it."""
    tenant_database_url(base_url, database_name)  # validate assignment before DDL
    engine = create_engine(base_url, pool_pre_ping=True)
    created = False
    try:
        with engine.connect() as connection:
            exists = connection.scalar(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": database_name},
            )
        if exists:
            return False
        preparer = engine.dialect.identifier_preparer
        quoted_name = preparer.quote(database_name)
        try:
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
                connection.exec_driver_sql(f"CREATE DATABASE {quoted_name}")
            created = True
        except SQLAlchemyError:
            # A concurrent backfill may have created it after our existence check.
            with engine.connect() as connection:
                exists = connection.scalar(
                    text("SELECT 1 FROM pg_database WHERE datname = :name"),
                    {"name": database_name},
                )
            if not exists:
                raise
        return created
    except Exception as exc:
        raise TenantMigrationFailures(
            [f"tenant database provisioning failed for configured database {database_name!r}"]
        ) from exc
    finally:
        engine.dispose()


def run_tenant_migrations(
    base_url: str,
    directory: Path,
    *,
    dry_run: bool = False,
    tenant_ids: set[int] | None = None,
    create_missing: bool = False,
    parent_directory: Path | None = None,
) -> None:
    """Apply ``directory`` to client tenants and ``parent_directory`` to the owner only."""
    tenants = registered_tenants()
    owners = owner_business_ids()
    parent_directory = parent_directory or parent_directory_for(directory)
    failures: list[str] = []
    selected = [tenant for tenant in tenants if tenant_ids is None or tenant[0] in tenant_ids]
    for tenant_id, name, database_name in selected:
        try:
            if create_missing:
                created = ensure_tenant_database(base_url, database_name)
                print("  created database" if created else "  database exists")
            url = tenant_database_url(base_url, database_name)
            print(f"tenant {tenant_id} ({name}):")
            run_migrations(
                url, parent_directory if tenant_id in owners else directory, dry_run=dry_run
            )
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


def run_company_tenant_migrations(
    base_url: str,
    directory: Path,
    company_key: str,
    *,
    create_missing: bool = False,
    dry_run: bool = False,
    parent_directory: Path | None = None,
) -> None:
    tenant_id, name, database_name, _company_id = tenant_for_company(company_key)
    run_tenant_migrations(
        base_url,
        directory,
        tenant_ids={tenant_id},
        create_missing=create_missing,
        dry_run=dry_run,
        parent_directory=parent_directory,
    )


def tenant_migration_status(
    base_url: str, directory: Path, *, tenant_ids: set[int] | None = None,
    parent_directory: Path | None = None,
) -> list[tuple[int, str, list[tuple[str, str]]]]:
    owners = owner_business_ids()
    parent_directory = parent_directory or parent_directory_for(directory)
    statuses = []
    for tenant_id, name, database_name in registered_tenants():
        if tenant_ids is not None and tenant_id not in tenant_ids:
            continue
        try:
            url = tenant_database_url(base_url, database_name)
            with connect(url) as connection:
                done = applied(connection)
            rows = []
            for path in migration_files(parent_directory if tenant_id in owners else directory):
                state = "pending" if path.name not in done else (
                    "checksum mismatch" if done[path.name] != checksum(path) else "applied"
                )
                rows.append((path.name, state))
            statuses.append((tenant_id, name, rows))
        except Exception:
            statuses.append((tenant_id, name, [("database", "unavailable")]))
    return statuses
