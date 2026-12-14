"""Reusable drag-and-drop media grid with side preview and reordering.

Modernises the legacy numbered thumbnail grid: files and whole folders can be
dropped anywhere on the widget, thumbnails can be dragged to reorder (or
reordered with the ◀/▶ buttons), each item can be removed individually, and
videos show a summary card instead of a rendered frame. The displayed order
is the upload order.
"""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QIcon, QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff",
}
VIDEO_EXTENSIONS = {
    ".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi", ".wmv", ".flv",
    ".3gp", ".3g2", ".mts", ".m2ts", ".vob", ".divx", ".f4v", ".ogv",
    ".mpeg", ".mpg",
}
MEDIA_FILTER = (
    "Media files (*.jpg *.jpeg *.png *.gif *.bmp *.webp *.tif *.tiff "
    "*.mp4 *.m4v *.mov *.webm *.mkv *.avi *.wmv *.flv *.3gp *.3g2 *.mts "
    "*.m2ts *.vob *.divx *.f4v *.ogv *.mpeg *.mpg);;All files (*)"
)

_THUMB_SIZE = 88


def is_image(path: str) -> bool:
    return Path(path).suffix.lower() in IMAGE_EXTENSIONS


def is_video(path: str) -> bool:
    return Path(path).suffix.lower() in VIDEO_EXTENSIONS


def is_media(path: str) -> bool:
    return is_image(path) or is_video(path)


def format_size(size_bytes: int) -> str:
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.0f} KB"
    return f"{size_bytes / (1024 * 1024):.1f} MB"


def folder_media_paths(folder: str) -> list[str]:
    if not folder or not os.path.isdir(folder):
        return []
    return [
        os.path.join(folder, name)
        for name in sorted(os.listdir(folder))
        if os.path.isfile(os.path.join(folder, name)) and is_media(name)
    ]


def _video_placeholder() -> QPixmap:
    pixmap = QPixmap(_THUMB_SIZE, _THUMB_SIZE)
    pixmap.fill(Qt.GlobalColor.darkGray)
    painter = QPainter(pixmap)
    painter.setPen(Qt.GlobalColor.white)
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "▶\nvideo")
    painter.end()
    return pixmap


def make_thumbnail(path: str, size: int = _THUMB_SIZE) -> QPixmap:
    """Thumbnail pixmap for an image, placeholder for videos/failures."""
    if is_video(path):
        return _video_placeholder()
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    image = reader.read()
    if not image.isNull():
        return QPixmap.fromImage(image).scaled(
            size, size, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    try:  # formats without a Qt plugin (e.g. some TIFF/WebP builds)
        from PIL import Image

        with Image.open(path) as pil_image:
            pil_image.thumbnail((size, size), Image.Resampling.LANCZOS)
            import io

            buffer = io.BytesIO()
            pil_image.convert("RGB").save(buffer, format="PNG")
        pixmap = QPixmap()
        if pixmap.loadFromData(buffer.getvalue()):
            return pixmap
    except Exception:
        pass
    return _video_placeholder()


class _MediaList(QListWidget):
    """List widget that routes external file drops to the composer."""

    def __init__(self, composer: "MediaComposer") -> None:
        super().__init__()
        self._composer = composer

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        # Internal thumbnail drags carry model data, not URLs, so any drop
        # with URLs comes from outside the app (Explorer, another window).
        if event.mimeData().hasUrls():
            paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
            self._composer.add_paths([p for p in paths if p])
            event.acceptProposedAction()
            return
        super().dropEvent(event)


class MediaComposer(QWidget):
    """Numbered thumbnail grid + side preview. Order == upload order."""

    paths_changed = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._paths: list[str] = []
        self._preview_index = 0
        self.setAcceptDrops(True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(6)
        header.addWidget(QLabel("Upload order:"))
        header.addStretch(1)
        self.counter_label = QLabel("0 / 0")
        header.addWidget(self.counter_label)
        outer.addLayout(header)

        hint = QLabel(
            "Drag thumbnails to reorder · double-click to remove · drop files here to add"
        )
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        outer.addWidget(hint)

        body = QHBoxLayout()
        body.setSpacing(10)

        self.grid = _MediaList(self)
        self.grid.setViewMode(QListWidget.ViewMode.IconMode)
        self.grid.setMovement(QListWidget.Movement.Snap)
        self.grid.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        self.grid.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.grid.setIconSize(_MediaListIconSize())
        from PySide6.QtCore import QSize

        self.grid.setGridSize(QSize(112, 126))
        self.grid.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.grid.setMinimumHeight(96)
        self.grid.currentItemChanged.connect(self._on_current_changed)
        self.grid.itemDoubleClicked.connect(lambda _item: self.remove_selected())
        self.grid.model().rowsMoved.connect(lambda *_a: self._sync_from_list())
        body.addWidget(self.grid, stretch=1)

        side = QVBoxLayout()
        side.setSpacing(6)
        self.preview_label = QLabel(
            "No media selected. Choose a folder or drop photos and videos here."
        )
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setWordWrap(True)
        self.preview_label.setMinimumSize(200, 104)
        self.preview_label.setScaledContents(False)
        side.addWidget(self.preview_label, stretch=1)
        self.preview_name = QLabel("")
        self.preview_name.setWordWrap(True)
        side.addWidget(self.preview_name)
        nav = QHBoxLayout()
        nav.setSpacing(6)
        self.prev_button = QPushButton("◀")
        self.prev_button.setToolTip("Previous media")
        self.prev_button.clicked.connect(lambda: self._step_preview(-1))
        nav.addWidget(self.prev_button)
        self.next_button = QPushButton("▶")
        self.next_button.setToolTip("Next media")
        self.next_button.clicked.connect(lambda: self._step_preview(1))
        nav.addWidget(self.next_button)
        nav.addStretch(1)
        side.addLayout(nav)
        move_row = QHBoxLayout()
        move_row.setSpacing(6)
        self.left_button = QPushButton("Move ◀")
        self.left_button.clicked.connect(lambda: self.move_selected(-1))
        move_row.addWidget(self.left_button)
        self.right_button = QPushButton("Move ▶")
        self.right_button.clicked.connect(lambda: self.move_selected(1))
        move_row.addWidget(self.right_button)
        move_row.addStretch(1)
        side.addLayout(move_row)
        side_widget = QWidget()
        side_widget.setLayout(side)
        side_widget.setFixedWidth(240)
        body.addWidget(side_widget)

        outer.addLayout(body, stretch=1)

        controls = QHBoxLayout()
        self.add_button = QPushButton("＋ Add files")
        self.add_button.clicked.connect(self.add_media_files)
        controls.addWidget(self.add_button)
        self.remove_button = QPushButton("Remove selected")
        self.remove_button.clicked.connect(self.remove_selected)
        controls.addWidget(self.remove_button)
        self.clear_button = QPushButton("Clear all")
        self.clear_button.clicked.connect(self.clear_all)
        controls.addWidget(self.clear_button)
        controls.addStretch(1)
        outer.addLayout(controls)

        self._refresh_preview()

    # ------------------------------------------------------------------ API
    def get_media_paths(self) -> list[str]:
        """Existing media files in upload order."""
        return [p for p in self._paths if os.path.isfile(p)]

    # Backwards-friendly aliases mirroring the legacy helpers.
    def media_paths(self) -> list[str]:
        return self.get_media_paths()

    def set_media_paths(self, paths: list[str]) -> None:
        seen: set[str] = set()
        cleaned: list[str] = []
        for path in paths or []:
            if not is_media(str(path)) or not os.path.isfile(str(path)):
                continue
            key = os.path.normcase(os.path.abspath(str(path)))
            if key in seen:
                continue
            seen.add(key)
            cleaned.append(str(path))
        self._paths = cleaned
        self._preview_index = 0
        self._rebuild_list()
        self._emit_changed()

    def load_from_folder(self, folder: str) -> None:
        self.set_media_paths(folder_media_paths(folder or ""))

    def add_paths(self, paths: list[str]) -> bool:
        """Append dropped media files (folders expand to their media)."""
        expanded: list[str] = []
        for path in paths or []:
            if os.path.isdir(path):
                expanded.extend(folder_media_paths(path))
            elif os.path.isfile(path) and is_media(path):
                expanded.append(path)
        if not expanded:
            return False
        existing = {os.path.normcase(os.path.abspath(p)) for p in self._paths}
        added = False
        for path in expanded:
            key = os.path.normcase(os.path.abspath(path))
            if key in existing:
                continue
            self._paths.append(path)
            existing.add(key)
            added = True
        if added:
            self._rebuild_list(keep_preview=True)
            self._emit_changed()
        else:
            self._refresh_preview()
        return added

    def add_media_files(self) -> None:
        chosen, _ = QFileDialog.getOpenFileNames(self, "Select photos or videos", "", MEDIA_FILTER)
        if chosen:
            self.add_paths([str(p) for p in chosen])

    def remove_selected(self) -> None:
        index = self.current_index()
        self.remove_at(index)

    def remove_at(self, index: int) -> None:
        if not (0 <= index < len(self._paths)):
            return
        del self._paths[index]
        if self._preview_index >= len(self._paths):
            self._preview_index = max(0, len(self._paths) - 1)
        self._rebuild_list(keep_preview=True)
        self._emit_changed()

    def clear_all(self) -> None:
        self._paths = []
        self._preview_index = 0
        self._rebuild_list()
        self._emit_changed()

    def current_index(self) -> int:
        row = self.grid.currentRow()
        return row if 0 <= row < len(self._paths) else self._preview_index

    def move_selected(self, delta: int) -> None:
        index = self.current_index()
        target = index + delta
        if not (0 <= index < len(self._paths)) or not (0 <= target < len(self._paths)):
            return
        path = self._paths.pop(index)
        self._paths.insert(target, path)
        self._preview_index = target
        self._rebuild_list(keep_preview=True, select_index=target)
        self._emit_changed()

    def select_index(self, index: int) -> None:
        self._preview_index = max(0, min(index, len(self._paths) - 1)) if self._paths else 0
        self._refresh_preview(select=True)

    # ------------------------------------------------------------- drag/drop
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
            self.add_paths([p for p in paths if p])
            event.acceptProposedAction()
            return
        super().dropEvent(event)

    # -------------------------------------------------------------- internals
    def _emit_changed(self) -> None:
        self.paths_changed.emit(self.get_media_paths())
        self._refresh_preview(select=True)

    def _rebuild_list(self, keep_preview: bool = False, select_index: int | None = None) -> None:
        self._paths = [p for p in self._paths if os.path.isfile(p)]
        if not keep_preview:
            self._preview_index = 0
        elif self._paths:
            self._preview_index = min(self._preview_index, len(self._paths) - 1)
        self.grid.blockSignals(True)
        self.grid.clear()
        for index, path in enumerate(self._paths):
            item = QListWidgetItem(f"{index + 1}. {os.path.basename(path)}")
            item.setIcon(QIcon(make_thumbnail(path)))
            item.setData(Qt.ItemDataRole.UserRole, path)
            item.setToolTip(path)
            self.grid.addItem(item)
        self.grid.blockSignals(False)
        chosen = select_index if select_index is not None else self._preview_index
        if self._paths and 0 <= chosen < len(self._paths):
            self.grid.setCurrentRow(chosen)
        self._refresh_preview()

    def _sync_from_list(self) -> None:
        ordered: list[str] = []
        for row in range(self.grid.count()):
            item = self.grid.item(row)
            path = item.data(Qt.ItemDataRole.UserRole) if item else None
            if path:
                ordered.append(str(path))
        if ordered and ordered != self._paths:
            current = self._paths[self._preview_index] if self._paths else None
            self._paths = ordered
            if current in ordered:
                self._preview_index = ordered.index(current)
            self._rebuild_list(keep_preview=True)
            self._emit_changed()

    def _on_current_changed(self, current: QListWidgetItem | None, _previous=None) -> None:
        if current is None:
            return
        row = self.grid.row(current)
        if 0 <= row < len(self._paths):
            self._preview_index = row
        self._refresh_preview()

    def _step_preview(self, step: int) -> None:
        if not self._paths:
            return
        self._preview_index = (self._preview_index + step) % len(self._paths)
        self.grid.setCurrentRow(self._preview_index)
        self._refresh_preview()

    def _refresh_preview(self, select: bool = False) -> None:
        count = len(self._paths)
        if count:
            self._preview_index = max(0, min(self._preview_index, count - 1))
        if select and count:
            self.grid.blockSignals(True)
            self.grid.setCurrentRow(self._preview_index)
            self.grid.blockSignals(False)
        if not count:
            self.preview_label.setText(
                "No media selected. Choose a folder or drop photos and videos here."
            )
            self.preview_label.setPixmap(QPixmap())
            self.preview_name.setText("")
            self.counter_label.setText("0 / 0")
            for button in (self.prev_button, self.next_button, self.left_button,
                           self.right_button, self.remove_button):
                button.setEnabled(False)
            return
        for button in (self.prev_button, self.next_button, self.left_button,
                       self.right_button, self.remove_button):
            button.setEnabled(count > 0)
        self.left_button.setEnabled(self._preview_index > 0)
        self.right_button.setEnabled(self._preview_index < count - 1)
        path = self._paths[self._preview_index]
        name = os.path.basename(path)
        self.counter_label.setText(f"{self._preview_index + 1} / {count}")
        if is_video(path):
            try:
                size = format_size(os.path.getsize(path))
            except OSError:
                size = "?"
            self.preview_label.setPixmap(QPixmap())
            self.preview_label.setText(f"🎬 {name}\nVideo · {size}\nIt will be uploaded with the post.")
            self.preview_name.setText(f"{name} (video)")
        else:
            pixmap = make_thumbnail(path, size=420)
            if pixmap.isNull():
                self.preview_label.setText(f"Could not preview {name}")
            else:
                self.preview_label.setText("")
                self.preview_label.setPixmap(pixmap)
            self.preview_name.setText(name)


def _MediaListIconSize():  # helper kept for readability in __init__
    from PySide6.QtCore import QSize

    return QSize(_THUMB_SIZE, _THUMB_SIZE)
