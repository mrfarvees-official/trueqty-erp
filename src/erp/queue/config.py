"""Queue and scheduler settings. Environment (.env) is the single source of truth."""
import os
from datetime import timezone, tzinfo

from erp.config import load_config


def _int(name: str, default: int, minimum: int = 0) -> int:
    load_config()
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise RuntimeError(f"{name} must be an integer") from None
    if value < minimum:
        raise RuntimeError(f"{name} must be >= {minimum}")
    return value


def default_queue() -> str:
    load_config()
    return os.environ.get("QUEUE_DEFAULT", "").strip() or "default"


def retry_after() -> int:
    """Seconds a reserved job may run before it is presumed lost and re-queued.

    Must exceed the runtime of your longest job (override per job with ``retry_after``).
    """
    return _int("QUEUE_RETRY_AFTER", 90, 1)


def worker_sleep() -> int:
    return _int("QUEUE_WORKER_SLEEP", 3, 1)


def scheduler_catchup_minutes() -> int:
    """How many missed minutes the scheduler replays after a stall (0 disables)."""
    return _int("SCHEDULER_CATCHUP_MINUTES", 5, 0)


def scheduler_timezone() -> tzinfo:
    load_config()
    name = os.environ.get("SCHEDULER_TIMEZONE", "").strip() or "UTC"
    if name.upper() == "UTC":
        return timezone.utc
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        raise RuntimeError(f"SCHEDULER_TIMEZONE {name!r} is not a known timezone") from None
