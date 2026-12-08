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
    owner_business_ids, registered_tenants, tenant_database_for_id,
    tenant_migration_status,
)
from erp.models import Base, IsolatedBase, ParentBase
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
    owners = owner_business_ids()
    for tenant_id, name, rows in statuses:
        print(f"tenant {tenant_id} ({name}){' [parent]' if tenant_id in owners else ''}:")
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
    if name_parts and name_parts[0] in {"tenant", "parent"}:
        if len(name_parts) != 2:
            raise SystemExit(f"usage: erp makemigration {name_parts[0]} <name>")
        name, scope = name_parts[1], name_parts[0]
    else:
        if len(name_parts) != 1:
            raise SystemExit("usage: erp makemigration <name> [--scope tenant]")
        name, scope = name_parts[0], args.scope
    if scope in {"tenant", "parent"}:
        # "parent" is the owner company's own schema (migrations/parent, ParentBase);
        # "tenant" is the schema shared by every client tenant (migrations/tenants).
        is_parent = scope == "parent"
        directory = (args.dir or Path("migrations")) / ("parent" if is_parent else "tenants")
        metadata = ParentBase.metadata if is_parent else IsolatedBase.metadata
        if args.bootstrap:
            if migration_files(directory):
                raise SystemExit(f"{scope} migrations already exist; remove --bootstrap")
            path = write_migration(directory, name, render_initial_migration(metadata))
            print(f"created {path}")
            return
        try:
            tenant_id = args.tenant_id
            owners = owner_business_ids()
            if tenant_id is None:
                tenants = [
                    t for t in registered_tenants() if (t[0] in owners) == is_parent
                ]
                if not tenants:
                    raise TenantMigrationFailures(
                        [f"no registered {scope} database is available for schema comparison"]
                    )
                tenant_id = tenants[0][0]
            elif (tenant_id in owners) != is_parent:
                raise TenantMigrationFailures(
                    [f"tenant {tenant_id} is not a {scope} database"]
                )
            _name, database_name = tenant_database_for_id(tenant_id)
            url = tenant_database_url(get_sqlalchemy_url(), database_name)
        except TenantMigrationFailures as exc:
            raise SystemExit(str(exc)) from None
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
    """Create the owner company (TrueQty) if missing; same as the backfill step."""
    from erp.backfill import ensure_owner_company
    from erp.db import get_session_factory
    from erp.models.tenancy.setting import DEFAULT_SETTINGS, ensure_default_settings

    with get_session_factory()() as db:
        owner = ensure_owner_company(db)
        ensure_default_settings(db)
        db.commit()

    print(f"Ensured {len(DEFAULT_SETTINGS)} default settings")
    if owner is None:
        print("Owner company already exists; left unchanged.")
        return
    print(f"Seeded company: {owner['company']}")
    print(f"Seeded branch: {owner['branch']}")
    print(f"Admin username: {owner['username']}")
    print(f"Admin email: {owner['email']}")
    if not owner["created_admin"]:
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
            parent_migrations_dir=Path("migrations") / "parent",
        )
    except Exception as exc:
        raise SystemExit(str(exc)) from None


def _configure_logging():
    import logging
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def cmd_queue(args):
    from erp.queue import Worker, store

    engine = store.default_engine()
    action = args.queue_command
    if action == "work":
        _configure_logging()
        queues = [q.strip() for q in (args.queue or "").split(",") if q.strip()] or None
        worker = Worker(
            queues, engine=engine, sleep=args.sleep, max_jobs=args.max_jobs,
            max_time=args.max_time, stop_when_empty=args.stop_when_empty,
        )
        worker.install_signal_handlers()
        worker.run()
    elif action == "restart":
        store.signal_restart(engine)
        print("Restart signalled; workers exit after their current job (supervisor restarts them).")
    elif action == "failed":
        rows = store.list_failed(engine)
        for row in rows:
            first = (row.exception.strip().splitlines() or [""])[-1][:100]
            print(f"{row.uuid}  {row.failed_at:%Y-%m-%d %H:%M}  {row.queue}  {row.job_name}  {first}")
        if not rows:
            print("No failed jobs.")
    elif action == "retry":
        print(f"Re-queued {store.retry_failed(engine, args.id)} job(s).")
    elif action == "forget":
        print(f"Deleted {store.forget_failed(engine, args.id)} failed job(s).")
    elif action == "size":
        from erp.queue import config
        for name in [q.strip() for q in (args.queue or config.default_queue()).split(",")]:
            print(f"{name}: {store.size(engine, name)}")


def cmd_schedule(args):
    from erp.queue import config
    from erp.scheduling import Scheduler, build_schedule

    schedule = build_schedule()
    action = args.schedule_command
    if action == "list":
        from erp.queue import store
        tz = config.scheduler_timezone()
        now = store.utcnow()
        for event in schedule.events:
            nxt = event.next_run(now, tz)
            print(f"{event.expression:<18} next {nxt:%Y-%m-%d %H:%M %Z}  {event.name}" if nxt
                  else f"{event.expression:<18} never              {event.name}")
        return
    _configure_logging()
    scheduler = Scheduler(schedule)
    if action == "run":
        results = scheduler.run_due()
        scheduler.wait()
        for r in results:
            print(f"{r.minute:%H:%M} {r.status:<10} {r.name}" + (f"  {r.error}" if r.error else ""))
        if not results:
            print("No scheduled tasks are due.")
    elif action == "work":
        import signal
        for sig in ("SIGINT", "SIGTERM", "SIGBREAK"):
            if hasattr(signal, sig):
                signal.signal(getattr(signal, sig), scheduler.stop)
        scheduler.work()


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
    p_make.add_argument("--scope", choices=("central", "tenant", "parent"), default="central")
    p_make.add_argument("--tenant-id", type=int)
    p_make.add_argument("--bootstrap", action="store_true")
    p_make.set_defaults(func=cmd_makemigration)

    p_seed = sub.add_parser("seed", help="create the owner company and its admin user")
    p_seed.set_defaults(func=cmd_seed)

    p_settings = sub.add_parser("settings", help="manage application settings")
    settings_sub = p_settings.add_subparsers(dest="settings_command", required=True)
    p_settings_init = settings_sub.add_parser("init", help="insert any missing default settings")
    p_settings_init.set_defaults(func=cmd_settings_init)

    p_backfill = sub.add_parser("backfill", help="provision tenant databases and repair defaults")
    p_backfill.add_argument("company", nargs="?")
    p_backfill.set_defaults(func=cmd_backfill)

    p_queue = sub.add_parser("queue", help="run and manage the job queue")
    queue_sub = p_queue.add_subparsers(dest="queue_command", required=True)
    p_work = queue_sub.add_parser("work", help="process jobs until stopped")
    p_work.add_argument("--queue", help="comma-separated queue names, in priority order")
    p_work.add_argument("--sleep", type=float, help="seconds to wait when the queue is empty")
    p_work.add_argument("--max-jobs", type=int, default=0, help="exit after N jobs")
    p_work.add_argument("--max-time", type=float, default=0, help="exit after N seconds")
    p_work.add_argument("--stop-when-empty", action="store_true")
    queue_sub.add_parser("restart", help="tell workers to exit after their current job")
    queue_sub.add_parser("failed", help="list failed jobs")
    p_retry = queue_sub.add_parser("retry", help="re-queue a failed job (uuid) or 'all'")
    p_retry.add_argument("id")
    p_forget = queue_sub.add_parser("forget", help="delete a failed job (uuid) or 'all'")
    p_forget.add_argument("id")
    p_size = queue_sub.add_parser("size", help="show pending jobs per queue")
    p_size.add_argument("--queue")
    p_queue.set_defaults(func=cmd_queue)

    p_schedule = sub.add_parser("schedule", help="run scheduled tasks")
    schedule_sub = p_schedule.add_subparsers(dest="schedule_command", required=True)
    schedule_sub.add_parser("run", help="run what is due now (call this every minute from cron)")
    schedule_sub.add_parser("work", help="long-running scheduler loop")
    schedule_sub.add_parser("list", help="show tasks and their next run")
    p_schedule.set_defaults(func=cmd_schedule)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
