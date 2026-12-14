"""Shared application context handed to every page."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from PySide6.QtWidgets import QMessageBox, QWidget

from tools.app_core.app_settings import AppSettings
from tools.app_core.browser_manager import BrowserManager
from tools.app_core.log_bus import LogBus
from tools.app_core.task_runner import TaskRunner


@dataclass
class AppContext:
    settings: AppSettings
    logs: LogBus
    tasks: TaskRunner
    browser: BrowserManager
    navigate: Callable[[str], None] | None = None
    on_settings_saved: Callable[[], None] | None = None
    on_theme_changed: Callable[[str], None] | None = None
    _theme_tokens: dict = field(default_factory=dict, repr=False)

    @property
    def log(self) -> LogBus:
        """Plain ``log(message)`` callable for ``lib/`` helpers."""
        return self.logs

    def require_browser(self, parent: QWidget | None = None, action: str = "this action") -> bool:
        """Warn and return False when Chrome is not running."""
        if self.browser.is_running:
            return True
        if self.browser.is_starting:
            QMessageBox.information(
                parent, "Browser starting", "Chrome is still starting. Try again in a moment."
            )
        else:
            QMessageBox.warning(
                parent,
                "Browser not started",
                f"Start the browser first (top bar), then retry {action}.",
            )
        return False
