"""QThreadPool helper that delivers callbacks on the application's thread."""
from PySide6.QtCore import QObject, QRunnable, QThread, Qt, Signal, Slot

_JOBS: set["_Job"] = set()


class _Relay(QObject):
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, job):
        super().__init__()
        self.job = job
        self.succeeded.connect(self._on_success, Qt.ConnectionType.QueuedConnection)
        self.failed.connect(self._on_failure, Qt.ConnectionType.QueuedConnection)

    @Slot(object)
    def _on_success(self, result):
        try:
            if self.job.on_done:
                self.job.on_done(result)
        finally:
            _JOBS.discard(self.job)

    @Slot(str)
    def _on_failure(self, message):
        try:
            if self.job.on_error:
                self.job.on_error(message)
        finally:
            _JOBS.discard(self.job)


class _Job(QRunnable):
    def __init__(self, fn, args, on_done, on_error):
        super().__init__()
        self.setAutoDelete(False)
        self.fn, self.args = fn, args
        self.on_done, self.on_error = on_done, on_error
        self.relay = _Relay(self)

    def run(self):
        try:
            self.relay.succeeded.emit(self.fn(*self.args))
        except Exception as exc:
            self.relay.failed.emit(str(exc))


def run_job(fn, *args, on_done=None, on_error=None):
    """Run ``fn`` on the global pool; invoke callbacks on the UI thread."""
    job = _Job(fn, args, on_done, on_error)
    _JOBS.add(job)
    from PySide6.QtCore import QThreadPool
    QThreadPool.globalInstance().start(job)
    return job
