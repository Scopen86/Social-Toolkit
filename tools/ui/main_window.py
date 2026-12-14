"""Main window: sidebar navigation, persistent top bar, activity drawer."""

from __future__ import annotations

import subprocess

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from tools.app_core.app_settings import AppSettings
from tools.app_core.browser_manager import BrowserManager
from tools.app_core.context import AppContext
from tools.app_core.log_bus import LogBus
from tools.app_core.task_runner import TaskRunner
from tools.ui.pages.dashboard_page import DashboardPage
from tools.ui.pages.deal_watch_page import DealWatchPage
from tools.ui.pages.discord_page import DiscordPage
from tools.ui.pages.post_actions_page import PostActionsPage
from tools.ui.pages.repost_page import RepostPage
from tools.ui.pages.settings_page import SettingsPage
from tools.ui.theme import apply_theme, tokens_for
from tools.ui.widgets.activity_drawer import ActivityDrawer

PAGE_DEFS = (
    ("Dashboard", "Dashboard"),
    ("Repost", "Repost"),
    ("Post Actions", "Post Actions"),
    ("Deal Watch", "Deal Watch"),
    ("Discord", "Discord"),
    ("Settings", "Settings"),
)


class MainWindow(QMainWindow):
    """Sidebar + top status bar + stacked pages + activity drawer."""

    def __init__(self, settings: AppSettings | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Social Toolkit")
        self.setMinimumSize(900, 700)
        self.resize(1240, 860)

        self.settings = settings or AppSettings()
        self.logs = LogBus(self)
        self.tasks = TaskRunner(self.logs, self)
        self.browser = BrowserManager(self.settings, self.logs, self)
        self.ctx = AppContext(
            settings=self.settings,
            logs=self.logs,
            tasks=self.tasks,
            browser=self.browser,
            navigate=self.navigate_to,
            on_settings_saved=self._on_settings_saved,
            on_theme_changed=self._apply_theme,
        )

        central = QWidget()
        central.setObjectName("appRoot")
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.setCentralWidget(central)

        # -------------------------------------------------------------- sidebar
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(198)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(10, 14, 10, 14)
        side_layout.setSpacing(6)
        brand = QLabel("Social Toolkit")
        brand.setObjectName("pageTitle")
        side_layout.addWidget(brand)
        self.nav_list = QListWidget()
        self.nav_list.setObjectName("navList")
        self.nav_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for _key, label in PAGE_DEFS:
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, label)
            self.nav_list.addItem(item)
        self.nav_list.currentItemChanged.connect(self._on_nav_changed)
        side_layout.addWidget(self.nav_list, stretch=1)
        root.addWidget(sidebar)

        # ----------------------------------------------------------- main column
        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)

        topbar = QFrame()
        topbar.setObjectName("topbar")
        top = QHBoxLayout(topbar)
        top.setContentsMargins(10, 8, 10, 8)
        top.setSpacing(5)
        self.start_button = QPushButton("Start")
        self.start_button.setToolTip("Start Chrome and log in with saved cookies")
        self.start_button.clicked.connect(self.start_browser)
        top.addWidget(self.start_button)
        self.close_button = QPushButton("Close")
        self.close_button.setToolTip("Close Chrome and stop the current task")
        self.close_button.clicked.connect(self.close_browser)
        self.close_button.setEnabled(False)
        top.addWidget(self.close_button)
        self.save_cookies_button = QPushButton("Cookies")
        self.save_cookies_button.setToolTip("Save the current Chrome session cookies to disk")
        self.save_cookies_button.clicked.connect(self.save_cookies_now)
        self.save_cookies_button.setEnabled(False)
        top.addWidget(self.save_cookies_button)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setToolTip("Cancel the running task and clear the queue")
        self.cancel_button.setObjectName("dangerButton")
        self.cancel_button.clicked.connect(self.tasks.cancel)
        self.cancel_button.setEnabled(False)
        top.addWidget(self.cancel_button)
        top.addStretch(1)
        self.status_pill = QLabel("Disconnected")
        self.status_pill.setObjectName("statusPill")
        self.status_pill.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        top.addWidget(self.status_pill)
        self.status_label = QLabel("Ready")
        self.status_label.setWordWrap(True)
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.status_label.setMinimumWidth(0)
        top.addWidget(self.status_label, stretch=1)
        column.addWidget(topbar)

        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        column.addWidget(self.stack, stretch=1)

        self.pages: dict[str, QWidget] = {}
        self._add_page("Dashboard", DashboardPage(self.ctx))
        self._add_page("Repost", RepostPage(self.ctx))
        self._add_page("Post Actions", PostActionsPage(self.ctx))
        self._add_page("Deal Watch", DealWatchPage(self.ctx))
        self._add_page("Discord", DiscordPage(self.ctx))
        self._add_page("Settings", SettingsPage(self.ctx))
        self.nav_list.setCurrentRow(0)
        self.stack.setCurrentIndex(0)

        self.drawer = ActivityDrawer(self.logs, self.tasks, self)
        drawer_frame = QFrame()
        drawer_frame.setObjectName("topbar")
        drawer_layout = QVBoxLayout(drawer_frame)
        drawer_layout.setContentsMargins(10, 6, 10, 10)
        drawer_layout.addWidget(self.drawer)
        column.addWidget(drawer_frame)

        root.addLayout(column, stretch=1)

        # ---------------------------------------------------------------- wiring
        self.tokens = tokens_for(self.settings.theme)
        self.browser.started.connect(self._on_browser_started)
        self.browser.start_failed.connect(self._on_browser_start_failed)
        self.browser.closed.connect(lambda: self._refresh_browser_buttons())
        self.browser.state_changed.connect(lambda _running: self._refresh_browser_buttons())
        self.tasks.queue_changed.connect(self._on_queue_changed)
        self.tasks.status_changed.connect(self.status_label.setText)
        self.tasks.shutdown_ready.connect(self._shutdown_pc)
        self._refresh_browser_buttons()
        self.status_label.setText("Ready")

    def _add_page(self, name: str, page: QWidget) -> None:
        self.pages[name] = page
        self.stack.addWidget(page)

    # --------------------------------------------------------------------- theme
    def apply_initial_theme(self, app) -> None:
        self._apply_theme(self.settings.theme, app=app)

    def _apply_theme(self, mode: str, app=None) -> None:
        from PySide6.QtWidgets import QApplication

        application = app or QApplication.instance()
        if application is not None:
            self.tokens = apply_theme(application, mode)
            self.ctx._theme_tokens = self.tokens
        self._refresh_status_pill()

    # ---------------------------------------------------------------- navigation
    def navigate_to(self, name: str) -> None:
        page = self.pages.get(name)
        if page is None:
            return
        self.stack.setCurrentWidget(page)
        for row in range(self.nav_list.count()):
            item = self.nav_list.item(row)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == name:
                self.nav_list.setCurrentRow(row)
                break

    def _on_nav_changed(self, current: QListWidgetItem | None, _previous=None) -> None:
        if current is None:
            return
        name = current.data(Qt.ItemDataRole.UserRole)
        page = self.pages.get(str(name))
        if page is not None and self.stack.currentWidget() is not page:
            self.stack.setCurrentWidget(page)

    # ------------------------------------------------------------------- browser
    def start_browser(self) -> None:
        if self.browser.is_running or self.browser.is_starting:
            return
        self.start_button.setEnabled(False)
        self.status_label.setText("Starting browser...")
        self._refresh_status_pill()
        self.browser.start()

    def close_browser(self) -> None:
        self.tasks.cancel()
        self.browser.close()
        self.logs("Browser closed.")
        self.status_label.setText("Browser closed")

    def save_cookies_now(self) -> None:
        if not self.ctx.require_browser(self, "saving cookies"):
            return
        import time as _time

        stamp = _time.strftime("%H:%M:%S")
        self.tasks.submit(
            "Save cookies",
            self.browser.save_cookies_callable(),
            success_status=f"Cookies saved at {stamp}",
            requires_browser=True,
        )

    def _on_browser_started(self) -> None:
        self.logs("Chrome browser started.")
        self.status_label.setText("Browser ready")
        self.tasks.submit(
            "Facebook cookie login",
            self.browser.login_callable(),
            success_status="Cookie login finished",
            requires_browser=True,
        )
        self._refresh_browser_buttons()

    def _on_browser_start_failed(self, error: str) -> None:
        self.logs(f"ERROR: Could not start browser: {error}")
        self.status_label.setText("Browser start failed")
        QMessageBox.warning(self, "Browser error", error)
        self._refresh_browser_buttons()

    def _refresh_browser_buttons(self) -> None:
        running = self.browser.is_running
        starting = self.browser.is_starting
        self.start_button.setEnabled(not running and not starting)
        self.close_button.setEnabled(running)
        self.save_cookies_button.setEnabled(running)
        self._refresh_status_pill()

    def _refresh_status_pill(self) -> None:
        tokens = self.tokens or tokens_for("dark")
        if self.browser.is_running:
            text, color = "Connected", tokens.get("success", "#3fb950")
        elif self.browser.is_starting:
            text, color = "Starting…", tokens.get("warn", "#d29922")
        else:
            text, color = "Offline", tokens.get("danger", "#f85149")
        self.status_pill.setText(text)
        self.status_pill.setStyleSheet(
            f"background-color: {color}; color: #ffffff; border-radius: 9px; "
            "padding: 3px 10px; font-weight: 700; font-size: 12px;"
        )

    def _on_queue_changed(self, pending: list, current: str) -> None:
        self.cancel_button.setEnabled(bool(current or pending))

    # ----------------------------------------------------------------- shutdown
    def _shutdown_pc(self) -> None:
        self.tasks.set_shutdown_when_done(False)
        message = (
            "All tasks finished. Shutting down in 60 seconds "
            "(run 'shutdown /a' to cancel)."
        )
        self.logs(message)
        self.status_label.setText("Shutting down in 60 seconds")
        try:
            subprocess.run(
                [
                    "shutdown.exe", "/s", "/t", "60", "/c",
                    "Social Toolkit finished; shutdown in 60s. Run shutdown /a to cancel.",
                ],
                check=False,
            )
        except Exception as exc:
            self.logs(f"ERROR: could not schedule shutdown: {exc}")

    # ------------------------------------------------------------------ settings
    def _on_settings_saved(self) -> None:
        repost = self.pages.get("Repost")
        if hasattr(repost, "refresh_settings"):
            repost.refresh_settings()
        deal = self.pages.get("Deal Watch")
        if hasattr(deal, "refresh_settings"):
            deal.refresh_settings()
        post_actions = self.pages.get("Post Actions")
        if hasattr(post_actions, "refresh_settings"):
            post_actions.refresh_settings()
        discord = self.pages.get("Discord")
        if hasattr(discord, "refresh_settings"):
            discord.refresh_settings()
        dashboard = self.pages.get("Dashboard")
        if hasattr(dashboard, "refresh"):
            dashboard.refresh()

    # --------------------------------------------------------------------- close
    def closeEvent(self, event) -> None:  # noqa: N802
        self.tasks.cancel()
        self.tasks.shutdown()
        self.browser.close()
        super().closeEvent(event)
