"""Small layout helpers shared by pages."""

from __future__ import annotations

from PySide6.QtCore import QSize, QTimer
from PySide6.QtWidgets import QFrame, QLabel, QScrollArea, QVBoxLayout, QWidget


class _ScrollHost(QWidget):
    """Wrapper that keeps a scroll page as tall as it really needs to be.

    Child widgets such as text views and trees report generous *preferred*
    size hints (hundreds of pixels tall) even when empty.  ``QScrollArea``
    sizes a resizable page from ``heightForWidth``/``sizeHint``, which would
    add a lot of dead scroll space below the last card.  Reporting the
    layout's minimum height for the given width instead keeps the scroll
    range equal to the content that is actually required, and - unlike
    mutating minimum sizes during layout events - does not re-enter the
    layout machinery while a distribution is in progress.
    """

    def _required_height(self, width: int) -> int:
        layout = self.layout()
        if layout is None:
            return 1
        return layout.totalMinimumHeightForWidth(max(width, layout.minimumSize().width()))

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        layout = self.layout()
        if layout is None:
            return QSize(1, 1)
        width = max(self.width(), layout.minimumSize().width())
        return QSize(layout.minimumSize().width(), self._required_height(width))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        # The default (layout minimum at the minimum width, using preferred
        # heights for height-for-width items) is far taller than what the
        # current width needs, and the viewport layout enforces it as a hard
        # floor - that was the dead scroll space.  Report the width-aware
        # minimum instead; _PageScrollArea keeps the height in step.
        return self.sizeHint()

    def heightForWidth(self, width: int) -> int:  # noqa: N802 (Qt API)
        return self._required_height(width)


class _PageScrollArea(QScrollArea):
    """Scroll area that re-fits its widget when the viewport width changes.

    ``QScrollArea`` sizes a resizable widget once (often while the page is
    still hidden in the stack, at a provisional width) and then does not
    shrink it again when the real width turns out wider, leaving dead
    scroll space below the last card.  Re-fitting deferred via a zero timer
    keeps the correction outside any layout distribution in progress.
    """

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt API)
        super().resizeEvent(event)
        QTimer.singleShot(0, self, self._fit_widget)

    def _fit_widget(self) -> None:
        widget = self.widget()
        if widget is None:
            return
        target = max(self.viewport().height(), widget.heightForWidth(self.viewport().width()))
        if widget.height() != target:
            widget.resize(widget.width(), target)


def make_card(title: str | None = None) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(12, 12, 12, 12)
    layout.setSpacing(8)
    if title:
        heading = QLabel(title)
        heading.setObjectName("cardTitle")
        layout.addWidget(heading)
    return frame, layout


def page_title(text: str, subtitle: str | None = None) -> QWidget:
    widget = QWidget()
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(2)
    title = QLabel(text)
    title.setObjectName("pageTitle")
    layout.addWidget(title)
    if subtitle:
        hint = QLabel(subtitle)
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
    return widget


def scrollable(content: QWidget) -> QScrollArea:
    host = _ScrollHost()
    host_layout = QVBoxLayout(host)
    host_layout.setContentsMargins(0, 0, 0, 0)
    host_layout.setSpacing(0)
    host_layout.addWidget(content, stretch=1)
    area = _PageScrollArea()
    area.setObjectName("pageScroll")
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidget(host)
    return area


def field_row(label: str, widget: QWidget) -> tuple[QLabel, QWidget]:
    text = QLabel(label)
    text.setFixedWidth(150)
    return text, widget
