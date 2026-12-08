"""Database operations behind the queue. Every state change is one atomic statement."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from .tables import failed_jobs, job_meta, jobs


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def aware(value: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; PostgreSQL returns aware ones."""
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def default_engine() -> Engine:
    from erp.db import make_engine
    return make_engine()


def push(
    engine: Engine, *, payload: str, queue: str, max_attempts: int,
    retry_after: int, available_at: datetime, connection=None,
) -> str:
    job_uuid = str(uuid.uuid4())
    stmt = insert(jobs).values(
        uuid=job_uuid, queue=queue, payload=payload, attempts=0,
        max_attempts=max_attempts, retry_after=retry_after, available_at=available_at,
    )
    if connection is not None:  # join the caller's transaction (outbox-style)
        connection.execute(stmt)
    else:
        with engine.begin() as conn:
            conn.execute(stmt)
    return job_uuid


def claim(engine: Engine, queue: str, worker: str, now: datetime | None = None):
    """Atomically reserve the next available job (``SKIP LOCKED`` on PostgreSQL)."""
    now = now or utcnow()
    next_id = (
        select(jobs.c.id)
        .where(jobs.c.queue == queue, jobs.c.reserved_at.is_(None), jobs.c.available_at <= now)
        .order_by(jobs.c.available_at, jobs.c.id)
        .limit(1)
        .with_for_update(skip_locked=True)
        .scalar_subquery()
    )
    # reserved_until depends on the claimed row's own retry_after, so it is set in
    # a second statement inside the same transaction (the row is still locked).
    stmt = (
        update(jobs)
        .where(jobs.c.id == next_id, jobs.c.reserved_at.is_(None))
        .values(
            reserved_at=now, reserved_by=worker, attempts=jobs.c.attempts + 1,
            reserved_until=now,
        )
        .returning(*jobs.c)
    )
    with engine.begin() as conn:
        row = conn.execute(stmt).first()
        if row is None:
            return None
        until = now + timedelta(seconds=row.retry_after)
        conn.execute(update(jobs).where(jobs.c.id == row.id).values(reserved_until=until))
        return row


def delete_job(engine: Engine, job_id: int) -> None:
    with engine.begin() as conn:
        conn.execute(delete(jobs).where(jobs.c.id == job_id))


def release(engine: Engine, job_id: int, delay_seconds: int, now: datetime | None = None) -> None:
    now = now or utcnow()
    with engine.begin() as conn:
        conn.execute(
            update(jobs).where(jobs.c.id == job_id).values(
                reserved_at=None, reserved_until=None, reserved_by=None,
                available_at=now + timedelta(seconds=delay_seconds),
            )
        )


def move_to_failed(engine: Engine, row: Any, job_name: str, exception: str) -> None:
    """Archive and delete in one transaction so a job is never lost or duplicated."""
    with engine.begin() as conn:
        deleted = conn.execute(delete(jobs).where(jobs.c.id == row.id)).rowcount
        if not deleted:
            return
        conn.execute(insert(failed_jobs).values(
            uuid=row.uuid, queue=row.queue, job_name=job_name[:255],
            payload=row.payload, exception=exception,
        ))


def expired_reservations(engine: Engine, now: datetime | None = None, limit: int = 50):
    now = now or utcnow()
    with engine.connect() as conn:
        return conn.execute(
            select(jobs).where(jobs.c.reserved_until.is_not(None), jobs.c.reserved_until <= now)
            .order_by(jobs.c.id).limit(limit)
        ).all()


def release_expired(engine: Engine, job_id: int, expected_reserved_at: datetime) -> bool:
    """Re-queue a lost job; the reserved_at guard avoids racing a worker that finished."""
    with engine.begin() as conn:
        return bool(conn.execute(
            update(jobs).where(jobs.c.id == job_id, jobs.c.reserved_at == expected_reserved_at)
            .values(reserved_at=None, reserved_until=None, reserved_by=None, available_at=utcnow())
        ).rowcount)


def fail_expired(engine: Engine, row: Any, job_name: str) -> bool:
    with engine.begin() as conn:
        deleted = conn.execute(
            delete(jobs).where(jobs.c.id == row.id, jobs.c.reserved_at == row.reserved_at)
        ).rowcount
        if not deleted:
            return False
        conn.execute(insert(failed_jobs).values(
            uuid=row.uuid, queue=row.queue, job_name=job_name[:255], payload=row.payload,
            exception=f"MaxAttemptsExceeded: job was reserved {row.attempts} time(s) and never completed",
        ))
        return True


# -- failed job management -------------------------------------------------
def list_failed(engine: Engine):
    with engine.connect() as conn:
        return conn.execute(select(failed_jobs).order_by(failed_jobs.c.id)).all()


def retry_failed(engine: Engine, ident: str) -> int:
    """Re-queue one failed job (by uuid) or ``all``. Returns how many were retried."""
    count = 0
    with engine.begin() as conn:
        query = select(failed_jobs).order_by(failed_jobs.c.id)
        if ident != "all":
            query = query.where(failed_jobs.c.uuid == ident)
        for row in conn.execute(query).all():
            meta = json.loads(row.payload).get("meta", {})
            conn.execute(delete(failed_jobs).where(failed_jobs.c.id == row.id))
            conn.execute(insert(jobs).values(
                uuid=row.uuid, queue=row.queue, payload=row.payload, attempts=0,
                max_attempts=meta.get("tries", 3), retry_after=meta.get("retry_after", 90), available_at=utcnow(),
            ))
            count += 1
    return count


def forget_failed(engine: Engine, ident: str) -> int:
    with engine.begin() as conn:
        stmt = delete(failed_jobs)
        if ident != "all":
            stmt = stmt.where(failed_jobs.c.uuid == ident)
        return conn.execute(stmt).rowcount


# -- restart signal ---------------------------------------------------------
def signal_restart(engine: Engine) -> None:
    value = str(utcnow().timestamp())
    with engine.begin() as conn:
        updated = conn.execute(
            update(job_meta).where(job_meta.c.key == "queue_restart").values(value=value)
        ).rowcount
        if not updated:
            try:
                conn.execute(insert(job_meta).values(key="queue_restart", value=value))
            except IntegrityError:  # concurrent first signal; either value works
                pass


def restart_signal(engine: Engine) -> float | None:
    with engine.connect() as conn:
        value = conn.execute(
            select(job_meta.c.value).where(job_meta.c.key == "queue_restart")
        ).scalar()
    return float(value) if value else None


def size(engine: Engine, queue: str) -> int:
    with engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(jobs).where(jobs.c.queue == queue)).scalar() or 0
