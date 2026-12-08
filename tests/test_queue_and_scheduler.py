from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select, update

from erp.queue import Job, Worker, dispatch, store
from erp.queue.tables import ALL_TABLES, failed_jobs, jobs, scheduled_task_runs
from erp.models import Base
from erp.scheduling import CronExpression, Schedule, Scheduler, locks

UTC = timezone.utc
CALLS: list = []


@pytest.fixture()
def engine():
    eng = create_engine("sqlite://", poolclass=__import__("sqlalchemy.pool", fromlist=["StaticPool"]).StaticPool,
                        connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng, tables=ALL_TABLES)
    CALLS.clear()
    return eng


class Ok(Job):
    queue = "default"

    def __init__(self, n=0):
        self.n = n

    def handle(self):
        CALLS.append(self.n)


class Boom(Job):
    tries = 2
    backoff = (0,)
    failed_with = []

    def __init__(self):
        pass

    def handle(self):
        raise ValueError("nope")

    def failed(self, exception):
        Boom.failed_with.append(str(exception))


def worker(engine, **kw):
    return Worker(["default"], engine=engine, sleep=0, stop_when_empty=True, **kw)


# -- queue ---------------------------------------------------------------
def test_dispatch_and_process(engine):
    dispatch(Ok(1), engine=engine)
    dispatch(Ok(2), engine=engine)
    assert worker(engine).run() == 2
    assert CALLS == [1, 2]
    assert store.size(engine, "default") == 0


def test_delayed_job_waits(engine):
    dispatch(Ok(1), engine=engine, delay=timedelta(minutes=5))
    assert worker(engine).run() == 0 and CALLS == []


def test_retry_then_fail_permanently(engine):
    Boom.failed_with.clear()
    dispatch(Boom(), engine=engine)
    worker(engine).run()
    assert store.size(engine, "default") == 0
    with engine.connect() as conn:
        rows = conn.execute(select(failed_jobs)).all()
    assert len(rows) == 1 and "ValueError" in rows[0].exception
    assert Boom.failed_with == ["nope"]
    assert store.retry_failed(engine, "all") == 1 and store.size(engine, "default") == 1


def test_lost_job_is_requeued(engine):
    dispatch(Ok(7), engine=engine)
    claimed = store.claim(engine, "default", "dead-worker")
    assert claimed is not None and store.claim(engine, "default", "w2") is None
    with engine.begin() as conn:  # worker died: reservation expires
        conn.execute(update(jobs).values(reserved_until=store.utcnow() - timedelta(seconds=1)))
    worker(engine).run()
    assert CALLS == [7]


def test_unknown_job_goes_to_failed(engine):
    store.push(engine, payload='{"v":1,"job":"nope:Missing","data":{},"meta":{}}', queue="default",
               max_attempts=3, retry_after=90, available_at=store.utcnow())
    worker(engine).run()
    assert len(store.list_failed(engine)) == 1


# -- cron ----------------------------------------------------------------
def test_cron_expressions():
    e = CronExpression("*/15 9-17 * * mon-fri")
    assert e.matches(datetime(2026, 12, 7, 9, 30))        # Monday
    assert not e.matches(datetime(2026, 12, 6, 9, 30))    # Sunday
    assert e.next_after(datetime(2026, 12, 7, 17, 45)) == datetime(2026, 12, 8, 9, 0)
    assert CronExpression("@monthly").next_after(datetime(2026, 12, 7)) == datetime(2027, 1, 1)
    with pytest.raises(ValueError):
        CronExpression("61 * * * *")


# -- fluent schedule -----------------------------------------------------
def due(event, *dt):
    return event.is_due(datetime(*dt, tzinfo=UTC), UTC)


def test_frequencies():
    s = Schedule()
    assert due(s.call(lambda: 0, name="a").every_five_minutes(), 2026, 12, 7, 10, 10)
    assert not due(s.call(lambda: 0, name="b").every_five_minutes(), 2026, 12, 7, 10, 11)
    assert due(s.call(lambda: 0, name="c").daily_at("13:30"), 2026, 12, 7, 13, 30)
    weekly = s.call(lambda: 0, name="d").weekly_on("mon", "08:00")
    assert due(weekly, 2026, 12, 7, 8, 0) and not due(weekly, 2026, 12, 8, 8, 0)
    monthly = s.call(lambda: 0, name="e").monthly_on(15, "02:00").weekdays()  # AND, not OR
    assert due(monthly, 2026, 12, 15, 2, 0)           # Tuesday
    assert not due(monthly, 2026, 11, 15, 2, 0)       # Sunday
    assert not due(monthly, 2026, 12, 14, 2, 0)       # weekday, but not the 15th
    last = s.call(lambda: 0, name="f").last_day_of_month("23:00")
    assert due(last, 2026, 12, 31, 23, 0) and not due(last, 2026, 12, 30, 23, 0)
    assert due(s.call(lambda: 0, name="g").quarterly(), 2026, 10, 1, 0, 0)
    assert not due(s.call(lambda: 0, name="h").quarterly(), 2026, 11, 1, 0, 0)


def test_between_when_timezone():
    s = Schedule()
    window = s.call(lambda: 0, name="w").every_minute().between("22:00", "06:00")
    assert due(window, 2026, 12, 7, 23, 0) and due(window, 2026, 12, 7, 5, 59) and not due(window, 2026, 12, 7, 12, 0)
    assert not due(s.call(lambda: 0, name="x").every_minute().when(lambda: False), 2026, 12, 7, 1, 1)
    assert not due(s.call(lambda: 0, name="y").every_minute().skip(lambda: True), 2026, 12, 7, 1, 1)
    colombo = s.call(lambda: 0, name="z").daily_at("08:00").timezone("Asia/Colombo")  # UTC+5:30
    assert due(colombo, 2026, 12, 7, 2, 30)


def test_duplicate_names_rejected():
    s = Schedule()
    s.call(lambda: 0, name="same").hourly()
    s.call(lambda: 0, name="same").daily()
    with pytest.raises(ValueError):
        s.validate()


# -- runner --------------------------------------------------------------
MIN = datetime(2026, 12, 7, 10, 0, tzinfo=UTC)


def test_job_task_dispatches_once_even_with_two_schedulers(engine):
    s = Schedule()
    s.job(Ok(5), name="ok").every_minute()
    a, b = Scheduler(s, engine=engine), Scheduler(s, engine=engine)
    a.name, b.name = "a", "b"
    assert [r.status for r in a.run_minute(MIN)] == ["dispatched"]
    assert b.run_minute(MIN) == []                       # already claimed by "a"
    assert store.size(engine, "default") == 1
    assert [r.status for r in a.run_minute(MIN + timedelta(minutes=1))] == ["dispatched"]


def test_callable_failure_is_recorded_and_isolated(engine):
    s = Schedule()
    s.call(lambda: 1 / 0, name="bad").every_minute()
    s.call(lambda: CALLS.append("good"), name="good").every_minute()
    results = {r.name: r for r in Scheduler(s, engine=engine).run_minute(MIN)}
    assert results["bad"].status == "failed" and results["good"].status == "finished"
    assert CALLS == ["good"]
    with engine.connect() as conn:
        row = conn.execute(select(scheduled_task_runs).where(scheduled_task_runs.c.name == "bad")).one()
    assert row.status == "failed" and "ZeroDivisionError" in row.error


def test_without_overlapping_skips_then_job_lock_released_by_worker(engine):
    s = Schedule()
    s.job(Ok(1), name="locked").every_minute().without_overlapping()
    sched = Scheduler(s, engine=engine)
    assert sched.run_minute(MIN)[0].status == "dispatched"
    assert sched.run_minute(MIN + timedelta(minutes=1))[0].status == "skipped"  # job still queued
    worker(engine).run()                                                          # completes -> unlock
    assert sched.run_minute(MIN + timedelta(minutes=2))[0].status == "dispatched"


def test_expired_lock_can_be_taken_over(engine):
    assert locks.acquire(engine, "x", "one", 60)
    assert not locks.acquire(engine, "x", "two", 60)
    assert locks.acquire(engine, "x", "two", 60, now=store.utcnow() + timedelta(seconds=61))


def test_catch_up_replays_missed_minutes_once(engine, monkeypatch):
    monkeypatch.setenv("SCHEDULER_CATCHUP_MINUTES", "5")
    s = Schedule()
    s.call(lambda: CALLS.append(1), name="tick").every_minute()
    sched = Scheduler(s, engine=engine)
    sched.run_due(MIN)
    assert len(CALLS) == 1                                  # first ever run: just this minute
    sched.run_due(MIN + timedelta(minutes=3))               # scheduler was down for 2 minutes
    assert len(CALLS) == 4
    sched.run_due(MIN + timedelta(minutes=3))               # repeat is a no-op
    assert len(CALLS) == 4
    sched.run_due(MIN + timedelta(minutes=60))              # long outage: bounded replay
    assert len(CALLS) == 4 + 6
