import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from erp.routes.auth.schemas import LoginResult, UserOut
from erp.ui import main as ui_main


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


class FakeLogin(QObject):
    submitted = Signal(str, str, bool)

    def __init__(self):
        super().__init__()
        self.history = []
        self.errors = []
        self.visible = False

    def set_ready(self, ready, hint=""):
        self.history.append(("ready", ready, hint))

    def set_busy(self, busy, hint=""):
        self.history.append(("busy", busy, hint))

    def show_error(self, message):
        self.errors.append(message)

    def reset(self):
        self.history.append(("reset",))

    def show(self):
        self.visible = True

    def hide(self):
        self.visible = False


class FakeSplash(QObject):
    revealed = Signal()

    def __init__(self):
        super().__init__()
        self.visible = False
        self.statuses = []
        self.progress = []

    def reveal(self):
        self.visible = True
        self.revealed.emit()

    def set_status(self, value):
        self.statuses.append(value)

    def set_progress(self, value):
        self.progress.append(value)

    def finish(self, then):
        self.visible = False
        then()

    def close(self):
        self.visible = False


class FakeMain(QObject):
    logged_out = Signal()

    def __init__(self, _client, _user):
        super().__init__()
        self.opacity = None
        self.visible = False

    def setWindowOpacity(self, value):
        self.opacity = value

    def show(self):
        self.visible = True

    def close(self):
        self.visible = False


class FakeBoot(QObject):
    ready = Signal(str)
    failed = Signal(str)

    def start(self):
        self.ready.emit("")


class FakeChecks(QObject):
    progress = Signal(str, float)
    ok = Signal()
    failed = Signal(str)

    def __init__(self, client, user, steps):
        super().__init__()
        self.client, self.user, self.steps = client, user, steps

    def start(self):
        try:
            for index, (label, fn) in enumerate(self.steps):
                self.progress.emit(label, index / len(self.steps))
                fn(self.client, self.user)
            self.progress.emit("Ready", 1.0)
            self.ok.emit()
        except Exception as exc:
            self.failed.emit(f"{label}: {exc}")


class FakeClient:
    def __init__(self, health_error=None, login_error=None, resume_error=None):
        self.health_error = health_error
        self.login_error = login_error
        self.resume_error = resume_error
        self.login_calls = 0

    def health(self):
        if self.health_error:
            raise RuntimeError(self.health_error)
        return {"ok": True}

    def login(self, email, password, remember):
        self.login_calls += 1
        if self.login_error and password != "right":
            raise RuntimeError(self.login_error)
        return LoginResult(user=UserOut(id=1, email=email, role=None), token="session-token")

    def resume(self, token):
        if self.resume_error:
            raise RuntimeError(self.resume_error)
        return UserOut(id=1, email="person@example.com", role=None)

    def logout(self, _token):
        return None


def setup_controller(monkeypatch, client, saved_token=None):
    saved, cleared = [], []
    monkeypatch.setattr(ui_main, "LoginWindow", FakeLogin)
    monkeypatch.setattr(ui_main, "StartupSplash", FakeSplash)
    monkeypatch.setattr(ui_main, "MainWindow", FakeMain)
    monkeypatch.setattr(ui_main, "BootWorker", FakeBoot)
    monkeypatch.setattr(ui_main, "StartupChecks", FakeChecks)
    monkeypatch.setattr(ui_main, "make_client", lambda _url: client)
    monkeypatch.setattr(ui_main, "_load_token", lambda: saved_token)
    monkeypatch.setattr(ui_main, "_save_token", saved.append)
    monkeypatch.setattr(ui_main, "_clear_token", lambda: cleared.append(True))
    monkeypatch.setattr(ui_main, "MIN_SPLASH_MS", 0)

    def immediate(fn, *args, on_done=None, on_error=None):
        try:
            result = fn(*args)
        except Exception as exc:
            if on_error:
                on_error(str(exc))
        else:
            if on_done:
                on_done(result)
    monkeypatch.setattr(ui_main, "run_job", immediate)
    controller = ui_main.AppController()
    controller.start()
    return controller, saved, cleared


def test_controller_login_flow_remember_logout_and_checks(app, monkeypatch):
    client = FakeClient(login_error="Invalid email or password")
    controller, saved, cleared = setup_controller(monkeypatch, client)
    assert controller.login.history[0] == ("ready", False, "Starting services...")
    assert controller.login.history[-1] == ("ready", True, "")

    controller.login.submitted.emit("person@example.com", "wrong", True)
    assert controller.login.errors[-1] == "Invalid email or password"
    assert controller.splash.visible is False

    controller.login.submitted.emit("person@example.com", "right", True)
    deadline = time.monotonic() + 1
    while controller.main_win is None and time.monotonic() < deadline:
        app.processEvents()
    assert saved == ["session-token"]
    assert controller.splash.statuses == ["Checking connection", "Ready"]
    assert controller.splash.progress[-1] == 1.0
    assert controller.main_win is not None and controller.main_win.visible

    controller.main_win.logged_out.emit()
    assert cleared
    assert controller.main_win is None
    assert controller.login.visible
    assert controller.login.history[-2] == ("reset",)


def test_controller_failed_startup_check_returns_to_login(app, monkeypatch):
    client = FakeClient(health_error="offline")
    controller, _saved, _cleared = setup_controller(monkeypatch, client)
    controller.login.submitted.emit("person@example.com", "right", False)
    assert controller.login.visible
    assert controller.login.errors[-1] == "Startup check failed - Checking connection: offline"
    assert controller.main_win is None


def test_saved_session_valid_skips_login_and_invalid_token_is_cleared(app, monkeypatch):
    client = FakeClient()
    controller, _saved, _cleared = setup_controller(monkeypatch, client, "saved")
    deadline = time.monotonic() + 1
    while controller.main_win is None and time.monotonic() < deadline:
        app.processEvents()
    assert client.login_calls == 0
    assert controller.user.email == "person@example.com"

    expired = FakeClient(resume_error="Session expired")
    controller, _saved, cleared = setup_controller(monkeypatch, expired, "expired")
    assert cleared
    assert controller.login.history[-1] == ("ready", True, "")
    assert not controller.splash.visible
