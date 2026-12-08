"""Job base class, payload (de)serialisation and the job-name registry."""
from __future__ import annotations

import importlib
import json
from datetime import datetime, timedelta
from typing import Any, ClassVar, Sequence

PAYLOAD_VERSION = 1
_registry: dict[str, type["Job"]] = {}


class JobError(RuntimeError):
    pass


class Job:
    """Subclass, implement ``handle`` and ``dispatch`` it::

        class SendInvoice(Job):
            queue = "mail"
            tries = 5
            backoff = (10, 60, 300)

            def __init__(self, invoice_id: int):
                self.invoice_id = invoice_id

            def handle(self):
                ...

        SendInvoice.dispatch(42)
        SendInvoice.dispatch_later(timedelta(minutes=10), 42)

    Public instance attributes are the payload (they must be JSON-serialisable);
    ``__init__`` is *not* re-run when the job is restored, mirroring Laravel.

    ``job_name`` is the stable identity stored in the queue. Set it explicitly
    (and keep it) if you may later rename or move the class; queued jobs then
    survive deploys. ``version``/``upgrade`` let a newer class read old payloads.
    """

    job_name: ClassVar[str | None] = None
    queue: ClassVar[str | None] = None
    tries: ClassVar[int] = 3
    backoff: ClassVar[int | Sequence[int]] = (10, 60, 300)  # seconds; list = per attempt
    retry_after: ClassVar[int | None] = None  # None -> QUEUE_RETRY_AFTER
    version: ClassVar[int] = 1

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        name = cls.__dict__.get("job_name") or f"{cls.__module__}:{cls.__qualname__}"
        cls.job_name = name
        existing = _registry.get(name)
        if existing is not None and (existing.__module__, existing.__qualname__) != (
            cls.__module__, cls.__qualname__
        ):
            raise JobError(f"job name {name!r} is already registered by {existing!r}")
        _registry[name] = cls

    # -- to override --------------------------------------------------------
    def handle(self) -> None:
        raise NotImplementedError

    def failed(self, exception: BaseException) -> None:
        """Called once, after the final attempt fails."""

    @classmethod
    def upgrade(cls, data: dict[str, Any], from_version: int) -> dict[str, Any]:
        """Translate payload ``data`` written by an older ``version``."""
        return data

    def backoff_seconds(self, attempt: int) -> int:
        b = self.backoff
        if isinstance(b, int):
            return b
        if not b:
            return 0
        return int(b[min(attempt, len(b)) - 1])

    # -- serialisation ------------------------------------------------------
    def serialize(self) -> dict[str, Any]:
        return {k: v for k, v in vars(self).items() if not k.startswith("_")}

    @classmethod
    def restore(cls, data: dict[str, Any]) -> "Job":
        job = cls.__new__(cls)
        job.__dict__.update(data)
        return job

    # -- dispatching --------------------------------------------------------
    @classmethod
    def dispatch(cls, *args: Any, **kwargs: Any) -> str:
        from .dispatcher import dispatch
        return dispatch(cls(*args, **kwargs))

    @classmethod
    def dispatch_later(cls, delay: "float | timedelta | datetime", *args: Any, **kwargs: Any) -> str:
        from .dispatcher import dispatch
        return dispatch(cls(*args, **kwargs), delay=delay)


def resolve(name: str) -> type[Job]:
    cls = _registry.get(name)
    if cls is not None:
        return cls
    module, _, qualname = name.partition(":")
    if qualname:
        try:
            obj: Any = importlib.import_module(module)
            for part in qualname.split("."):
                obj = getattr(obj, part)
        except (ImportError, AttributeError) as exc:
            raise JobError(f"cannot load job class {name!r}: {exc}") from None
        if isinstance(obj, type) and issubclass(obj, Job):
            return obj
    raise JobError(f"unknown job {name!r}")


def encode(job: Job, *, meta: dict[str, Any] | None = None) -> str:
    try:
        return json.dumps({
            "v": PAYLOAD_VERSION,
            "job": job.job_name,
            "job_version": job.version,
            "data": job.serialize(),
            "meta": meta or {},
        })
    except TypeError as exc:
        raise JobError(f"{job.job_name} payload is not JSON-serialisable: {exc}") from None


def decode(payload: str) -> tuple[Job, dict[str, Any]]:
    doc = json.loads(payload)
    if doc.get("v") != PAYLOAD_VERSION:
        raise JobError(f"unsupported payload version {doc.get('v')!r}")
    cls = resolve(doc["job"])
    data = doc["data"]
    stored_version = doc.get("job_version", 1)
    if stored_version != cls.version:
        data = cls.upgrade(data, stored_version)
    return cls.restore(data), doc.get("meta", {})
