"""The application's schedule.

Add tasks in ``register``. Other modules may contribute tasks too: list them in
``SCHEDULER_MODULES`` (comma separated); each must expose ``register(schedule)``.
"""
from __future__ import annotations

import importlib
import os
from datetime import timedelta

from erp.config import load_config
from erp.queue import store
from erp.queue.tables import scheduled_task_runs

from . import locks
from .schedule import Schedule

RUN_HISTORY_DAYS = 14


def prune_scheduler_state() -> None:
    """Housekeeping: drop old run history and expired locks."""
    from sqlalchemy import delete

    engine = store.default_engine()
    cutoff = store.utcnow() - timedelta(days=RUN_HISTORY_DAYS)
    with engine.begin() as conn:
        conn.execute(delete(scheduled_task_runs).where(scheduled_task_runs.c.started_at < cutoff))
    locks.purge_expired(engine)


def register(schedule: Schedule) -> None:
    schedule.call(prune_scheduler_state, name="scheduler:prune").daily_at("03:00")
    # schedule.job(MyJob()).every_five_minutes().without_overlapping()


def build_schedule() -> Schedule:
    load_config()
    schedule = Schedule()
    register(schedule)
    for module_name in filter(None, (m.strip() for m in os.environ.get("SCHEDULER_MODULES", "").split(","))):
        module = importlib.import_module(module_name)
        module.register(schedule)
    schedule.validate()
    return schedule
