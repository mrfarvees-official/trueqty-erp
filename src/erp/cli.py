import argparse
import os
from pathlib import Path
import sys

from erp.config import get_sqlalchemy_url, load_config
from erp.migrate.diff import migration_operations
from erp.migrate.files import write_migration
from erp.migrate.render import render_migration
from erp.migrate.render import render_initial_migration
from erp.migrate.runner import (
    MigrationFailure, applied, checksum, connect, migration_files, run_migrations,
)
from erp.migrate.tenants import (
    TenantMigrationFailures, run_tenant_migrations, run_company_tenant_migrations,
    registered_tenants, tenant_database_for_id,
    tenant_migration_status,
)
from erp.models import Base, IsolatedBase
from erp.tenant_db import tenant_database_url


def cmd_new(args):
    path = write_migration(args.dir or Path("migrations"), args.name, "-- write your SQL here\n")
    print(f"created {path}")


def cmd_status(args):
    if args.scope == "central":
        directory = args.dir or Path("migrations")
        with connect(get_sqlalchemy_url()) as conn:
            done = applied(conn)
            for path in migration_files(directory):
                if path.name not in done:
                    mark = " "
                elif done[path.name] != checksum(path):
                    mark = "!"
                else:
                    mark = "x"
                print(f"[{mark}] {path.name}")
        return

    directory = args.dir or Path("migrations") / "tenants"
    try:
        statuses = tenant_migration_status(get_sqlalchemy_url(), directory)
    except TenantMigrationFailures as exc:
        raise SystemExit(str(exc)) from None
    for tenant_id, name, rows in statuses:
        print(f"tenant {tenant_id} ({name}):")
        for migration, state in rows:
            print(f"  [{state}] {migration}")


def cmd_up(args):
    central_dir = args.dir or Path("migrations")
    tenant_dir = Path("migrations") / "tenants" if args.dir is None else args.dir / "tenants"
    try:
        if args.target == "tenant":
            if args.company:
                run_company_tenant_migrations(
                    get_sqlalchemy_url(), tenant_dir, args.company, dry_run=args.dry_run
                )
            else:
                run_tenant_migrations(get_sqlalchemy_url(), tenant_dir, dry_run=args.dry_run)
            return
        elif args.target is not None:
            raise SystemExit("usage: erp up [tenant [company]]")
        elif args.company is not None:
            raise SystemExit("company may only be supplied as: erp up tenant <company>")
        elif args.scope in {"central", "all"}:
            run_migrations(get_sqlalchemy_url(), central_dir, args.dry_run)
        if args.scope in {"tenants", "all"}:
            run_tenant_migrations(
                get_sqlalchemy_url(), tenant_dir, dry_run=args.dry_run
            )
    except (MigrationFailure, TenantMigrationFailures) as exc:
        raise SystemExit(str(exc)) from None


def cmd_makemigration(args):
    name_parts = args.name
    if name_parts and name_parts[0] == "tenant":
        if len(name_parts) != 2:
            raise SystemExit("usage: erp makemigration tenant <name>")
        name, scope = name_parts[1], "tenant"
    else:
        if len(name_parts) != 1:
            raise SystemExit("usage: erp makemigration <name> [--scope tenant]")
        name, scope = name_parts[0], args.scope
    if scope == "tenant":
        directory = (args.dir or Path("migrations")) / "tenants"
        if args.bootstrap:
            if migration_files(directory):
                raise SystemExit("tenant migrations already exist; remove --bootstrap")
            path = write_migration(
                directory,
                name,
                render_initial_migration(IsolatedBase.metadata),
            )
            print(f"created {path}")
            return
        try:
            tenant_id = args.tenant_id
            if tenant_id is None:
                tenants = registered_tenants()
                if not tenants:
                    raise TenantMigrationFailures(
                        ["no registered tenant database is available for schema comparison"]
                    )
                tenant_id = tenants[0][0]
            _name, database_name = tenant_database_for_id(tenant_id)
            url = tenant_database_url(get_sqlalchemy_url(), database_name)
        except TenantMigrationFailures as exc:
            raise SystemExit(str(exc)) from None
        metadata = IsolatedBase.metadata
    else:
        directory = args.dir or Path("migrations")
        url = get_sqlalchemy_url()
        metadata = Base.metadata

    with connect(url) as conn:
        done = applied(conn)
        paths = migration_files(directory)
        for path in paths:
            if path.name in done and done[path.name] != checksum(path):
                sys.exit(f"checksum mismatch: {path.name} was modified after being applied")
        pending = [path.name for path in paths if path.name not in done]
        missing = sorted(set(done) - {path.name for path in paths})
        if missing:
            sys.exit("applied migration files are missing: " + ", ".join(missing))
        if pending:
            sys.exit("apply existing migrations before generating a new one: " + ", ".join(pending))
        diff = migration_operations(conn, metadata)
    if diff.empty:
        print("no model changes detected")
        return
    sql = render_migration(diff)
    path = write_migration(directory, name, sql)
    print(f"created {path}")


def cmd_seed(args):
    """Create an idempotent demo company and its first administrator."""
    from sqlalchemy import select

    from erp.auth import ph
    from erp.config import get_sqlalchemy_url
    from erp.db import get_session_factory
    from erp.models import AccountStatus, Branch, Business, Company, Role, User
    from erp.models.tenancy.setting import DEFAULT_SETTINGS, ensure_default_settings
    from erp.models.tenancy.branch import BranchStatus
    from erp.models.tenancy.company import CompanyStatus
    from erp.tenant_db import TenantDatabaseConfigurationError, tenant_database_url

    company_name = os.environ["ERP_SEED_COMPANY_NAME"]
    branch_name = os.environ["ERP_SEED_BRANCH_NAME"]
    branch_address = os.environ["ERP_SEED_BRANCH_ADDRESS"]
    email = os.environ.get("ERP_SEED_ADMIN_EMAIL", "").strip()
    username = os.environ.get("ERP_SEED_ADMIN_USERNAME", "").strip()
    password = os.environ.get("ERP_SEED_ADMIN_PASSWORD", "")
    missing_seed_credentials = [
        name for name, value in (
            ("ERP_SEED_ADMIN_EMAIL", email),
            ("ERP_SEED_ADMIN_USERNAME", username),
            ("ERP_SEED_ADMIN_PASSWORD", password),
        ) if not value
    ]
    if missing_seed_credentials:
        raise RuntimeError(
            "Set " + ", ".join(missing_seed_credentials) + " in .env before running erp seed"
        )
    created_admin = False

    with get_session_factory()() as db:
        company = db.scalar(
            select(Company).where(Company.name == company_name)
            .execution_options(include_deleted=True)
        )
        if company is not None and company.deleted_at is not None:
            raise RuntimeError(f"Demo company {company_name!r} exists but is soft-deleted")
        if company is None:
            company = Company(name=company_name, status=CompanyStatus.live)
            db.add(company)
            db.flush()

        branch = db.scalar(
            select(Branch).where(Branch.name == branch_name)
            .execution_options(include_deleted=True)
        )
        if branch is not None and branch.deleted_at is not None:
            raise RuntimeError(f"Branch {branch_name!r} exists but is soft-deleted")
        if branch is not None and branch.company_id != company.id:
            raise RuntimeError(f"Branch name {branch_name!r} is already used by another company")
        if branch is None:
            branch = Branch(
                company_id=company.id,
                name=branch_name,
                address=branch_address,
                status=BranchStatus.live,
            )
            db.add(branch)
            db.flush()

        role = db.scalar(
            select(Role).where(Role.name == "admin")
            .execution_options(include_deleted=True)
        )
        if role is not None and role.deleted_at is not None:
            raise RuntimeError("The global 'admin' role exists but is soft-deleted")
        if role is not None and role.company_id != company.id:
            raise RuntimeError("The global 'admin' role is already assigned to another company")
        if role is None:
            role = Role(company_id=company.id, name="admin", description="System administrator")
            db.add(role)
            db.flush()

        business = db.scalar(select(Business).where(Business.company_id == company.id))
        if business is None:
            database_name = os.environ.get("ERP_SEED_TENANT_DATABASE_NAME", "").strip()
            if not database_name:
                raise RuntimeError("Set ERP_SEED_TENANT_DATABASE_NAME in .env before seeding tenants")
            try:
                tenant_database_url(get_sqlalchemy_url(), database_name)
            except TenantDatabaseConfigurationError as exc:
                raise RuntimeError("ERP_SEED_TENANT_DATABASE_NAME is invalid") from exc
            business = Business(
                company_id=company.id,
                name=company.name[:255],
                database_name=database_name,
            )
            db.add(business)
            db.flush()

        admin = db.scalar(
            select(User).where(User.email.ilike(email))
            .execution_options(include_deleted=True)
        )
        if admin is not None and admin.deleted_at is not None:
            raise RuntimeError(f"{email} exists but is soft-deleted; restore it before seeding")
        if admin is None:
            admin = User(
                company_id=company.id,
                branch_id=branch.id,
                role_id=role.id,
                business_id=business.id,
                email=email,
                username=username,
                password=ph.hash(password),
                status=AccountStatus.active,
            )
            db.add(admin)
            created_admin = True
        elif admin.role_id != role.id:
            raise RuntimeError(f"{email} already exists but is not assigned the admin role")
        elif admin.business_id is None:
            admin.business_id = business.id

        ensure_default_settings(db)
        db.commit()

    print(f"Seeded company: {company_name}")
    print(f"Seeded branch: {branch_name}")
    print(f"Ensured {len(DEFAULT_SETTINGS)} default settings")
    print(f"Admin username: {username}")
    print(f"Admin email: {email}")
    if not created_admin:
        print("Admin already existed; its password was not changed.")


def cmd_settings_init(_args):
    from erp.db import get_session_factory
    from erp.models.tenancy.setting import DEFAULT_SETTINGS, ensure_default_settings

    with get_session_factory()() as db:
        ensure_default_settings(db)
        db.commit()
    print(f"Ensured {len(DEFAULT_SETTINGS)} default settings")


def cmd_backfill(args):
    from erp.backfill import backfill

    try:
        backfill(
            args.company,
            base_url=get_sqlalchemy_url(),
            migrations_dir=args.dir or Path("migrations") / "tenants",
            central_migrations_dir=Path("migrations"),
        )
    except Exception as exc:
        raise SystemExit(str(exc)) from None


def main(argv=None):
    load_config()
    program = Path(sys.argv[0]).stem.lower()
    if program not in {"erp", "mytool"}:
        program = "erp"
    parser = argparse.ArgumentParser(prog=program)
    parser.add_argument("--dir", type=Path)
    sub = parser.add_subparsers(dest="command", required=True)

    p_new = sub.add_parser("new", help="create a migration file")
    p_new.add_argument("name")
    p_new.set_defaults(func=cmd_new)

    p_status = sub.add_parser("status", help="show applied/pending")
    p_status.add_argument("--scope", choices=("central", "tenants"), default="central")
    p_status.set_defaults(func=cmd_status)

    p_up = sub.add_parser("up", help="apply pending migrations")
    p_up.add_argument("--dry-run", action="store_true")
    p_up.add_argument("--scope", choices=("central", "tenants", "all"), default="central")
    p_up.add_argument("target", nargs="?")
    p_up.add_argument("company", nargs="?")
    p_up.set_defaults(func=cmd_up)

    p_make = sub.add_parser("makemigration", help="generate SQL from model changes")
    p_make.add_argument("name", nargs="+")
    p_make.add_argument("--scope", choices=("central", "tenant"), default="central")
    p_make.add_argument("--tenant-id", type=int)
    p_make.add_argument("--bootstrap", action="store_true")
    p_make.set_defaults(func=cmd_makemigration)

    p_seed = sub.add_parser("seed", help="create a demo company and admin user")
    p_seed.set_defaults(func=cmd_seed)

    p_settings = sub.add_parser("settings", help="manage application settings")
    settings_sub = p_settings.add_subparsers(dest="settings_command", required=True)
    p_settings_init = settings_sub.add_parser("init", help="insert any missing default settings")
    p_settings_init.set_defaults(func=cmd_settings_init)

    p_backfill = sub.add_parser("backfill", help="provision tenant databases and repair defaults")
    p_backfill.add_argument("company", nargs="?")
    p_backfill.set_defaults(func=cmd_backfill)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
