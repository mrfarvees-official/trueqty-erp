"""Push jobs onto the queue (Laravel's ``dispatch``)."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.engine import Connection, Engine

from . import config, store
from .job import Job, encode


def _available_at(delay: "float | int | timedelta | datetime | None") -> datetime:
    now = store.utcnow()
    if delay is None:
        return now
    if isinstance(delay, datetime):
        return store.aware(delay) or now
    if isinstance(delay, timedelta):
        return now + delay
    return now + timedelta(seconds=float(delay))


def dispatch(
    job: Job, *, queue: str | None = None,
    delay: "float | int | timedelta | datetime | None" = None,
    engine: Engine | None = None, connection: Connection | None = None,
    meta: dict[str, Any] | None = None,
) -> str:
    """Queue ``job`` and return its uuid.

    Pass ``connection`` to enlist the push in your own transaction: the job only
    becomes visible if that transaction commits (no phantom jobs, none lost).
    """
    tries = max(1, int(job.tries))
    retry_after = int(job.retry_after or config.retry_after())
    full_meta = {"tries": tries, "retry_after": retry_after, **(meta or {})}
    engine = engine or (connection.engine if connection is not None else store.default_engine())
    return store.push(
        engine,
        payload=encode(job, meta=full_meta),
        queue=queue or job.queue or config.default_queue(),
        max_attempts=tries,
        retry_after=retry_after,
        available_at=_available_at(delay),
        connection=connection,
    )
