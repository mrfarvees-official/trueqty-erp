"""Executes due tasks exactly once across any number of scheduler processes."""
from __future__ import annotations

import logging
import os
import socket
import threading
import time
import traceback
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable

from sqlalchemy import insert, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from erp.queue import config, store
from erp.queue.dispatcher import dispatch
from erp.queue.tables import job_meta, scheduled_task_runs as runs

from . import locks
from .schedule import Event, Schedule

log = logging.getLogger("erp.scheduler")
LAST_TICK_KEY = "scheduler_last_tick"
_TICK_FORMAT = "%Y-%m-%dT%H:%M"


@dataclass
class Result:
    name: str
    minute: datetime
    status: str  # dispatched | finished | failed | skipped | already-claimed
    error: str | None = None


def floor_minute(dt: datetime) -> datetime:
    return dt.astimezone(timezone.utc).replace(second=0, microsecond=0)


class Scheduler:
    def __init__(self, schedule: Schedule, *, engine: Engine | None = None,
                 sleeper: Callable[[float], None] | None = None) -> None:
        schedule.validate()
        self.schedule = schedule
        self.engine = engine or store.default_engine()
        self.tz = config.scheduler_timezone()
        self.name = f"{socket.gethostname()}:{os.getpid()}"
        self._stop = threading.Event()
        self._sleep = sleeper or self._stop.wait
        self._threads: list[threading.Thread] = []

    # -- lifecycle ----------------------------------------------------------
    def stop(self, *_args) -> None:
        self._stop.set()

    # -- one minute ---------------------------------------------------------
    def run_minute(self, minute: datetime) -> list[Result]:
        minute = floor_minute(minute)
        results: list[Result] = []
        for event in self.schedule.due(minute, self.tz):
            try:
                result = self._execute(event, minute)
            except Exception as exc:  # one broken task must never stop the others
                log.exception("scheduler could not run %s", event.name)
                result = Result(event.name, minute, "failed", f"{type(exc).__name__}: {exc}")
            if result is not None:
                results.append(result)
        return results

    def _claim(self, event: Event, minute: datetime) -> bool:
        try:
            with self.engine.begin() as conn:
                conn.execute(insert(runs).values(
                    name=event.name, scheduled_for=minute, claimed_by=self.name, status="running",
                ))
            return True
        except IntegrityError:
            return False

    def _finish(self, event: Event, minute: datetime, status: str, error: str | None = None) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                update(runs).where(runs.c.name == event.name, runs.c.scheduled_for == minute)
                .values(status=status, error=error, finished_at=store.utcnow())
            )

    def _execute(self, event: Event, minute: datetime) -> Result | None:
        if not self._claim(event, minute):
            return None  # another scheduler process owns this (task, minute)
        lock = None
        if event.overlap_ttl:
            if not locks.acquire(self.engine, event.name, self.name, event.overlap_ttl):
                self._finish(event, minute, "skipped", "previous run still in progress")
                log.info("skipping %s: previous run still in progress", event.name)
                return Result(event.name, minute, "skipped", "previous run still in progress")
            lock = {"name": event.name, "owner": self.name}

        if event.job is not None:
            try:
                dispatch(event.job, queue=event.queue, engine=self.engine,
                         meta={"lock": lock} if lock else None)
            except Exception:
                if lock:
                    locks.release(self.engine, **lock)
                raise
            # With a lock the queue worker releases it once the job completes.
            self._finish(event, minute, "dispatched")
            return Result(event.name, minute, "dispatched")

        if event.background:
            thread = threading.Thread(
                target=self._run_callable, args=(event, minute, lock), daemon=False,
                name=f"sched:{event.name[:40]}",
            )
            self._threads = [t for t in self._threads if t.is_alive()] + [thread]
            thread.start()
            return Result(event.name, minute, "dispatched")
        return self._run_callable(event, minute, lock)

    def _run_callable(self, event: Event, minute: datetime, lock: dict | None) -> Result:
        try:
            event.run()
        except Exception as exc:
            log.exception("scheduled task %s failed", event.name)
            error = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
            self._finish(event, minute, "failed", error)
            return Result(event.name, minute, "failed", f"{type(exc).__name__}: {exc}")
        else:
            self._finish(event, minute, "finished")
            return Result(event.name, minute, "finished")
        finally:
            if lock:
                locks.release(self.engine, **lock)

    def wait(self) -> None:
        for thread in list(self._threads):
            thread.join()

    # -- ticking ------------------------------------------------------------
    def _last_tick(self) -> datetime | None:
        with self.engine.connect() as conn:
            value = conn.execute(select(job_meta.c.value).where(job_meta.c.key == LAST_TICK_KEY)).scalar()
        if not value:
            return None
        return datetime.strptime(value, _TICK_FORMAT).replace(tzinfo=timezone.utc)

    def _save_tick(self, minute: datetime) -> None:
        value = minute.strftime(_TICK_FORMAT)  # sorts lexicographically == chronologically
        with self.engine.begin() as conn:
            updated = conn.execute(
                update(job_meta).where(job_meta.c.key == LAST_TICK_KEY, job_meta.c.value < value)
                .values(value=value)
            ).rowcount
            if not updated:
                try:
                    conn.execute(insert(job_meta).values(key=LAST_TICK_KEY, value=value))
                except IntegrityError:
                    pass  # row exists with a newer/equal value

    def run_due(self, now: datetime | None = None) -> list[Result]:
        """Run everything due up to ``now``, replaying minutes missed after a stall.

        Replay is bounded by SCHEDULER_CATCHUP_MINUTES and safe to repeat: every
        (task, minute) is claimed once. Use this from ``erp schedule run`` (cron/Task
        Scheduler every minute) or via :meth:`work`.
        """
        current = floor_minute(now or store.utcnow())
        last = self._last_tick()
        catchup = config.scheduler_catchup_minutes()
        start = current if last is None else max(last + timedelta(minutes=1), current - timedelta(minutes=catchup))
        results: list[Result] = []
        minute = start
        while minute <= current:
            results.extend(self.run_minute(minute))
            self._save_tick(minute)
            minute += timedelta(minutes=1)
        return results

    def work(self, *, max_minutes: int = 0) -> None:
        """Long-running loop: tick at the top of every minute until stopped."""
        log.info("scheduler %s started with %d task(s)", self.name, len(self.schedule.events))
        ticks = 0
        while not self._stop.is_set():
            try:
                for result in self.run_due():
                    log.info("%s -> %s", result.name, result.status)
            except Exception:
                log.exception("scheduler tick failed; retrying next minute")
            ticks += 1
            if max_minutes and ticks >= max_minutes:
                break
            wait = 60 - (time.time() % 60) + 0.05
            self._sleep(wait)
        self.wait()
        log.info("scheduler %s stopped", self.name)
