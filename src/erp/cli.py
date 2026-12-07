import argparse
import os
from pathlib import Path
import sys

from erp.config import get_sqlalchemy_url, load_config
from erp.migrate.diff import migration_operations
from erp.migrate.files import write_migration
from erp.migrate.render import render_migration
from erp.migrate.runner import applied, checksum, connect, migration_files, run_migrations


def cmd_new(args):
    path = write_migration(args.dir, args.name, "-- write your SQL here\n")
    print(f"created {path}")


def cmd_status(args):
    with connect(get_sqlalchemy_url()) as conn:
        done = applied(conn)
        for path in migration_files(args.dir):
            if path.name not in done:
                mark = " "
            elif done[path.name] != checksum(path):
                mark = "!"
            else:
                mark = "x"
            print(f"[{mark}] {path.name}")


def cmd_up(args):
    run_migrations(get_sqlalchemy_url(), args.dir, args.dry_run)


def cmd_makemigration(args):
    url = get_sqlalchemy_url()
    with connect(url) as conn:
        done = applied(conn)
        paths = migration_files(args.dir)
        for path in paths:
            if path.name in done and done[path.name] != checksum(path):
                sys.exit(f"checksum mismatch: {path.name} was modified after being applied")
        pending = [path.name for path in paths if path.name not in done]
        missing = sorted(set(done) - {path.name for path in paths})
        if missing:
            sys.exit("applied migration files are missing: " + ", ".join(missing))
        if pending:
            sys.exit("apply existing migrations before generating a new one: " + ", ".join(pending))
        diff = migration_operations(conn)
    if diff.empty:
        print("no model changes detected")
        return
    sql = render_migration(diff)
    path = write_migration(args.dir, args.name, sql)
    print(f"created {path}")


def cmd_seed(args):
    """Create an idempotent demo company and its first administrator."""
    from sqlalchemy import select

    from erp.auth import ph
    from erp.db import get_session_factory
    from erp.models import AccountStatus, Branch, Company, Role, User
    from erp.models.tenancy.setting import DEFAULT_SETTINGS, ensure_default_settings
    from erp.models.tenancy.branch import BranchStatus
    from erp.models.tenancy.company import CompanyStatus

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
                email=email,
                username=username,
                password=ph.hash(password),
                status=AccountStatus.active,
            )
            db.add(admin)
            created_admin = True
        elif admin.role_id != role.id:
            raise RuntimeError(f"{email} already exists but is not assigned the admin role")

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


def main(argv=None):
    load_config()
    program = Path(sys.argv[0]).stem.lower()
    if program not in {"erp", "mytool"}:
        program = "erp"
    parser = argparse.ArgumentParser(prog=program)
    parser.add_argument("--dir", type=Path, default=Path("migrations"))
    sub = parser.add_subparsers(dest="command", required=True)

    p_new = sub.add_parser("new", help="create a migration file")
    p_new.add_argument("name")
    p_new.set_defaults(func=cmd_new)

    sub.add_parser("status", help="show applied/pending").set_defaults(func=cmd_status)

    p_up = sub.add_parser("up", help="apply pending migrations")
    p_up.add_argument("--dry-run", action="store_true")
    p_up.set_defaults(func=cmd_up)

    p_make = sub.add_parser("makemigration", help="generate SQL from model changes")
    p_make.add_argument("name")
    p_make.set_defaults(func=cmd_makemigration)

    p_seed = sub.add_parser("seed", help="create a demo company and admin user")
    p_seed.set_defaults(func=cmd_seed)

    p_settings = sub.add_parser("settings", help="manage application settings")
    settings_sub = p_settings.add_subparsers(dest="settings_command", required=True)
    p_settings_init = settings_sub.add_parser("init", help="insert any missing default settings")
    p_settings_init.set_defaults(func=cmd_settings_init)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
