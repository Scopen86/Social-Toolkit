"""Selenium Chrome lifecycle extracted from the legacy Facebook tab.

Starting Chrome happens on a daemon thread so the window stays responsive;
``started``/``start_failed`` signals report back on the GUI thread. Cookie
login and cookie saving are ordinary callables meant to be submitted to the
:class:`~tools.app_core.task_runner.TaskRunner`.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, Signal

from lib.facebook_engine import login as fb_login
from lib.facebook_engine import save_cookies as fb_save_cookies


class BrowserManager(QObject):
    """Owns the single shared Selenium driver."""

    started = Signal()  # driver is ready (login not yet attempted)
    start_failed = Signal(str)
    closed = Signal()
    state_changed = Signal(bool)  # True while Chrome is running or starting

    def __init__(self, settings=None, log_bus=None, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.log_bus = log_bus
        self._driver: Any = None
        self._starting = False
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ API
    @property
    def driver(self):
        return self._driver

    @driver.setter
    def driver(self, value) -> None:
        with self._lock:
            self._driver = value

    @property
    def is_running(self) -> bool:
        return self._driver is not None

    @property
    def is_starting(self) -> bool:
        return self._starting

    def _log(self, message: str) -> None:
        if self.log_bus is not None:
            self.log_bus(message)

    def start(self) -> bool:
        """Launch Chrome in the background. Returns False if already busy."""
        with self._lock:
            if self._starting or self._driver is not None:
                return False
            self._starting = True
        self.state_changed.emit(True)
        self._log("Launching Chrome...")
        threading.Thread(
            target=self._launch, name="social-toolkit-chrome", daemon=True
        ).start()
        return True

    def login_callable(self) -> Callable[[], None]:
        """Return a task callable performing cookie login.

        Passes ``wait_for_verification=False`` so a missing/expired cookie
        file just logs guidance instead of blocking on ``input()`` (which
        would hang under ``pythonw`` with no console).
        """
        settings = self.settings

        def _login() -> None:
            fb_login(
                self.driver,
                self.log_bus,
                settings.cookies_file,
                False,
            )

        return _login

    def save_cookies_callable(self, cookies_path: str | None = None) -> Callable[[], None]:
        path = cookies_path or (self.settings.cookies_file if self.settings else "")

        def _save() -> None:
            fb_save_cookies(self.driver, path, self.log_bus)

        return _save

    def close(self) -> None:
        """Quit Chrome if running; safe to call from any thread."""
        driver = None
        with self._lock:
            driver, self._driver = self._driver, None
            self._starting = False
        if driver is not None:
            try:
                driver.quit()
            except Exception as exc:
                self._log(f"ERROR closing browser: {exc}")
            self._log("Browser closed.")
            self.closed.emit()
        self.state_changed.emit(False)

    # ------------------------------------------------------------- internals
    def _launch(self) -> None:
        try:
            from selenium import webdriver
            from selenium.webdriver.chrome.options import Options

            driver = webdriver.Chrome(options=Options())
            driver.maximize_window()
        except Exception as exc:
            with self._lock:
                self._starting = False
            self.start_failed.emit(str(exc))
            self.state_changed.emit(False)
            return
        with self._lock:
            self._driver = driver
            self._starting = False
        self.started.emit()
        self.state_changed.emit(True)
