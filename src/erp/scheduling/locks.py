"""Expiring database mutexes (used by ``without_overlapping``).

A lock is one row; the primary key makes acquisition atomic on every database.
Locks expire so a crashed process can never block a task forever.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import delete, insert, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from erp.queue.store import utcnow
from erp.queue.tables import scheduler_locks as locks


def acquire(engine: Engine, name: str, owner: str, ttl_seconds: int, now: datetime | None = None) -> bool:
    now = now or utcnow()
    expires = now + timedelta(seconds=ttl_seconds)
    with engine.begin() as conn:
        # Take over an expired lock atomically (only one caller can match the row).
        if conn.execute(
            update(locks).where(locks.c.name == name, locks.c.expires_at <= now)
            .values(owner=owner, expires_at=expires)
        ).rowcount:
            return True
    try:
        with engine.begin() as conn:
            conn.execute(insert(locks).values(name=name, owner=owner, expires_at=expires))
        return True
    except IntegrityError:
        return False


def release(engine: Engine, name: str, owner: str) -> None:
    with engine.begin() as conn:
        conn.execute(delete(locks).where(locks.c.name == name, locks.c.owner == owner))


def purge_expired(engine: Engine, now: datetime | None = None) -> int:
    with engine.begin() as conn:
        return conn.execute(delete(locks).where(locks.c.expires_at <= (now or utcnow()))).rowcount
