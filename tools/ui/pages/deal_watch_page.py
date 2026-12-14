"""Deal watch: scan settings, shared group picker, run and report tools."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from lib.deal_scraper import DEFAULT_MAX_POSTS
from lib.groups_db import load_group_urls
from tools.facebook_group_repost import deal_report
from tools.facebook_group_repost.deal_watch import run_deal_watch
from tools.facebook_group_repost.recheck_deals import (
    _backfill_product_keys,
    _categorize_products,
    _sanitize_prices,
)
from tools.ui.pages._common import make_card, page_title, scrollable
from tools.ui.widgets.flow_layout import FlowRow
from tools.ui.widgets.group_picker import GroupPicker

_MODEL_VALUES = (
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash-lite",
    "gemma-4-31b-it",
    "gemma-4-26b-a4b-it",
)


class DealWatchPage(QWidget):
    """Good-deal pipeline controls (scrape -> baseline -> ntfy alert)."""

    def __init__(self, ctx) -> None:
        super().__init__()
        self.ctx = ctx
        settings = ctx.settings

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        layout.addWidget(page_title(
            "Deal Watch",
            "Scrape group feeds, baseline prices and get an ntfy ping for good deals. Prices are VND.",
        ))

        # ------------------------------------------------------------ settings
        card, body = make_card("1. Scan settings")
        form = QVBoxLayout()
        form.setSpacing(6)

        def row(label: str, widget: QWidget, *, stretch: bool = True) -> None:
            holder = QHBoxLayout()
            text = QLabel(label)
            text.setFixedWidth(150)
            holder.addWidget(text)
            if stretch:
                holder.addWidget(widget, stretch=1)
            else:
                holder.addWidget(widget)
                holder.addStretch(1)
            form.addLayout(holder)

        self.ntfy_edit = QLineEdit(settings.ntfy_topic)
        row("ntfy topic:", self.ntfy_edit)
        self.max_posts_spin = QSpinBox()
        self.max_posts_spin.setRange(1, 100000)
        self.max_posts_spin.setMaximumWidth(160)
        self.max_posts_spin.setValue(int(settings.deal_max_posts or DEFAULT_MAX_POSTS))
        row("Max posts / group:", self.max_posts_spin, stretch=False)
        self.search_edit = QLineEdit(settings.deal_search_query)
        row("Search query:", self.search_edit)
        self.marketplace_check = QCheckBox("Also scrape Marketplace")
        self.marketplace_check.setToolTip("Also search Facebook Marketplace for the query")
        self.marketplace_check.setChecked(bool(settings.deal_marketplace))
        form.addWidget(self.marketplace_check)
        self.use_llm_check = QCheckBox("Use Gemma 4 pass")
        self.use_llm_check.setToolTip(
            "Run the batched Gemma 4 classification pass (requires GEMINI_API_KEY)"
        )
        self.use_llm_check.setChecked(bool(settings.deal_use_llm))
        form.addWidget(self.use_llm_check)
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.model_combo.setMinimumContentsLength(14)
        self.model_combo.setMaximumWidth(320)
        self.model_combo.addItems(list(_MODEL_VALUES))
        self.model_combo.setCurrentText(settings.deal_model or _MODEL_VALUES[0])
        row("LLM model:", self.model_combo, stretch=False)
        body.addLayout(form)
        layout.addWidget(card)

        # --------------------------------------------------------------- groups
        card2, body2 = make_card("2. Groups to scan")
        self.group_picker = GroupPicker(ctx.logs, self)
        body2.addWidget(self.group_picker, stretch=1)
        bottom = QHBoxLayout()
        self.all_groups_check = QCheckBox("Scan ALL groups")
        bottom.addWidget(self.all_groups_check)
        hint = QLabel("Uses the saved Facebook login. Posts with ib/pm, Shopee links, or too few comments are skipped.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        bottom.addWidget(hint, stretch=1)
        body2.addLayout(bottom)
        layout.addWidget(card2, stretch=1)

        # ------------------------------------------------------------ run/report
        card3, body3 = make_card("3. Data tools")
        run_row = FlowRow(self)
        run_row.flow.setSpacing(8)
        start_button = QPushButton("▶ Start deal watch")
        start_button.setObjectName("primaryButton")
        start_button.clicked.connect(self.start_deal_watch)
        run_row.add(start_button)
        run_row.add(QLabel("Sort report by:"))
        self.sort_combo = QComboBox()
        self.sort_combo.addItems(["median", "samples", "deals", "name"])
        run_row.add(self.sort_combo)
        report_button = QPushButton("Open deal report")
        report_button.clicked.connect(self.open_deal_report)
        run_row.add(report_button)

        tools_row = FlowRow(self)
        tools_row.flow.setSpacing(8)
        recheck_button = QPushButton("Recheck keys & specs")
        recheck_button.clicked.connect(
            lambda: self._run_deal_maintenance("Recheck keys & specs", _backfill_product_keys)
        )
        tools_row.add(recheck_button)
        flag_button = QPushButton("Flag bad prices")
        flag_button.clicked.connect(
            lambda: self._run_deal_maintenance("Flag bad prices", _sanitize_prices)
        )
        tools_row.add(flag_button)
        categorize_button = QPushButton("Categorize products (LLM)")
        categorize_button.clicked.connect(self._categorize_deal_products)
        tools_row.add(categorize_button)
        body3.addWidget(tools_row)
        layout.addWidget(card3)

        self.group_picker.set_groups_db(settings.groups_db)

        scroll = scrollable(content)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll, stretch=1)

        footer = QFrame()
        footer.setObjectName("footer")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(16, 8, 16, 10)
        footer_layout.addWidget(run_row)
        outer.addWidget(footer)

    # ----------------------------------------------------------------- settings
    def refresh_settings(self) -> None:
        settings = self.ctx.settings
        self.group_picker.set_groups_db(settings.groups_db)
        self.ntfy_edit.setText(settings.ntfy_topic)
        try:
            self.max_posts_spin.setValue(int(settings.deal_max_posts))
        except (TypeError, ValueError):
            pass
        self.search_edit.setText(settings.deal_search_query)
        self.marketplace_check.setChecked(bool(settings.deal_marketplace))
        self.use_llm_check.setChecked(bool(settings.deal_use_llm))
        self.model_combo.setCurrentText(settings.deal_model)

    def reload_groups(self) -> None:
        self.group_picker.reload()

    def _persist(self) -> None:
        settings = self.ctx.settings
        settings.ntfy_topic = self.ntfy_edit.text().strip() or "social-deals"
        settings.deal_max_posts = self.max_posts_spin.value()
        settings.deal_search_query = self.search_edit.text().strip()
        settings.deal_marketplace = self.marketplace_check.isChecked()
        settings.deal_use_llm = self.use_llm_check.isChecked()
        settings.deal_model = self.model_combo.currentText().strip() or "gemini-3.1-flash-lite"
        settings.save()

    # --------------------------------------------------------------------- run
    def _selected_group_links(self) -> list[str]:
        if self.all_groups_check.isChecked():
            try:
                return load_group_urls(self.ctx.settings.groups_db)
            except Exception as exc:
                self.ctx.logs(f"Could not load groups for deal watch: {exc}")
                return []
        return self.group_picker.selected_urls()

    def start_deal_watch(self) -> None:
        if not self.ctx.require_browser(self, "running deal watch"):
            return
        max_posts = self.max_posts_spin.value()
        if max_posts < 1:
            QMessageBox.warning(self, "Deal watch", "Max posts per group must be a positive whole number.")
            return
        group_links = self._selected_group_links()
        query = self.search_edit.text().strip()
        if not group_links and not query:
            QMessageBox.information(
                self, "Deal watch",
                "No groups selected and no search query. Pick groups in step 2, "
                "tick 'Scan ALL groups', or type a search query.",
            )
            return
        self._persist()
        settings = self.ctx.settings
        browser = self.ctx.browser

        def task():
            self.ctx.tasks.raise_if_cancelled()
            return run_deal_watch(
                driver=browser.driver,
                group_links=group_links,
                max_posts=max_posts,
                db_path=settings.deals_db,
                ntfy_topic=settings.ntfy_topic,
                use_llm=self.use_llm_check.isChecked(),
                query=query or None,
                marketplace=self.marketplace_check.isChecked(),
                log=self.ctx.logs,
            )

        def status(result) -> str:
            if isinstance(result, dict):
                return (
                    f"Deal watch: {result.get('alerts', 0)} alert(s) sent from "
                    f"{result.get('groups', 0)} group(s), {result.get('postings', 0)} post(s) scanned."
                )
            return "Deal watch finished"

        self.ctx.tasks.submit("Deal watch", task, success_status=status, requires_browser=True)

    # ------------------------------------------------------------------- tools
    def open_deal_report(self) -> None:
        db_path = self.ctx.settings.deals_db
        sort_mode = self.sort_combo.currentText()
        try:
            report = deal_report.build_report(db_path)
            report = deal_report._sort_html(report, sort_mode)
            out_path = deal_report.DEFAULT_OUT
            os.makedirs(os.path.dirname(out_path), exist_ok=True)
            with open(out_path, "w", encoding="utf-8") as file:
                file.write(report)
        except Exception as exc:
            QMessageBox.warning(self, "Deal report", str(exc))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(out_path))
        self.ctx.logs(f"Deal report opened ({sort_mode} sort): {out_path}")
        self.ctx.tasks.set_status("Deal report opened")

    def _run_deal_maintenance(self, label: str, function) -> None:
        db_path = self.ctx.settings.deals_db
        log = self.ctx.logs

        def task():
            log(f"Starting: {label}")
            result = function(db_path, log)
            log(f"{label}: done ({result})")
            return result

        self.ctx.tasks.submit(
            label, task, requires_browser=False,
            success_status=f"{label}: done",
        )

    def _categorize_deal_products(self) -> None:
        model = self.model_combo.currentText().strip() or "gemini-3.1-flash-lite"
        self._persist()
        db_path = self.ctx.settings.deals_db
        log = self.ctx.logs

        def task():
            log("Starting: Categorize products")
            result = _categorize_products(db_path, model, 30, log)
            log(f"Categorize products: done ({result})")
            return result

        self.ctx.tasks.submit(
            "Categorize products", task, requires_browser=False,
            success_status="Categorize products: done",
        )
