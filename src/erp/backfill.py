"""Idempotent repair and default-data routines for existing installations.

When new model defaults are introduced, add their ensure_* routine here and call
it from ``backfill_tenant_defaults`` or ``backfill_shared_defaults``. Backfills
must insert missing defaults without replacing user-managed values.
"""
from sqlalchemy import select

from erp.db import get_session_factory
from erp.models import Business, Company, ensure_default_settings
from erp.tenant_db import tenant_database_url


def _database_name(company_id: int) -> str:
    return f"tenant_{company_id}"


def ensure_business_registry(company: Company) -> Business:
    """Ensure a company has exactly one tenant registry row, without changing its DB name."""
    with get_session_factory()() as session:
        managed_company = session.get(Company, company.id)
        if managed_company is None:
            raise RuntimeError(f"Company {company.id} was not found")
        businesses = session.scalars(
            select(Business).where(Business.company_id == company.id).order_by(Business.id)
        ).all()
        if len(businesses) > 1:
            raise RuntimeError(
                f"Company {company.id} has multiple registered businesses; resolve the mapping before backfill"
            )
        if businesses:
            business = businesses[0]
        else:
            business = Business(
                company_id=company.id,
                name=managed_company.name[:255],
                database_name=_database_name(company.id),
            )
            session.add(business)
            session.flush()
        # Return a detached-safe value object with only fields needed by provisioning.
        result = Business(
            id=business.id,
            company_id=business.company_id,
            name=business.name,
            database_name=business.database_name,
        )
        session.commit()
        return result


def backfill_shared_defaults() -> int:
    from erp.models.tenancy.setting import DEFAULT_SETTINGS

    with get_session_factory()() as session:
        ensure_default_settings(session)
        session.commit()
    return len(DEFAULT_SETTINGS)


def backfill_tenant_defaults(session, *, company_id: int) -> None:
    """Insert tenant-specific defaults here as they are added to the product."""
    # There are currently no canonical tenant feature/package rows. Keep this
    # idempotent hook so future tenant defaults are repaired by the same command.
    return None


def backfill_company(company: Company, *, base_url: str, migrations_dir) -> None:
    from erp.migrate.tenants import ensure_tenant_database
    from erp.migrate.runner import run_migrations

    business = ensure_business_registry(company)
    tenant_database_url(base_url, business.database_name)
    created = ensure_tenant_database(base_url, business.database_name)
    print(f"company {company.id} ({company.name}): {'created database' if created else 'database exists'}")
    run_migrations(
        tenant_database_url(base_url, business.database_name), migrations_dir
    )

    # Migrations create missing tables before the model-level default repair runs.
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(tenant_database_url(base_url, business.database_name), pool_pre_ping=True)
    try:
        with sessionmaker(bind=engine, expire_on_commit=False)() as session:
            backfill_tenant_defaults(session, company_id=company.id)
            session.commit()
    finally:
        engine.dispose()


def resolve_company(company_key: str) -> Company:
    with get_session_factory()() as session:
        query = select(Company)
        query = query.where(Company.id == int(company_key)) if company_key.isdecimal() else query.where(
            Company.name == company_key
        )
        company = session.scalar(query)
        if company is None:
            raise RuntimeError(f"Company {company_key!r} was not found")
        # Copy fields before closing the session to avoid detached lazy loads.
        return Company(id=company.id, name=company.name, status=company.status)


def backfill(
    company_key: str | None,
    *,
    base_url: str,
    migrations_dir,
    central_migrations_dir,
) -> None:
    from erp.migrate.runner import run_migrations

    run_migrations(base_url, central_migrations_dir)
    backfill_shared_defaults()
    if company_key is None:
        with get_session_factory()() as session:
            companies = session.scalars(select(Company).order_by(Company.id)).all()
            snapshots = [
                Company(id=row.id, name=row.name, status=row.status) for row in companies
            ]
    else:
        snapshots = [resolve_company(company_key)]
    errors = []
    for company in snapshots:
        try:
            backfill_company(company, base_url=base_url, migrations_dir=migrations_dir)
        except Exception as exc:
            errors.append(f"company {company.id} ({company.name}): {exc}")
    if errors:
        raise RuntimeError("Backfill failed: " + "; ".join(errors))
