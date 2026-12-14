"""Thread-safe structured log stream shared by every page and worker task.

The bus is a ``QObject`` with one signal, so workers on background threads can
log freely and the activity drawer (in the GUI thread) receives entries via a
queued connection. The bus itself is callable (``log_bus("msg")`` logs at INFO)
so it can be handed straight to ``lib/`` functions that expect a plain
``log=callable``.
"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QObject, Signal

LEVEL_INFO = "INFO"
LEVEL_SUCCESS = "SUCCESS"
LEVEL_WARN = "WARN"
LEVEL_ERROR = "ERROR"

LEVELS = (LEVEL_INFO, LEVEL_SUCCESS, LEVEL_WARN, LEVEL_ERROR)


class LogBus(QObject):
    """Broadcasts ``(level, message, timestamp)`` for every log line."""

    message = Signal(str, str, str)  # level, text, "HH:MM:SS"

    def emit(self, level: str, text: object) -> None:
        if text is None:
            return
        message = str(text)
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.message.emit(level, message, timestamp)

    def info(self, text: object) -> None:
        self.emit(LEVEL_INFO, text)

    def success(self, text: object) -> None:
        self.emit(LEVEL_SUCCESS, text)

    def warn(self, text: object) -> None:
        self.emit(LEVEL_WARN, text)

    warning = warn

    def error(self, text: object) -> None:
        self.emit(LEVEL_ERROR, text)

    def __call__(self, text: object) -> None:
        self.info(text)
