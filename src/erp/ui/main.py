"""Startup flow:

  1. tiny login window appears at once; the API starts in the background
  2. credentials verified -> HTML startup animation plays while system checks run
  3. checks done AND minimum animation time elapsed -> splash fades out, main window opens
"""
import os
import sys
from urllib.parse import urlsplit

import keyring
from keyring.errors import KeyringError
from PySide6.QtCore import QElapsedTimer, QObject, QPropertyAnimation, QThread, QTimer, Signal
from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: F401  (import before QApplication)
from PySide6.QtWidgets import QApplication

from erp.client import ErpClient, make_client
from erp.config import get_database_url
from erp.models.tenancy.setting import DEFAULT_SETTINGS
from erp.ui.auth.login_window import LoginWindow
from erp.ui.auth.main_window import MainWindow
from erp.ui.auth.splash_screen import StartupSplash
from erp.ui.workers import run_job

KEYRING_SERVICE = "erp-desktop"
KEYRING_USER = "session-token"
MIN_SPLASH_MS = DEFAULT_SETTINGS["desktop.startup_minimum_ms"]

class StartupChecker:
    """Build extensible configuration, connection, and granted-feature checks.

    Feature checks are registered with ``register_feature_check`` and run only
    when the authenticated user exposes that feature in ``features`` or
    ``granted_features``. A granted feature without a validator fails startup
    instead of being silently treated as ready.
    """

    def __init__(self):
        self._feature_checks: dict[str, tuple[str, object]] = {}
        self._extra_checks: list[tuple[str, object]] = []

    def register_check(self, label, check):
        """Register a general startup/configuration check ``check(client,user)``."""
        self._extra_checks.append((label, check))

    def register_feature_check(self, feature, label, check):
        """Register a correctness/configuration check for one granted feature."""
        if feature in self._feature_checks:
            raise ValueError(f"A startup check is already registered for {feature!r}")
        self._feature_checks[feature] = (label, check)

    @staticmethod
    def _check_configuration(client, _user):
        backend = os.environ.get("ERP_BACKEND", "local").strip().lower()
        if backend == "http":
            api_url = os.environ.get("ERP_API_URL") or getattr(client, "base_url", "")
            parsed = urlsplit(api_url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise RuntimeError("Set ERP_API_URL to a valid HTTP or HTTPS server URL")
            return
        if backend != "local":
            raise RuntimeError(f"Unsupported ERP_BACKEND value: {backend}")
        # Parse/resolve database settings here; health() below tests connectivity.
        get_database_url()

    @staticmethod
    def _check_connection(client, _user):
        result = client.health()
        if not isinstance(result, dict) or result.get("ok") is not True:
            raise RuntimeError("The server did not report a healthy connection")

    def steps_for(self, user):
        steps = [
            ("Checking application configuration", self._check_configuration),
            ("Checking server connection", self._check_connection),
            *self._extra_checks,
        ]
        grants = getattr(user, "granted_features", None)
        if grants is None:
            grants = getattr(user, "features", ())
        if isinstance(grants, str):
            grants = (grants,)
        for feature in grants or ():
            registered = self._feature_checks.get(feature)
            if registered is None:
                def missing_validator(_client, _user, name=feature):
                    raise RuntimeError(f"No startup validator is registered for granted feature {name!r}")
                steps.append((f"Checking {feature} feature", missing_validator))
            else:
                steps.append(registered)
        return steps


STARTUP_CHECKER = StartupChecker()


# ---------------------------------------------------------------- helpers
def _load_token() -> str | None:
    try:
        return keyring.get_password(KEYRING_SERVICE, KEYRING_USER)
    except KeyringError:
        return None


def _save_token(token: str) -> None:
    try:
        keyring.set_password(KEYRING_SERVICE, KEYRING_USER, token)
    except KeyringError:
        pass


def _clear_token() -> None:
    try:
        keyring.delete_password(KEYRING_SERVICE, KEYRING_USER)
    except KeyringError:
        pass


# ---------------------------------------------------------------- workers
class BootWorker(QThread):
    """Starts the local API (if needed) without blocking the login window."""

    ready = Signal(str)       # api url ("" when using the local backend)
    failed = Signal(str)

    def run(self):
        try:
            if os.environ.get("ERP_BACKEND", "local").lower() != "http":
                self.ready.emit("")
                return
            if os.environ.get("ERP_API_URL"):          # remote API (e.g. EC2): nothing to start
                self.ready.emit(os.environ["ERP_API_URL"])
                return

            from erp import launcher
            for _attempt in (1, 2):                    # one automatic retry
                proc, url = launcher.start_api()
                if launcher.wait_ready(proc, url):
                    self.ready.emit(url)
                    return
                launcher.stop_previous()
            tail = ""
            if launcher.LOGFILE.exists():
                tail = launcher.LOGFILE.read_text(errors="ignore")[-800:]
            self.failed.emit(f"The API failed to start.\n{tail}")
        except Exception as exc:
            self.failed.emit(f"Startup error: {exc}")


class StartupChecks(QThread):
    progress = Signal(str, float)
    ok = Signal()
    failed = Signal(str)

    def __init__(self, client, user, steps):
        super().__init__()
        self.client, self.user, self.steps = client, user, steps

    def run(self):
        label = ""
        try:
            total = len(self.steps)
            self.progress.emit("Preparing startup checks", 0.0)
            for i, (label, fn) in enumerate(self.steps):
                self.progress.emit(label, i / total)
                fn(self.client, self.user)
                self.progress.emit(label, (i + 1) / total)
            self.progress.emit("Ready", 1.0)
            self.ok.emit()
        except Exception as exc:
            self.failed.emit(f"{label}: {exc}")


# ---------------------------------------------------------------- controller
class AppController(QObject):
    def __init__(self):
        super().__init__()
        self.client: ErpClient | None = None
        self.user = None
        self.token: str | None = None
        self.main_win: MainWindow | None = None
        self.splash: StartupSplash | None = None
        self._clock = QElapsedTimer()
        self.login = LoginWindow()
        self.login.submitted.connect(self._on_submit)

    # ---- 1. login window first, services in the background ----
    def start(self):
        self.login.set_ready(False, "Starting services...")
        self.login.show()
        QApplication.processEvents()                  # make the login window appear immediately
        self.splash = StartupSplash()                 # hidden: Chromium warms up while the user types

        self.boot = BootWorker()
        self.boot.ready.connect(self._on_api_ready)
        self.boot.failed.connect(self._on_boot_failed)
        self.boot.start()

    def _on_api_ready(self, url: str):
        self.client = make_client(url or None)
        token = _load_token()
        if not token:
            self.login.set_ready(True)
            return
        self.login.set_ready(False, "Checking saved session...")     # remember-me
        run_job(
            self.client.resume, token,
            on_done=lambda user: self._authenticated(user, token),
            on_error=lambda _msg: (_clear_token(), self.login.set_ready(True)),
        )

    def _on_boot_failed(self, message: str):
        self.login.set_ready(False, "")
        self.login.show_error(message)

    # ---- 2. verify credentials ----
    def _on_submit(self, email: str, password: str, remember: bool):
        if self.client is None:
            return
        self.login.set_busy(True, "Signing in...")
        run_job(
            self.client.login, email, password, remember,
            on_done=lambda result: self._on_login_ok(result, remember),
            on_error=self._on_login_failed,
        )

    def _on_login_ok(self, result, remember: bool):
        if remember:
            _save_token(result.token)
        else:
            _clear_token()
        self._authenticated(result.user, result.token)

    def _on_login_failed(self, message: str):
        self.login.set_busy(False)
        self.login.show_error(message or "Sign in failed.")

    # ---- 3. animation + system checks ----
    def _authenticated(self, user, token: str):
        self.user, self.token = user, token
        self.login.hide()
        self.splash.revealed.connect(self._on_splash_revealed)
        self.splash.reveal()

    def _on_splash_revealed(self):
        self._clock.start()
        self.checks = StartupChecks(
            self.client, self.user, STARTUP_CHECKER.steps_for(self.user)
        )
        self.checks.progress.connect(self._on_check_progress)
        self.checks.ok.connect(self._on_checks_ok)
        self.checks.failed.connect(self._on_checks_failed)
        self.checks.start()

    def _on_check_progress(self, text: str, fraction: float):
        if self.splash:
            self.splash.set_status(text)
            self.splash.set_progress(fraction)

    def _on_checks_ok(self):
        remaining = max(0, MIN_SPLASH_MS - self._clock.elapsed())   # let the animation finish
        QTimer.singleShot(remaining, lambda: self.splash.finish(self._open_main))

    def _on_checks_failed(self, message: str):
        self.splash.close()
        self.splash = StartupSplash()
        self.login.set_busy(False)
        self.login.show()
        self.login.show_error(f"Startup check failed - {message}")

    # ---- 4. main window last ----
    def _open_main(self):
        self.main_win = MainWindow(self.client, self.user)
        self.main_win.logged_out.connect(self._on_logout)
        self.main_win.setWindowOpacity(0.0)
        if DEFAULT_SETTINGS["desktop.maximize_main_window"]:
            self.main_win.showMaximized()
        else:
            self.main_win.show()
        fade = QPropertyAnimation(self.main_win, b"windowOpacity", self.main_win)
        fade.setDuration(220)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.start()
        self._fade = fade                              # keep a reference

    def _on_logout(self):
        token, self.token = self.token, None
        _clear_token()
        if token and self.client:                      # best effort, never blocks the UI
            run_job(self.client.logout, token, on_done=lambda _r: None, on_error=lambda _m: None)
        if self.main_win:
            self.main_win.close()
            self.main_win = None
        self.splash = StartupSplash()                  # fresh, pre-warmed splash for the next login
        self.login.reset()
        self.login.set_ready(True)
        self.login.show()


def _cleanup():
    try:
        from erp import launcher
        if launcher.API_STARTED:
            launcher.stop_previous()
    except Exception:
        pass


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("ERP")
    app.setOrganizationName("trueqty")
    app.aboutToQuit.connect(_cleanup)

    controller = AppController()
    controller.start()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
