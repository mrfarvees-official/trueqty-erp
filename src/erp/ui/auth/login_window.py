from PySide6.QtCore import QPoint, QPropertyAnimation, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget,
)

STYLE = """
QWidget { background: #0d1117; color: #e6edf3; font-size: 13px; }
QLabel#title { font-size: 26px; font-weight: 600; }
QLabel#hint { color: #8b949e; font-size: 12px; }
QLabel#error { color: #ff7b72; font-size: 12px; }
QLineEdit { background: #161b22; border: 1px solid #30363d; border-radius: 8px; padding: 9px 10px; }
QLineEdit:focus { border-color: #22d3ee; }
QPushButton { background: #22d3ee; color: #0d1117; border: none; border-radius: 8px;
              padding: 10px; font-weight: 600; }
QPushButton:disabled { background: #21262d; color: #6e7681; }
QCheckBox { color: #8b949e; }
"""


class LoginWindow(QWidget):
    """Tiny, fixed-size, screen-centered sign-in window."""

    submitted = Signal(str, str, bool)          # email, password, remember

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Sign in")
        self.setFixedSize(360, 430)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, False)
        self.setStyleSheet(STYLE)

        self.title = QLabel("trueqty")
        self.title.setObjectName("title")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.email = QLineEdit()
        self.email.setPlaceholderText("Email")
        self.password = QLineEdit()
        self.password.setPlaceholderText("Password")
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.remember = QCheckBox("Remember me")

        self.error = QLabel("")
        self.error.setObjectName("error")
        self.error.setWordWrap(True)
        self.error.setMinimumHeight(34)

        self.button = QPushButton("Sign in")
        self.hint = QLabel("")
        self.hint.setObjectName("hint")
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 32, 36, 24)
        layout.setSpacing(10)
        for w in (self.title, self.email, self.password, self.remember, self.error, self.button, self.hint):
            layout.addWidget(w)
        layout.insertSpacing(1, 14)

        self.email.returnPressed.connect(self.password.setFocus)
        self.password.returnPressed.connect(self._submit)
        self.button.clicked.connect(self._submit)
        self._ready = False
        self._busy = False
        self._shake_anim = None
        self._apply_enabled()                    # disabled until set_ready(True)
        self.center_on_screen()

    # ---- placement ----
    def center_on_screen(self):
        area = self.screen().availableGeometry()
        frame = self.frameGeometry()
        frame.moveCenter(area.center())
        self.move(frame.topLeft())

    def showEvent(self, event):
        super().showEvent(event)
        self.center_on_screen()

    # ---- state ----
    def set_ready(self, ready: bool, hint: str = ""):
        """ready=False while services start or a saved session is being checked."""
        self._ready = ready
        self.hint.setText(hint)
        self._apply_enabled()
        if ready:
            (self.email if not self.email.text() else self.password).setFocus()

    def set_busy(self, busy: bool, hint: str = ""):
        self._busy = busy
        if busy:
            self.error.setText("")
            self.hint.setText(hint)
        else:
            self.hint.setText("")
        self._apply_enabled()

    def _apply_enabled(self):
        enabled = self._ready and not self._busy
        for w in (self.email, self.password, self.remember, self.button):
            w.setEnabled(enabled)

    def reset(self):
        self.password.clear()
        self.error.setText("")
        self._busy = False

    # ---- feedback ----
    def show_error(self, message: str):
        self.error.setText(message)
        self.password.selectAll()
        self.password.setFocus()
        self.shake()

    def shake(self):
        start = self.pos()
        anim = QPropertyAnimation(self, b"pos", self)
        anim.setDuration(320)
        for t, dx in [(0, 0), (0.15, -10), (0.3, 10), (0.5, -8), (0.7, 6), (0.85, -3), (1, 0)]:
            anim.setKeyValueAt(t, start + QPoint(dx, 0))
        anim.start()
        self._shake_anim = anim                  # keep a reference or it gets collected

    def _submit(self):
        email, password = self.email.text().strip(), self.password.text()
        if not self._ready or self._busy:
            return
        if not email or not password:
            self.show_error("Enter your email and password.")
            return
        self.submitted.emit(email, password, self.remember.isChecked())