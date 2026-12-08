"""Fluent task definitions (Laravel's ``$schedule->job(...)->dailyAt('13:00')``).

    schedule = Schedule()
    schedule.job(SendReminders()).every_five_minutes().without_overlapping()
    schedule.call(rebuild_cache, name="cache").hourly()
    schedule.job(MonthEnd()).monthly_on(1, "02:00").timezone("Asia/Colombo")
    schedule.command(["erp", "backfill"]).weekly_on("sun", "03:00")

Resolution is one minute. Day-of-week helpers (``weekdays``, ``mondays``,
``weekly_on`` ...) are *filters* combined with AND, so ``monthly_on(15).weekdays()``
means "the 15th, if it is a weekday" -- not cron's OR rule.
"""
from __future__ import annotations

import subprocess
from datetime import datetime, timedelta, tzinfo
from typing import Any, Callable, Iterable

from .cron import CronError, CronExpression

_DAYS = {"sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6}
SUNDAY, MONDAY, TUESDAY, WEDNESDAY, THURSDAY, FRIDAY, SATURDAY = range(7)


def _day(value: "int | str") -> int:
    if isinstance(value, str):
        key = value.strip().lower()[:3]
        if key not in _DAYS:
            raise ValueError(f"unknown weekday {value!r}")
        return _DAYS[key]
    if not 0 <= value <= 7:
        raise ValueError(f"weekday {value!r} must be 0-6 (0 = Sunday)")
    return value % 7


def _hm(value: str) -> tuple[int, int]:
    try:
        hour, _, minute = value.strip().partition(":")
        h, m = int(hour), int(minute or 0)
    except ValueError:
        raise ValueError(f"time {value!r} must look like 'HH:MM'") from None
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError(f"time {value!r} is out of range")
    return h, m


class Event:
    """One scheduled task plus its frequency and constraints."""

    def __init__(self, runner: "Callable[[], Any] | None" = None, *, job: Any = None,
                 name: str | None = None, default_name: str = "task") -> None:
        self.job = job            # a queue Job -> dispatched to the queue
        self.runner = runner      # a callable -> run by the scheduler process
        self._name = name
        self._default_name = default_name
        self._fields = ["*"] * 5  # minute hour day-of-month month day-of-week
        self._weekdays: frozenset[int] | None = None
        self._tz: "tzinfo | str | None" = None
        self._filters: list[Callable[[], bool]] = []
        self._rejects: list[Callable[[], bool]] = []
        self._window: tuple[tuple[int, int], tuple[int, int]] | None = None
        self._last_day_only = False
        self.overlap_ttl: int | None = None
        self.background = False
        self.queue: str | None = None
        self.description_text = ""
        self._cron: CronExpression | None = CronExpression("* * * * *")

    # -- identity -----------------------------------------------------------
    @property
    def expression(self) -> str:
        return " ".join(self._fields)

    @property
    def cron_expression(self) -> CronExpression:
        if self._cron is None or self._cron.expression != self.expression:
            self._cron = CronExpression(self.expression)
        return self._cron

    @property
    def name(self) -> str:
        if self._name:
            return self._name
        suffix = self.expression
        if self._weekdays is not None:
            suffix += " dow=" + ",".join(map(str, sorted(self._weekdays)))
        return f"{self._default_name} [{suffix}]"[:255]

    def named(self, name: str) -> "Event":
        """Stable identity for claims/locks. Set it if you may edit the frequency."""
        self._name = name[:255]
        return self

    def describe(self, text: str) -> "Event":
        self.description_text = text
        return self

    # -- frequency ----------------------------------------------------------
    def cron(self, expression: str) -> "Event":
        expr = CronExpression(expression)  # validates
        self._fields = expr.expression.split()
        return self

    def _set(self, minute="*", hour="*", dom="*", month="*") -> "Event":
        self._fields = [str(minute), str(hour), str(dom), str(month), "*"]
        return self

    def every_minute(self): return self._set()
    def every_two_minutes(self): return self.every_n_minutes(2)
    def every_three_minutes(self): return self.every_n_minutes(3)
    def every_five_minutes(self): return self.every_n_minutes(5)
    def every_ten_minutes(self): return self.every_n_minutes(10)
    def every_fifteen_minutes(self): return self.every_n_minutes(15)
    def every_thirty_minutes(self): return self.every_n_minutes(30)

    def every_n_minutes(self, n: int) -> "Event":
        if not 1 <= n <= 59:
            raise ValueError("minutes interval must be 1-59")
        return self._set(minute=f"*/{n}")

    def hourly(self): return self.hourly_at(0)

    def hourly_at(self, minute: int) -> "Event":
        return self._set(minute=minute)

    def every_n_hours(self, n: int, minute: int = 0) -> "Event":
        if not 1 <= n <= 23:
            raise ValueError("hours interval must be 1-23")
        return self._set(minute=minute, hour=f"*/{n}")

    def daily(self): return self._set(0, 0)

    def at(self, time: str) -> "Event":
        h, m = _hm(time)
        self._fields[0], self._fields[1] = str(m), str(h)
        return self

    def daily_at(self, time: str) -> "Event":
        return self.daily().at(time)

    def twice_daily(self, first: int = 1, second: int = 13) -> "Event":
        return self._set(0, f"{first},{second}")

    def weekly(self) -> "Event":
        return self.daily().days(SUNDAY)

    def weekly_on(self, day: "int | str", time: str = "0:00") -> "Event":
        return self.daily_at(time).days(day)

    def monthly(self) -> "Event":
        return self._set(0, 0, 1)

    def monthly_on(self, day: int = 1, time: str = "0:00") -> "Event":
        self._set(0, 0, day)
        return self.at(time)

    def twice_monthly(self, first: int = 1, second: int = 16, time: str = "0:00") -> "Event":
        self._set(0, 0, f"{first},{second}")
        return self.at(time)

    def last_day_of_month(self, time: str = "0:00") -> "Event":
        self._set(0, 0, "28-31")
        self._last_day_only = True
        return self.at(time)

    def quarterly(self) -> "Event":
        return self._set(0, 0, 1, "1,4,7,10")

    def yearly(self) -> "Event":
        return self._set(0, 0, 1, 1)

    # -- day filters --------------------------------------------------------
    def days(self, *days: "int | str | Iterable[int | str]") -> "Event":
        flat: list[Any] = []
        for d in days:
            flat.extend(d if isinstance(d, (list, tuple, set, frozenset)) else [d])
        self._weekdays = frozenset(_day(d) for d in flat)
        return self

    def weekdays(self): return self.days(1, 2, 3, 4, 5)
    def weekends(self): return self.days(0, 6)
    def sundays(self): return self.days(SUNDAY)
    def mondays(self): return self.days(MONDAY)
    def tuesdays(self): return self.days(TUESDAY)
    def wednesdays(self): return self.days(WEDNESDAY)
    def thursdays(self): return self.days(THURSDAY)
    def fridays(self): return self.days(FRIDAY)
    def saturdays(self): return self.days(SATURDAY)

    # -- constraints --------------------------------------------------------
    def timezone(self, tz: "tzinfo | str") -> "Event":
        self._tz = tz
        return self

    def between(self, start: str, end: str) -> "Event":
        """Only inside a daily window (may wrap midnight, e.g. 22:00-06:00)."""
        self._window = (_hm(start), _hm(end))
        return self

    def when(self, predicate: Callable[[], bool]) -> "Event":
        self._filters.append(predicate)
        return self

    def skip(self, predicate: Callable[[], bool]) -> "Event":
        self._rejects.append(predicate)
        return self

    def without_overlapping(self, expires_after_minutes: int = 24 * 60) -> "Event":
        """Skip a run while the previous one is still going (lock expires as a safety net)."""
        self.overlap_ttl = max(1, int(expires_after_minutes)) * 60
        return self

    def run_in_background(self) -> "Event":
        """Run a ``call``/``command`` task in a thread so it cannot delay other tasks."""
        self.background = True
        return self

    def on_queue(self, queue: str) -> "Event":
        self.queue = queue
        return self

    # -- evaluation ---------------------------------------------------------
    def effective_tz(self, default: tzinfo) -> tzinfo:
        if self._tz is None:
            return default
        if isinstance(self._tz, str):
            from zoneinfo import ZoneInfo
            return ZoneInfo(self._tz)
        return self._tz

    def is_due(self, now: datetime, default_tz: tzinfo) -> bool:
        local = now.astimezone(self.effective_tz(default_tz))
        if not self.cron_expression.matches(local):
            return False
        if self._weekdays is not None and (local.weekday() + 1) % 7 not in self._weekdays:
            return False
        if self._last_day_only and (local + timedelta(days=1)).month == local.month:
            return False
        if self._window is not None:
            cur, (s, e) = (local.hour, local.minute), self._window
            inside = s <= cur <= e if s <= e else (cur >= s or cur <= e)
            if not inside:
                return False
        if any(not f() for f in self._filters) or any(r() for r in self._rejects):
            return False
        return True

    def next_run(self, now: datetime, default_tz: tzinfo, limit_days: int = 400) -> datetime | None:
        """Next minute at which :meth:`is_due` (ignoring when/skip callbacks) is true."""
        t = now.astimezone(self.effective_tz(default_tz))
        end = t + timedelta(days=limit_days)
        saved = self._filters, self._rejects
        self._filters, self._rejects = [], []
        try:
            while t < end:
                try:
                    t = self.cron_expression.next_after(t)
                except CronError:
                    return None
                if self.is_due(t, default_tz):
                    return t
        finally:
            self._filters, self._rejects = saved
        return None

    # -- execution ----------------------------------------------------------
    def run(self) -> None:
        if self.runner is None:
            raise RuntimeError(f"{self.name} has no callable; it is dispatched as a job")
        self.runner()


class Schedule:
    def __init__(self) -> None:
        self.events: list[Event] = []

    def _register(self, event: Event) -> Event:
        # Names depend on the frequency chosen *after* creation, so uniqueness is
        # verified lazily by :meth:`validate` rather than here.
        self.events.append(event)
        return event

    def job(self, job: Any, *, name: str | None = None, queue: str | None = None) -> Event:
        """Dispatch a queue ``Job`` instance each time the task is due."""
        event = Event(job=job, name=name, default_name=job.job_name or type(job).__name__)
        event.queue = queue
        return self._register(event)

    def call(self, fn: Callable[[], Any], *, name: str | None = None) -> Event:
        label = f"{getattr(fn, '__module__', '?')}:{getattr(fn, '__qualname__', repr(fn))}"
        return self._register(Event(fn, name=name, default_name=label))

    def command(self, argv: "list[str]", *, name: str | None = None) -> Event:
        if isinstance(argv, str) or not argv:
            raise ValueError("command must be a non-empty argument list, e.g. ['erp', 'backfill']")
        argv = list(argv)

        def run_command() -> None:
            subprocess.run(argv, check=True)

        return self._register(Event(run_command, name=name, default_name="command:" + " ".join(argv)))

    def validate(self) -> None:
        """Raise on duplicate names (call after all tasks are registered)."""
        seen: set[str] = set()
        for event in self.events:
            if event.name in seen:
                raise ValueError(f"duplicate scheduled task name {event.name!r}; give one a unique name")
            seen.add(event.name)

    def due(self, now: datetime, default_tz: tzinfo) -> list[Event]:
        return [e for e in self.events if e.is_due(now, default_tz)]
