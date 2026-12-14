"""Label + line edit + Browse button row for a file or folder path."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget


class PathPicker(QWidget):
    """File/folder selector row; also accepts a dropped path."""

    changed = Signal(str)

    def __init__(
        self,
        label: str,
        *,
        mode: str = "file",  # "file" | "directory" | "save"
        file_filter: str = "All files (*)",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.mode = mode
        self.file_filter = file_filter
        self.setAcceptDrops(True)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.label_widget = QLabel(label)
        self.label_widget.setFixedWidth(150)
        layout.addWidget(self.label_widget)

        self.edit = QLineEdit()
        layout.addWidget(self.edit, stretch=1)

        self.browse_button = QPushButton("Browse")
        self.browse_button.clicked.connect(self._browse)
        layout.addWidget(self.browse_button)

        self.edit.textChanged.connect(self.changed.emit)

    # ------------------------------------------------------------------ API
    def text(self) -> str:
        return self.edit.text().strip()

    def path(self) -> str:
        return self.text()

    def set_text(self, value: str) -> None:
        if self.edit.text() != (value or ""):
            self.edit.setText(value or "")

    def set_label_width(self, width: int) -> None:
        self.label_widget.setFixedWidth(width)

    # -------------------------------------------------------------- internals
    def _browse(self) -> None:
        current = self.text()
        start_dir = str(Path(current).parent) if current else ""
        if self.mode == "directory":
            chosen = QFileDialog.getExistingDirectory(self, "Select folder", start_dir)
        elif self.mode == "save":
            chosen_tuple = QFileDialog.getSaveFileName(
                self, "Save as", current or start_dir, self.file_filter
            )
            chosen = chosen_tuple[0] if chosen_tuple else ""
        else:
            chosen_tuple = QFileDialog.getOpenFileName(
                self, "Select file", start_dir, self.file_filter
            )
            chosen = chosen_tuple[0] if chosen_tuple else ""
        if chosen:
            self.set_text(chosen)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        urls = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        urls = [u for u in urls if u]
        if urls:
            self.set_text(urls[0])
            event.acceptProposedAction()
            return
        super().dropEvent(event)

    @staticmethod
    def urls_from_mime(mime) -> list[str]:
        return [QUrl(u).toLocalFile() for u in mime.urls() if QUrl(u).isLocalFile()]
