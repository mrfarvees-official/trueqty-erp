"""Idempotent repair and default-data routines for existing installations.

When new model defaults are introduced, add their ensure_* routine here and call
it from ``backfill_tenant_defaults`` or ``backfill_shared_defaults``. Backfills
must insert missing defaults without replacing user-managed values.
"""
from sqlalchemy import select

from erp.db import get_session_factory
from erp.models import Business, Company, ensure_default_settings
from erp.tenant_db import tenant_database_name, tenant_database_url


def _database_name(session, company: Company) -> str:
    taken = set(session.scalars(select(Business.database_name)).all())
    return tenant_database_name(company.name, company.id, taken)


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
                database_name=_database_name(session, managed_company),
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


class OwnerSeedConfigurationError(RuntimeError):
    """Raised when the owner company cannot be seeded from the environment."""


def ensure_owner_company(session) -> dict | None:
    """Create the owner (parent) company, its branch, admin role, tenant registry
    row and first administrator from ``ERP_SEED_*`` settings.

    If an owner company already exists nothing is changed: the owner and its
    user-managed values are left alone. Returns ``None`` in that case, otherwise a
    summary of what was created.
    """
    import os

    from erp.auth import ph
    from erp.config import get_sqlalchemy_url
    from erp.models import AccountStatus, Branch, Role, User
    from erp.models.tenancy.branch import BranchStatus
    from erp.models.tenancy.company import CompanyStatus
    from erp.tenant_db import TenantDatabaseConfigurationError

    if session.scalar(select(Company.id).where(Company.is_owner.is_(True))) is not None:
        return None

    env = os.environ
    company_name = env.get("ERP_SEED_COMPANY_NAME", "").strip()
    branch_name = env.get("ERP_SEED_BRANCH_NAME", "").strip()
    branch_address = env.get("ERP_SEED_BRANCH_ADDRESS", "").strip()
    # Optional override; by default the name is derived as trueqty_<company>.
    database_name = env.get("ERP_SEED_TENANT_DATABASE_NAME", "").strip()
    email = env.get("ERP_SEED_ADMIN_EMAIL", "").strip()
    username = env.get("ERP_SEED_ADMIN_USERNAME", "").strip()
    password = env.get("ERP_SEED_ADMIN_PASSWORD", "")
    missing = [
        key for key, value in (
            ("ERP_SEED_COMPANY_NAME", company_name),
            ("ERP_SEED_BRANCH_NAME", branch_name),
            ("ERP_SEED_BRANCH_ADDRESS", branch_address),
            ("ERP_SEED_ADMIN_EMAIL", email),
            ("ERP_SEED_ADMIN_USERNAME", username),
            ("ERP_SEED_ADMIN_PASSWORD", password),
        ) if not value
    ]
    if missing:
        raise OwnerSeedConfigurationError("Set " + ", ".join(missing) + " in .env")
    try:
        if database_name:
            tenant_database_url(get_sqlalchemy_url(), database_name)
        else:
            database_name = tenant_database_name(
                company_name, 0, set(session.scalars(select(Business.database_name)).all())
            )
    except TenantDatabaseConfigurationError as exc:
        raise OwnerSeedConfigurationError("Tenant database name is invalid") from exc

    company = session.scalar(
        select(Company).where(Company.name == company_name).execution_options(include_deleted=True)
    )
    if company is not None and company.deleted_at is not None:
        raise RuntimeError(f"Owner company {company_name!r} exists but is soft-deleted")
    if company is None:
        company = Company(name=company_name, status=CompanyStatus.live, is_owner=True)
        session.add(company)
    else:
        company.is_owner = True
    session.flush()

    branch = session.scalar(
        select(Branch).where(Branch.company_id == company.id, Branch.name == branch_name)
        .execution_options(include_deleted=True)
    )
    if branch is None:
        branch = Branch(
            company_id=company.id, name=branch_name, address=branch_address,
            status=BranchStatus.live,
        )
        session.add(branch)
        session.flush()

    role = session.scalar(
        select(Role).where(Role.company_id == company.id, Role.name == "admin")
        .execution_options(include_deleted=True)
    )
    if role is None:
        role = Role(company_id=company.id, name="admin", description="System administrator")
        session.add(role)
        session.flush()

    business = session.scalar(select(Business).where(Business.company_id == company.id))
    if business is None:
        business = Business(
            company_id=company.id, name=company.name[:255], database_name=database_name
        )
        session.add(business)
        session.flush()

    admin = session.scalar(
        select(User).where(User.email.ilike(email)).execution_options(include_deleted=True)
    )
    created_admin = admin is None
    if admin is None:
        session.add(User(
            company_id=company.id, branch_id=branch.id, role_id=role.id,
            business_id=business.id, email=email, username=username,
            password=ph.hash(password), status=AccountStatus.active,
        ))
    elif admin.company_id != company.id:
        raise RuntimeError(f"{email} already belongs to another company")
    session.flush()
    return {
        "company": company_name, "branch": branch_name,
        "username": username, "email": email, "created_admin": created_admin,
    }


def backfill_shared_defaults() -> int:
    from erp.models.tenancy.setting import DEFAULT_SETTINGS

    with get_session_factory()() as session:
        ensure_default_settings(session)
        try:
            owner = ensure_owner_company(session)
        except OwnerSeedConfigurationError as exc:
            owner = None
            print(f"skipped owner company seed: {exc}")
        if owner is not None:
            print(f"created owner company: {owner['company']}")
        session.commit()
    return len(DEFAULT_SETTINGS)


SYSTEM_USER_ID = 0  # recorded as ``updated_by`` for catalog-seeded prices


def ensure_feature_catalog(session) -> dict[str, int]:
    """Sync ``models/catalog/definitions.py`` into a client tenant database.

    Inserts missing features, packages, package membership and initial prices.
    Existing rows are never modified and soft-deleted rows are never revived, so
    user-managed prices, discounts and enablement are preserved. Databases without
    the catalog tables (the owner/parent database) are skipped. Returns counts of
    rows created.
    """
    from sqlalchemy import inspect

    from erp.models.catalog.definitions import FEATURES, PACKAGES
    from erp.models.isolated import Feature, FeaturesCost, Package, PackageFeatures

    created = {"features": 0, "packages": 0, "package_features": 0, "prices": 0}
    if not inspect(session.get_bind()).has_table(Feature.__tablename__):
        return created

    def existing(model, **where):
        return session.scalar(
            select(model).where(*(getattr(model, k) == v for k, v in where.items()))
            .execution_options(include_deleted=True)
        )

    feature_rows: dict[str, Feature] = {}
    for definition in FEATURES:
        parent = feature_rows.get(definition.parent) if definition.parent else None
        if definition.parent and parent is None:
            raise RuntimeError(
                f"Catalog feature {definition.name!r}: parent {definition.parent!r} must be listed first"
            )
        row = existing(Feature, name=definition.name)
        if row is None:
            row = Feature(
                name=definition.name,
                sub_feature=parent is not None,
                feature_id=parent.id if parent else None,
            )
            session.add(row)
            session.flush()
            created["features"] += 1
        feature_rows[definition.name] = row
        if (
            definition.default_price is not None
            and row.deleted_at is None
            and existing(FeaturesCost, feature_id=row.id) is None
        ):
            session.add(FeaturesCost(
                feature_id=row.id, price=definition.default_price, updated_by=SYSTEM_USER_ID
            ))
            created["prices"] += 1

    for definition in PACKAGES:
        package = existing(Package, name=definition.name)
        if package is None:
            package = Package(name=definition.name, discount=definition.discount)
            session.add(package)
            session.flush()
            created["packages"] += 1
        if package.deleted_at is not None:
            continue
        for feature_name in definition.features:
            feature = feature_rows.get(feature_name) or existing(Feature, name=feature_name)
            if feature is None:
                raise RuntimeError(
                    f"Catalog package {definition.name!r}: unknown feature {feature_name!r}"
                )
            if feature.deleted_at is None and existing(
                PackageFeatures, package_id=package.id, feature_id=feature.id
            ) is None:
                session.add(PackageFeatures(package_id=package.id, feature_id=feature.id))
                created["package_features"] += 1
    session.flush()
    return created


def backfill_tenant_defaults(session, *, company_id: int) -> None:
    """Insert tenant-specific defaults here as they are added to the product."""
    created = ensure_feature_catalog(session)
    if any(created.values()):
        summary = ", ".join(f"{count} {name}" for name, count in created.items() if count)
        print(f"company {company_id}: catalog synced ({summary})")


def backfill_company(
    company: Company, *, base_url: str, migrations_dir, parent_migrations_dir=None
) -> None:
    """The owner company gets ``migrations/parent``; clients get ``migrations/tenants``."""
    from pathlib import Path

    from erp.migrate.tenants import parent_directory_for

    if company.is_owner:
        migrations_dir = parent_migrations_dir or parent_directory_for(Path(migrations_dir))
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
        return Company(
            id=company.id, name=company.name, status=company.status, is_owner=company.is_owner
        )


def backfill(
    company_key: str | None,
    *,
    base_url: str,
    migrations_dir,
    central_migrations_dir,
    parent_migrations_dir=None,
) -> None:
    from erp.migrate.runner import run_migrations

    run_migrations(base_url, central_migrations_dir)
    backfill_shared_defaults()
    if company_key is None:
        with get_session_factory()() as session:
            companies = session.scalars(select(Company).order_by(Company.id)).all()
            snapshots = [
                Company(id=row.id, name=row.name, status=row.status, is_owner=row.is_owner)
                for row in companies
            ]
    else:
        snapshots = [resolve_company(company_key)]
    errors = []
    for company in snapshots:
        try:
            backfill_company(
                company, base_url=base_url, migrations_dir=migrations_dir,
                parent_migrations_dir=parent_migrations_dir,
            )
        except Exception as exc:
            errors.append(f"company {company.id} ({company.name}): {exc}")
    if errors:
        raise RuntimeError("Backfill failed: " + "; ".join(errors))
