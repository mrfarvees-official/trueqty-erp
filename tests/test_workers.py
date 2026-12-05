import os
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEventLoop, QThread, QTimer
from PySide6.QtWidgets import QApplication

from erp.ui.workers import run_job


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_run_job_runs_work_off_thread_and_callback_on_ui_thread(app):
    ui_thread = QThread.currentThread()
    ui_ident = threading.get_ident()
    loop = QEventLoop()
    seen = {}

    def work():
        seen["worker_thread"] = QThread.currentThread()
        seen["worker_ident"] = threading.get_ident()
        return "done"

    def on_done(value):
        seen["result"] = value
        seen["callback_thread"] = QThread.currentThread()
        seen["callback_ident"] = threading.get_ident()
        loop.quit()

    run_job(work, on_done=on_done, on_error=lambda error: (seen.update(error=error), loop.quit()))
    QTimer.singleShot(5000, loop.quit)
    loop.exec()
    assert seen["result"] == "done"
    assert seen["worker_ident"] != ui_ident
    assert seen["worker_thread"] != ui_thread
    assert seen["callback_ident"] == ui_ident
    assert seen["callback_thread"] == ui_thread


def test_run_job_delivers_errors_as_strings_on_ui_thread(app):
    ui_ident = threading.get_ident()
    loop = QEventLoop()
    seen = {}

    def fail():
        raise ValueError("bad input")

    def on_error(message):
        seen["message"] = message
        seen["thread"] = threading.get_ident()
        loop.quit()

    run_job(fail, on_done=lambda _value: None, on_error=on_error)
    QTimer.singleShot(5000, loop.quit)
    loop.exec()
    assert seen == {"message": "bad input", "thread": ui_ident}
