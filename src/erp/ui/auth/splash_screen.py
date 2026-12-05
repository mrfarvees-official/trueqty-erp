import json
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtWebEngineWidgets import QWebEngineView   # must be imported before QApplication exists

HTML_FILE = Path(__file__).parents[1] / "html" / "startup.html"


class StartupSplash(QWebEngineView):
    revealed = Signal()

    """Frameless, transparent window that plays html/startup.html.

    Create it early (hidden) so Chromium is already warm, call reveal() when the
    animation should start, and finish() to fade it out and close it.

    The HTML may define these optional JavaScript functions:
        play()            start the intro animation
        setStatus(text)   update the status line
        setProgress(x)    x in 0..1
    and should add a CSS rule for `body.out` (fade-out).
    """

    def __init__(self, size=(640, 320)):
        super().__init__()
        self.setWindowFlags(Qt.WindowType.SplashScreen
                            | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.page().setBackgroundColor(Qt.GlobalColor.transparent)
        self.resize(*size)

        self._loaded = False
        self._reveal_when_loaded = False
        self._pending: list[str] = []
        self._has_revealed = False
        self.loadFinished.connect(self._on_loaded)
        self.load(QUrl.fromLocalFile(str(HTML_FILE)))

    # ---- loading ----
    def _on_loaded(self, ok: bool):
        self._loaded = True
        for code in self._pending:
            self.page().runJavaScript(code)
        self._pending.clear()
        if self._reveal_when_loaded:
            self._show_centered()

    def _js(self, code: str):
        if self._loaded:
            self.page().runJavaScript(code)
        else:
            self._pending.append(code)

    # ---- public API ----
    def reveal(self):
        """Show the window and start the animation (waits for the page if it is still loading)."""
        self._js("window.play && window.play()")
        if self._loaded:
            self._show_centered()
        else:
            self._reveal_when_loaded = True

    def set_status(self, text: str):
        self._js(f"window.setStatus && window.setStatus({json.dumps(text)})")

    def set_progress(self, fraction: float):
        self._js(f"window.setProgress && window.setProgress({float(fraction)})")

    def finish(self, then, fade_ms: int = 350):
        """Fade out via CSS, close, then call `then()`."""
        self._js("document.body.classList.add('out')")
        QTimer.singleShot(fade_ms, lambda: (self.close(), then()))

    def _show_centered(self):
        frame = self.frameGeometry()
        frame.moveCenter(self.screen().availableGeometry().center())
        self.move(frame.topLeft())
        self.show()
        if not self._has_revealed:
            self._has_revealed = True
            self.revealed.emit()
