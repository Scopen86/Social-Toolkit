"""Unified single-group and multi-group repost page."""

from __future__ import annotations

import os
import re
import time

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from lib.facebook_engine import post_to_group
from lib.group_classifier import classify_consolidated_pair
from lib.groups_db import upsert_group
from lib.upload_log import (
    DEFAULT_FAILURE_LOG,
    clear_upload_failures,
    load_failed_uploads,
    log_upload_failure,
)
from tools.ui.pages._common import make_card, page_title, scrollable
from tools.ui.widgets.flow_layout import FlowRow
from tools.ui.widgets.group_picker import GroupPicker, group_slug_from_link
from tools.ui.widgets.media_composer import MediaComposer
from tools.ui.widgets.path_picker import PathPicker


def _clean_group_name(value: str) -> str:
    name = re.sub(r"^\(\d+\+?\)\s*", "", (value or "").strip())
    for suffix in (" | Facebook", " - Facebook", " | Meta", " - Meta"):
        if name.endswith(suffix):
            name = name[: -len(suffix)].strip()
    lowered = name.casefold()
    if "log into facebook" in lowered or "đăng nhập facebook" in lowered:
        raise RuntimeError(
            "Facebook is not logged in. Log in first, then add the group link."
        )
    if lowered in {"", "facebook", "log in to facebook"}:
        return ""
    return name


class RepostPage(QWidget):
    """Post to one group by URL, or repost to many groups from the picker."""

    def __init__(self, ctx) -> None:
        super().__init__()
        self.ctx = ctx
        settings = ctx.settings

        content = QWidget()
        outer = QVBoxLayout(content)
        outer.setContentsMargins(16, 16, 16, 16)
        outer.setSpacing(12)
        outer.addWidget(page_title(
            "Repost",
            "Single-group quick post or multi-group repost from the groups database.",
        ))

        mode_row = FlowRow(self)
        mode_row.flow.setSpacing(12)
        self.mode_multi = QRadioButton("Multi-group (database)")
        self.mode_single = QRadioButton("Single group URL")
        self.mode_multi.setChecked(True)
        self.mode_multi.toggled.connect(self._on_mode_changed)
        mode_row.add(self.mode_multi)
        mode_row.add(self.mode_single)
        outer.addWidget(mode_row)

        self.single_row = QWidget()
        single_layout = QHBoxLayout(self.single_row)
        single_layout.setContentsMargins(0, 0, 0, 0)
        single_layout.addWidget(QLabel("Group URL:"))
        self.group_url_edit = QLineEdit()
        self.group_url_edit.setPlaceholderText("https://www.facebook.com/groups/<group>/")
        single_layout.addWidget(self.group_url_edit, stretch=1)
        self.single_row.setVisible(False)
        outer.addWidget(self.single_row)

        splitter = QSplitter()
        from PySide6.QtCore import Qt

        splitter.setOrientation(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)

        groups_card, groups_layout = make_card("Groups")
        self.group_picker = GroupPicker(ctx.logs, self)
        groups_layout.addWidget(self.group_picker, stretch=1)
        splitter.addWidget(groups_card)

        compose_card, compose_layout = make_card("Post content")
        self.content_path_picker = PathPicker("Content file:")
        self.content_path_picker.set_text(settings.repost_content_file)
        self.content_path_picker.changed.connect(
            lambda _t: setattr(settings, "repost_content_file", self.content_path_picker.text())
        )
        compose_layout.addWidget(self.content_path_picker)
        self.content_edit = QPlainTextEdit()
        self.content_edit.setMinimumHeight(70)
        compose_layout.addWidget(self.content_edit, stretch=1)

        content_buttons = QHBoxLayout()
        load_button = QPushButton("Load file")
        load_button.clicked.connect(lambda: self.load_content_file(show_errors=True))
        content_buttons.addWidget(load_button)
        save_button = QPushButton("Save file")
        save_button.clicked.connect(self.save_content_file)
        content_buttons.addWidget(save_button)
        content_buttons.addStretch(1)
        compose_layout.addLayout(content_buttons)

        self.media_folder_picker = PathPicker("Media folder:", mode="directory")
        self.media_folder_picker.set_text(settings.image_dir)
        self.media_folder_picker.changed.connect(self._on_media_folder_changed)
        compose_layout.addWidget(self.media_folder_picker)

        self.media_composer = MediaComposer(self)
        compose_layout.addWidget(self.media_composer, stretch=1)
        splitter.addWidget(compose_card)
        splitter.setSizes([320, 460])
        outer.addWidget(splitter, stretch=1)

        action_row = FlowRow(self)
        action_row.flow.setSpacing(8)
        self.post_button = QPushButton("Post to selected groups")
        self.post_button.setObjectName("primaryButton")
        self.post_button.clicked.connect(self.start_post)
        action_row.add(self.post_button)
        self.retry_button = QPushButton("Retry failed")
        self.retry_button.clicked.connect(self.repost_failed)
        action_row.add(self.retry_button)
        self.failure_log_button = QPushButton("Open failure log")
        self.failure_log_button.clicked.connect(self.open_failure_log)
        action_row.add(self.failure_log_button)

        self.group_picker.add_group_requested.connect(self.add_group_link)
        self.group_picker.set_groups_db(settings.groups_db)
        self.media_composer.load_from_folder(settings.image_dir)
        self.load_content_file(show_errors=False)

        scroll = scrollable(content)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page_layout = QVBoxLayout(self)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(0)
        page_layout.addWidget(scroll, stretch=1)

        footer = QFrame()
        footer.setObjectName("footer")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(16, 8, 16, 10)
        footer_layout.addWidget(action_row)
        page_layout.addWidget(footer)

    # ------------------------------------------------------------------ mode
    def _on_mode_changed(self) -> None:
        single = self.mode_single.isChecked()
        self.single_row.setVisible(single)
        self.post_button.setText("Post to group" if single else "Post to selected groups")

    @property
    def is_single_mode(self) -> bool:
        return self.mode_single.isChecked()

    # --------------------------------------------------------------- settings
    def refresh_settings(self) -> None:
        settings = self.ctx.settings
        if self.group_picker.groups_db() != settings.groups_db:
            self.group_picker.set_groups_db(settings.groups_db)
        self.content_path_picker.set_text(settings.repost_content_file)
        if self.media_folder_picker.text() != settings.image_dir:
            self.media_folder_picker.set_text(settings.image_dir)
            self.media_composer.load_from_folder(settings.image_dir)

    def reload_groups(self) -> None:
        self.group_picker.reload()

    def _on_media_folder_changed(self, path: str) -> None:
        self.ctx.settings.image_dir = path
        self.media_composer.load_from_folder(path)

    # ---------------------------------------------------------------- content
    def load_content_file(self, show_errors: bool = True) -> None:
        path = self.content_path_picker.text()
        if not path or not os.path.isfile(path):
            if show_errors:
                QMessageBox.warning(self, "Content file not found", f"Choose an existing content file:\n{path}")
            return
        try:
            content = open(path, encoding="utf-8").read()
        except OSError as exc:
            if show_errors:
                QMessageBox.warning(self, "Could not load content", str(exc))
            return
        self.content_edit.setPlainText(content)
        self.ctx.logs(f"Loaded post content from {path}")

    def save_content_file(self) -> bool:
        path = self.content_path_picker.text()
        if not path:
            QMessageBox.warning(self, "Content file missing", "Choose a content file path first.")
            return False
        self.ctx.settings.repost_content_file = path
        try:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            with open(path, "w", encoding="utf-8") as file:
                file.write(self.content_edit.toPlainText())
        except OSError as exc:
            QMessageBox.warning(self, "Could not save content", str(exc))
            return False
        self.ctx.logs(f"Saved post content to {path}")
        self.ctx.tasks.set_status("Content saved")
        return True

    # ------------------------------------------------------------------- misc
    def open_failure_log(self) -> None:
        if not os.path.isfile(DEFAULT_FAILURE_LOG):
            QMessageBox.information(self, "Failure log", "No failed uploads have been logged yet.")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(DEFAULT_FAILURE_LOG))

    # ---------------------------------------------------------------- posting
    def start_post(self) -> None:
        if self.is_single_mode:
            self._post_single()
        else:
            links = self.group_picker.selected_urls()
            if not links:
                QMessageBox.warning(self, "No groups", "Select at least one group from the database first.")
                return
            self._start_repost(links)

    def _post_single(self) -> None:
        url = self.group_url_edit.text().strip()
        content = self.content_edit.toPlainText().strip()
        if not url or not content:
            QMessageBox.warning(self, "Missing data", "Enter a group URL and post content.")
            return
        if not self.ctx.require_browser(self, "posting to a group"):
            return
        media = self.media_composer.get_media_paths()
        driver_holder = self.ctx.browser

        def task():
            post_to_group(driver_holder.driver, url, content, media, self.ctx.logs)

        self.ctx.tasks.submit(
            "Post to group", task, success_status="Post finished", requires_browser=True
        )

    def repost_failed(self) -> None:
        try:
            failures = load_failed_uploads()
        except OSError as exc:
            QMessageBox.warning(self, "Failure log", str(exc))
            return
        if not failures:
            QMessageBox.information(self, "Repost failed groups", "No failed uploads are logged.")
            return
        links = [failure["link"] for failure in failures]
        preview = "\n".join(f"• {failure['name'] or failure['link']}" for failure in failures[:10])
        if len(failures) > 10:
            preview += f"\n… and {len(failures) - 10} more"
        if QMessageBox.question(
            self, "Repost to failed groups",
            f"Repost the current content to {len(links)} failed group"
            f"{'s' if len(links) != 1 else ''}?\n\n{preview}\n\n"
            "Groups are removed from the failure log when the repost succeeds.",
        ) != QMessageBox.StandardButton.Yes:
            return
        self.mode_single.setChecked(False)
        self._start_repost(links)

    def _start_repost(self, links: list[str]) -> None:
        if not self.ctx.require_browser(self, "reposting"):
            return
        source = f"{len(links)} group{'s' if len(links) != 1 else ''}"
        content = self.content_edit.toPlainText()
        if not content.strip():
            QMessageBox.warning(self, "Empty input", "The post content must not be empty.")
            return
        if not self.save_content_file():
            return
        media = self.media_composer.get_media_paths()
        db_groups = { (row.get("url") or "").casefold(): row.get("name") or "" for row in self.group_picker.groups() }
        browser = self.ctx.browser
        runner = self.ctx.tasks
        log = self.ctx.logs

        def task():
            total = len(links)
            successes = 0
            failures = 0
            succeeded_links: list[str] = []
            for index, link in enumerate(links, start=1):
                runner.raise_if_cancelled()
                runner.set_status(f"Reposting group {index}/{total}")
                log(f"Posting to group {index}/{total}: {link}")
                try:
                    post_to_group(browser.driver, link, content, media, log)
                    successes += 1
                    succeeded_links.append(link)
                except Exception as exc:
                    if runner.is_cancelled():
                        raise
                    failures += 1
                    name = db_groups.get((link or "").casefold(), "")
                    try:
                        log_upload_failure(link, exc, name)
                    except OSError as log_exc:
                        log(f"ERROR: could not write failure log: {log_exc}")
                    log(f"ERROR posting to {link}: {exc}")
            if succeeded_links:
                try:
                    removed = clear_upload_failures(succeeded_links)
                    if removed:
                        log(
                            f"Removed {removed} failure log entr"
                            f"{'y' if removed == 1 else 'ies'} for successful reposts."
                        )
                except OSError as log_exc:
                    log(f"ERROR: could not update failure log: {log_exc}")
            log(f"Repost complete: {successes} succeeded, {failures} failed of {total}.")
            if failures:
                log(f"Failed uploads logged to: {DEFAULT_FAILURE_LOG}")
            return {"successes": successes, "failures": failures}

        self.ctx.tasks.submit(
            f"Repost to {source}",
            task,
            success_status=f"Repost finished ({source})",
            requires_browser=True,
        )

    # -------------------------------------------------------------- add group
    def add_group_link(self, url: str) -> None:
        if not self.ctx.require_browser(self, "fetching the group name"):
            return
        slug = group_slug_from_link(url)
        db_path = self.ctx.settings.groups_db
        browser = self.ctx.browser
        runner = self.ctx.tasks

        def wait_for_name(driver) -> str:
            from selenium.webdriver.common.by import By

            deadline = time.time() + 20
            while time.time() < deadline:
                runner.raise_if_cancelled()
                cleaned = _clean_group_name(driver.title)
                if cleaned:
                    return cleaned
                try:
                    for heading in driver.find_elements(By.CSS_SELECTOR, "h1"):
                        cleaned = _clean_group_name(heading.text)
                        if cleaned:
                            return cleaned
                except Exception:
                    pass
                try:
                    meta = driver.find_element(
                        By.CSS_SELECTOR, 'meta[property="og:title"]'
                    )
                    cleaned = _clean_group_name(meta.get_attribute("content") or "")
                    if cleaned:
                        return cleaned
                except Exception:
                    pass
                time.sleep(0.5)
            raise RuntimeError(
                "Could not read the group name. Make sure the link opens a group "
                "you can access and that Facebook is logged in."
            )

        def task():
            runner.raise_if_cancelled()
            driver = browser.driver
            driver.get(url)
            name = wait_for_name(driver)
            runner.raise_if_cancelled()
            category, subcategory = classify_consolidated_pair(slug, name)
            _group_id, created = upsert_group(
                db_path, slug=slug, name=name, url=url,
                category=category, subcategory=subcategory,
            )
            self.ctx.logs(
                f"{'Added' if created else 'Updated'} group in database: {name} ({category})"
            )
            return {"url": url, "name": name, "created": created}

        def on_success(result) -> None:
            if isinstance(result, dict):
                self.group_picker.handle_group_added(result.get("url", ""))

        self.ctx.tasks.submit(
            f"Add group {slug}", task, on_success=on_success, requires_browser=True,
            success_status=lambda r: (
                f"{'Added' if r.get('created') else 'Updated'} group: {r.get('name', '')}"
                if isinstance(r, dict) else "Group added"
            ),
        )
