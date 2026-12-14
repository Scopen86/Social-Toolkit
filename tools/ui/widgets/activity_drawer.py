"""Collapsible bottom drawer: filterable log plus active/queued tasks."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from tools.app_core.log_bus import LEVELS, LogBus
from tools.app_core.task_runner import TaskRunner

_MAX_ENTRIES = 3000


class ActivityDrawer(QWidget):
    """Live log (from :class:`LogBus`) and task list (from :class:`TaskRunner`)."""

    def __init__(self, log_bus: LogBus, task_runner: TaskRunner, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._entries: list[tuple[str, str, str]] = []  # level, text, timestamp
        self._filter = "ALL"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)

        header = QHBoxLayout()
        self.toggle_button = QToolButton()
        self.toggle_button.setText("▶ Activity")
        self.toggle_button.setCheckable(True)
        self.toggle_button.setChecked(False)
        self.toggle_button.toggled.connect(self._on_toggled)
        header.addWidget(self.toggle_button)

        header.addWidget(QLabel("Show:"))
        self.filter_combo_items = ["All", "Info", "Success", "Warnings", "Errors"]
        from PySide6.QtWidgets import QComboBox

        self.filter_combo = QComboBox()
        self.filter_combo.addItems(self.filter_combo_items)
        self.filter_combo.currentTextChanged.connect(self._on_filter_changed)
        header.addWidget(self.filter_combo)
        header.addStretch(1)

        self.clear_button = QPushButton("Clear log")
        self.clear_button.clicked.connect(self.clear_log)
        header.addWidget(self.clear_button)
        self.export_button = QPushButton("Export log…")
        self.export_button.clicked.connect(self.export_log)
        header.addWidget(self.export_button)
        outer.addLayout(header)

        self.body = QWidget()
        self.body.setVisible(False)
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(6)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(_MAX_ENTRIES)
        self.log_view.setMinimumHeight(88)
        body_layout.addWidget(self.log_view, stretch=1)

        task_header = QHBoxLayout()
        task_header.addWidget(QLabel("Tasks"))
        task_header.addStretch(1)
        body_layout.addLayout(task_header)
        self.task_list = QListWidget()
        self.task_list.setMaximumHeight(84)
        self.task_list.setMinimumHeight(52)
        body_layout.addWidget(self.task_list)
        outer.addWidget(self.body, stretch=1)

        log_bus.message.connect(self._append_entry)
        task_runner.queue_changed.connect(self._render_tasks)
        task_runner.finished.connect(self._on_task_finished)
        self.setMaximumHeight(44)  # collapsed: header row only

    # ------------------------------------------------------------------ API
    def set_collapsed(self, collapsed: bool) -> None:
        self.toggle_button.setChecked(not collapsed)

    def is_collapsed(self) -> bool:
        return not self.toggle_button.isChecked()

    def clear_log(self) -> None:
        self._entries.clear()
        self.log_view.clear()

    def export_log(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Export activity log", "activity.log", "Log files (*.log);;Text files (*.txt)"
        )
        if not path:
            return
        text = "\n".join(
            f"[{ts}] [{level}] {msg}" for level, msg, ts in self._entries
        )
        try:
            Path(path).write_text(text + ("\n" if text else ""), encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "Export failed", str(exc))
            return
        QMessageBox.information(self, "Activity log", f"Exported {len(self._entries)} line(s) to:\n{path}")

    def entries(self) -> list[tuple[str, str, str]]:
        return list(self._entries)

    # -------------------------------------------------------------- internals
    def _on_toggled(self, expanded: bool) -> None:
        self.body.setVisible(expanded)
        self.toggle_button.setText("▼ Activity" if expanded else "▶ Activity")
        self.setMaximumHeight(260 if expanded else 44)

    def _on_filter_changed(self, text: str) -> None:
        mapping = {"All": "ALL", "Info": "INFO", "Success": "SUCCESS", "Warnings": "WARN", "Errors": "ERROR"}
        self._filter = mapping.get(text, "ALL")
        self._rerender()

    def _visible(self, level: str) -> bool:
        return self._filter == "ALL" or level == self._filter

    def _append_entry(self, level: str, text: str, timestamp: str) -> None:
        self._entries.append((level, text, timestamp))
        if len(self._entries) > _MAX_ENTRIES:
            del self._entries[: len(self._entries) - _MAX_ENTRIES]
        if self._visible(level):
            for line in str(text).splitlines() or [""]:
                self.log_view.appendPlainText(f"[{timestamp}] [{level}] {line}")

    def _rerender(self) -> None:
        self.log_view.clear()
        for level, text, ts in self._entries:
            if self._visible(level):
                for line in str(text).splitlines() or [""]:
                    self.log_view.appendPlainText(f"[{ts}] [{level}] {line}")

    def _render_tasks(self, pending: list, current: str) -> None:
        self.task_list.clear()
        if current:
            self.task_list.addItem(f"▶ Running: {current}")
        for label in pending or []:
            self.task_list.addItem(f"Queued: {label}")
        if not current and not pending:
            self.task_list.addItem("No active tasks")

    def _on_task_finished(self, label: str, ok: bool, message: str) -> None:
        # queue_changed already refreshed the list; nothing extra needed.
        _ = (label, ok, message)
