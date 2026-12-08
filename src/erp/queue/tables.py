"""Control-plane tables for the queue and scheduler.

Declared as Core tables on ``Base.metadata`` so ``erp makemigration`` knows about
them. The SQL lives in ``migrations/0009_queue_and_scheduler.sql``.
"""
from sqlalchemy import (
    BigInteger, Column, DateTime, Identity, Index, Integer, String, Table, Text,
    UniqueConstraint, func,
)

from erp.models.base import Base

_ID = BigInteger().with_variant(Integer(), "sqlite")  # SQLite only autoincrements INTEGER keys
_TS = DateTime(timezone=True)


def _pk() -> Column:
    return Column("id", _ID, Identity(), primary_key=True)


jobs = Table(
    "jobs", Base.metadata,
    _pk(),
    Column("uuid", String(36), nullable=False),
    Column("queue", String(100), nullable=False),
    Column("payload", Text, nullable=False),
    Column("attempts", Integer, nullable=False, server_default="0"),
    Column("max_attempts", Integer, nullable=False, server_default="1"),
    Column("retry_after", Integer, nullable=False, server_default="90"),
    Column("available_at", _TS, nullable=False),
    Column("reserved_at", _TS),
    Column("reserved_until", _TS),
    Column("reserved_by", String(120)),
    Column("created_at", _TS, nullable=False, server_default=func.now()),
    UniqueConstraint("uuid", name="uq_jobs_uuid"),
    Index("ix_jobs_queue_available_at", "queue", "available_at"),
    Index("ix_jobs_reserved_until", "reserved_until"),
)

failed_jobs = Table(
    "failed_jobs", Base.metadata,
    _pk(),
    Column("uuid", String(36), nullable=False),
    Column("queue", String(100), nullable=False),
    Column("job_name", String(255), nullable=False),
    Column("payload", Text, nullable=False),
    Column("exception", Text, nullable=False),
    Column("failed_at", _TS, nullable=False, server_default=func.now()),
    UniqueConstraint("uuid", name="uq_failed_jobs_uuid"),
)

# Small key/value store (e.g. the ``erp queue restart`` signal).
job_meta = Table(
    "job_meta", Base.metadata,
    Column("key", String(100), primary_key=True),
    Column("value", String(255), nullable=False),
)

# One row per (task, minute) -- the unique key makes multi-server scheduling safe.
scheduled_task_runs = Table(
    "scheduled_task_runs", Base.metadata,
    _pk(),
    Column("name", String(255), nullable=False),
    Column("scheduled_for", _TS, nullable=False),
    Column("claimed_by", String(120), nullable=False),
    Column("status", String(20), nullable=False, server_default="running"),
    Column("error", Text),
    Column("started_at", _TS, nullable=False, server_default=func.now()),
    Column("finished_at", _TS),
    UniqueConstraint("name", "scheduled_for", name="uq_scheduled_task_runs_name"),
    Index("ix_scheduled_task_runs_started_at", "started_at"),
)

# Expiring mutexes backing ``without_overlapping``.
scheduler_locks = Table(
    "scheduler_locks", Base.metadata,
    Column("name", String(255), primary_key=True),
    Column("owner", String(120), nullable=False),
    Column("expires_at", _TS, nullable=False),
)

ALL_TABLES = [jobs, failed_jobs, job_meta, scheduled_task_runs, scheduler_locks]
