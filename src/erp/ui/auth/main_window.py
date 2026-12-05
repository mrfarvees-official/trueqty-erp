# Placeholder so the flow runs end to end. Skip this file if you already have a MainWindow.
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget


class MainWindow(QWidget):
    logged_out = Signal()

    def __init__(self, client, user):
        super().__init__()
        self.setWindowTitle("ERP")
        self.resize(1100, 700)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"Welcome, {getattr(user, 'email', user)}"))
        logout = QPushButton("Log out")
        logout.clicked.connect(self.logged_out.emit)
        layout.addWidget(logout)
        layout.addStretch()