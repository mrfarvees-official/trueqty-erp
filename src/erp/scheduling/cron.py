"""Standard 5-field cron expressions (minute hour day-of-month month day-of-week).

Supports ``*``, lists (``1,15``), ranges (``1-5``), steps (``*/10``, ``1-30/5``),
month/weekday names (``jan``, ``mon``), ``7`` as Sunday, and the ``@hourly``,
``@daily``, ``@weekly``, ``@monthly``, ``@yearly`` aliases. As in Vixie cron,
when both day-of-month and day-of-week are restricted a day matches if *either*
matches.
"""
from __future__ import annotations

from datetime import datetime, timedelta

ALIASES = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}
_MONTHS = {n: i for i, n in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split(), start=1)}
_DAYS = {n: i for i, n in enumerate("sun mon tue wed thu fri sat".split())}
# (min, max, names)
_FIELDS = [(0, 59, {}), (0, 23, {}), (1, 31, {}), (1, 12, _MONTHS), (0, 7, _DAYS)]


class CronError(ValueError):
    pass


def _parse_field(text: str, lo: int, hi: int, names: dict[str, int]) -> frozenset[int]:
    values: set[int] = set()
    for part in text.split(","):
        if not part:
            raise CronError(f"empty list item in {text!r}")
        rng, _, step_text = part.partition("/")
        if "/" in part:
            if not step_text.isdecimal() or int(step_text) < 1:
                raise CronError(f"invalid step in {part!r}")
            step = int(step_text)
        else:
            step = 1

        def num(token: str) -> int:
            token = token.lower()
            if token in names:
                return names[token]
            if not token.isdecimal():
                raise CronError(f"invalid value {token!r}")
            return int(token)

        if rng == "*":
            start, end = lo, (6 if hi == 7 else hi)
        elif "-" in rng:
            a, _, b = rng.partition("-")
            start, end = num(a), num(b)
        else:
            start = num(rng)
            end = hi if "/" in part else start
        if not (lo <= start <= hi and lo <= end <= hi) or start > end:
            raise CronError(f"{part!r} is outside {lo}-{hi}")
        values.update(range(start, end + 1, step))
    return frozenset(values)


class CronExpression:
    def __init__(self, expression: str) -> None:
        self.expression = ALIASES.get(expression.strip().lower(), expression.strip())
        parts = self.expression.split()
        if len(parts) != 5:
            raise CronError(f"cron expression needs 5 fields, got {expression!r}")
        parsed = [_parse_field(p, *spec) for p, spec in zip(parts, _FIELDS)]
        self.minutes, self.hours, self.days, self.months, weekdays = parsed
        self.weekdays = frozenset(d % 7 for d in weekdays)  # 7 == Sunday == 0
        self._dom_any = parts[2].startswith("*")
        self._dow_any = parts[4].startswith("*")

    def _day_matches(self, dt: datetime) -> bool:
        dom = dt.day in self.days
        dow = (dt.weekday() + 1) % 7 in self.weekdays  # Python Monday=0 -> cron Sunday=0
        if self._dom_any or self._dow_any:
            return dom and dow
        return dom or dow

    def matches(self, dt: datetime) -> bool:
        return (
            dt.minute in self.minutes
            and dt.hour in self.hours
            and dt.month in self.months
            and self._day_matches(dt)
        )

    def next_after(self, dt: datetime) -> datetime:
        """First matching minute strictly after ``dt`` (wall-clock arithmetic)."""
        t = dt.replace(second=0, microsecond=0) + timedelta(minutes=1)
        limit = t + timedelta(days=366 * 8)  # covers Feb 29 schedules
        while t < limit:
            if t.month not in self.months or not self._day_matches(t):
                t = (t + timedelta(days=1)).replace(hour=0, minute=0)
                continue
            if t.hour not in self.hours:
                t = (t + timedelta(hours=1)).replace(minute=0)
                continue
            if t.minute not in self.minutes:
                t += timedelta(minutes=1)
                continue
            return t
        raise CronError(f"{self.expression!r} never matches")
