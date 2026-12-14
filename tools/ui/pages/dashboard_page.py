"""Dashboard: browser/cookie/database health at a glance."""

from __future__ import annotations

import os
import sqlite3

from PySide6.QtWidgets import (
    QCheckBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from lib.upload_log import load_failed_uploads
from tools.ui.pages._common import make_card, page_title, scrollable


def _db_count(path: str, table: str) -> str:
    if not path or not os.path.isfile(path):
        return "missing"
    try:
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            row = connection.execute(
                f"SELECT COUNT(*) FROM {table}"  # table names are constants below
            ).fetchone()
            return str(row[0]) if row else "0"
        finally:
            connection.close()
    except sqlite3.Error as exc:
        return f"error ({exc})"


class DashboardPage(QWidget):
    """Quick status cards plus shortcuts to each feature page."""

    NAV_ITEMS = ("Repost", "Post Actions", "Deal Watch", "Discord", "Settings")

    def __init__(self, ctx) -> None:
        super().__init__()
        self.ctx = ctx
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        layout.addWidget(page_title("Dashboard", "Browser, session and database health for Social Toolkit."))

        status_card, status_layout = make_card("Status")
        self.values: dict[str, QLabel] = {}
        for key, label in (
            ("browser", "Browser:"),
            ("cookies", "Cookies file:"),
            ("groups", "Groups in database:"),
            ("deals", "Deal listings:"),
            ("posts", "Saved posts:"),
            ("failures", "Failed uploads:"),
            ("discord", "Discord auth:"),
        ):
            row_layout = QHBoxLayout()
            row_layout.setContentsMargins(0, 0, 0, 0)
            name = QLabel(label)
            name.setFixedWidth(200)
            row_layout.addWidget(name)
            value = QLabel("—")
            value.setWordWrap(True)
            row_layout.addWidget(value, stretch=1)
            status_layout.addLayout(row_layout)
            self.values[key] = value
        layout.addWidget(status_card)

        actions_card, actions_layout = make_card("Quick launch")
        grid = QGridLayout()
        grid.setSpacing(8)
        for index, name in enumerate(self.NAV_ITEMS):
            button = QPushButton(name)
            button.clicked.connect(lambda _checked=False, target=name: self._navigate(target))
            grid.addWidget(button, index // 2, index % 2)
        actions_layout.addLayout(grid)
        self.shutdown_check = QCheckBox("Shutdown PC when all tasks finish")
        self.shutdown_check.setToolTip(
            "Schedule a 60-second shutdown once the task queue is empty"
        )
        self.shutdown_check.toggled.connect(self._on_shutdown_toggled)
        actions_layout.addWidget(self.shutdown_check)
        refresh = QPushButton("Refresh status")
        refresh.setObjectName("primaryButton")
        refresh.clicked.connect(self.refresh)
        actions_layout.addWidget(refresh)
        layout.addWidget(actions_card)
        layout.addStretch(1)

        wrapped = scrollable(content)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(wrapped)

        ctx.browser.state_changed.connect(lambda *_a: self.refresh())
        self.refresh()

    def _navigate(self, name: str) -> None:
        if self.ctx.navigate is not None:
            self.ctx.navigate(name)

    def _on_shutdown_toggled(self, checked: bool) -> None:
        if checked and QMessageBox.question(
            self,
            "Shutdown when done",
            "When all queued tasks finish, shut down this PC in 60 seconds.\n"
            "You can cancel with 'shutdown /a' during the countdown. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            self.shutdown_check.blockSignals(True)
            self.shutdown_check.setChecked(False)
            self.shutdown_check.blockSignals(False)
            self.ctx.tasks.set_shutdown_when_done(False)
            return
        self.ctx.tasks.set_shutdown_when_done(checked)
        self.ctx.logs(
            "Shutdown after tasks is armed. Finish your queue, then it will count down."
            if checked
            else "Shutdown after tasks is disabled."
        )

    def refresh(self) -> None:
        settings = self.ctx.settings
        browser = self.ctx.browser
        self.values["browser"].setText(
            "Connected" if browser.is_running else ("Starting…" if browser.is_starting else "Disconnected")
        )
        for key, path in (
            ("cookies", settings.cookies_file),
            ("discord", settings.discord_auth_file),
        ):
            present = bool(path) and os.path.isfile(path)
            self.values[key].setText("present" if present else "missing")
            self.values[key].setToolTip(path or "Not configured (see Settings)")
        self.values["groups"].setText(_db_count(settings.groups_db, "groups"))
        self.values["deals"].setText(_db_count(settings.deals_db, "listings"))
        self.values["posts"].setText(_db_count(settings.posts_db, "posts"))
        try:
            failures = len(load_failed_uploads())
        except OSError:
            failures = 0
        self.values["failures"].setText(str(failures))

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh()
