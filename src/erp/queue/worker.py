"""The queue worker (``erp queue work``)."""
from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import time
import traceback
from typing import Callable, Sequence

from sqlalchemy.engine import Engine

from . import config, store
from .job import JobError, decode

log = logging.getLogger("erp.queue")


class Worker:
    def __init__(
        self, queues: Sequence[str] | None = None, *, engine: Engine | None = None,
        sleep: float | None = None, max_jobs: int = 0, max_time: float = 0,
        stop_when_empty: bool = False, sleeper: Callable[[float], None] | None = None,
    ) -> None:
        self.queues = list(queues) if queues else [config.default_queue()]
        self.engine = engine or store.default_engine()
        self.sleep = config.worker_sleep() if sleep is None else sleep
        self.max_jobs = max_jobs
        self.max_time = max_time
        self.stop_when_empty = stop_when_empty
        self.name = f"{socket.gethostname()}:{os.getpid()}:{id(self) & 0xFFFF:x}"
        self.processed = 0
        self._stop = threading.Event()
        self._started = store.utcnow().timestamp()
        self._started_mono = time.monotonic()
        self._sleep = sleeper or self._stop.wait

    # -- lifecycle ----------------------------------------------------------
    def stop(self, *_args) -> None:
        """Finish the current job, then exit."""
        self._stop.set()

    def install_signal_handlers(self) -> None:
        for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
            sig = getattr(signal, name, None)
            if sig is not None:
                try:
                    signal.signal(sig, self.stop)
                except ValueError:  # not in the main thread
                    pass

    def _should_quit(self) -> str | None:
        if self._stop.is_set():
            return "stop requested"
        if self.max_jobs and self.processed >= self.max_jobs:
            return "max jobs reached"
        if self.max_time and time.monotonic() - self._started_mono >= self.max_time:
            return "max time reached"
        restart = store.restart_signal(self.engine)
        if restart is not None and restart > self._started:
            return "restart signalled"  # new code was deployed; supervisor restarts us
        return None

    def run(self) -> int:
        log.info("worker %s listening on %s", self.name, ",".join(self.queues))
        while True:
            reason = self._should_quit()
            if reason:
                log.info("worker %s exiting: %s", self.name, reason)
                return self.processed
            try:
                self.recover_lost_jobs()
                ran = self.run_next_job()
            except Exception:  # database outage etc.: back off, never die
                log.exception("worker loop error; retrying")
                self._sleep(self.sleep)
                continue
            if ran:
                continue
            if self.stop_when_empty:
                return self.processed
            self._sleep(self.sleep)

    # -- one iteration ------------------------------------------------------
    def recover_lost_jobs(self) -> None:
        """Re-queue (or fail) jobs whose worker died mid-run."""
        for row in store.expired_reservations(self.engine):
            name = "unknown"
            try:
                name = json_name(row.payload)
            except Exception:
                pass
            if row.attempts >= row.max_attempts:
                if store.fail_expired(self.engine, row, name):
                    log.error("job %s (%s) failed: max attempts exceeded", row.uuid, name)
                    self._release_lock(row.payload)
            elif store.release_expired(self.engine, row.id, row.reserved_at):
                log.warning("job %s (%s) was lost; re-queued", row.uuid, name)

    def run_next_job(self) -> bool:
        for queue in self.queues:
            row = store.claim(self.engine, queue, self.name)
            if row is not None:
                self.process(row)
                self.processed += 1
                return True
        return False

    def process(self, row) -> None:
        name, job = "unknown", None
        try:
            job, _meta = decode(row.payload)
            name = job.job_name
            log.info("processing %s [%s] attempt %s/%s", name, row.uuid, row.attempts, row.max_attempts)
            job.handle()
        except JobError as exc:  # unknown class / bad payload can never succeed
            self._fail(row, name, exc, job)
        except Exception as exc:
            if row.attempts >= row.max_attempts:
                self._fail(row, name, exc, job)
            else:
                delay = job.backoff_seconds(row.attempts) if job is not None else 0
                log.warning("%s [%s] failed (%s); retry in %ss", name, row.uuid, exc, delay)
                store.release(self.engine, row.id, delay)
        else:
            store.delete_job(self.engine, row.id)
            self._release_lock(row.payload)
            log.info("processed %s [%s]", name, row.uuid)

    def _fail(self, row, name: str, exc: BaseException, job) -> None:
        trace = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        store.move_to_failed(self.engine, row, name, trace)
        log.error("%s [%s] failed permanently: %s", name, row.uuid, exc)
        if job is not None:
            try:
                job.failed(exc)
            except Exception:
                log.exception("%s.failed() raised", name)
        self._release_lock(row.payload)

    def _release_lock(self, payload: str) -> None:
        """Release a scheduler ``without_overlapping`` lock carried by the job."""
        try:
            import json
            lock = json.loads(payload).get("meta", {}).get("lock")
        except Exception:
            return
        if lock:
            from erp.scheduling import locks
            locks.release(self.engine, lock["name"], lock["owner"])


def json_name(payload: str) -> str:
    import json
    return json.loads(payload)["job"]
