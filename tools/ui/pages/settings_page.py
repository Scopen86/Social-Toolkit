"""Centralised file paths and preferences."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from tools.ui.pages._common import make_card, page_title, scrollable
from tools.ui.widgets.path_picker import PathPicker

_MODEL_VALUES = (
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash-lite",
    "gemma-4-31b-it",
    "gemma-4-26b-a4b-it",
)


class SettingsPage(QWidget):
    """All DB/auth/media pickers live here; feature pages read the settings."""

    def __init__(self, ctx) -> None:
        super().__init__()
        self.ctx = ctx
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        layout.addWidget(page_title(
            "Settings",
            "Paths are saved to tools/facebook_group_repost/data/ui_settings.json (gitignored).",
        ))

        card, body = make_card("Files")
        self.pickers: dict[str, PathPicker] = {}
        for key, label, mode in (
            ("cookies_file", "Cookies:", "file"),
            ("groups_db", "Groups database:", "file"),
            ("posts_db", "Posts database:", "file"),
            ("deals_db", "Deals database:", "file"),
            ("discord_auth_file", "Discord auth:", "file"),
            ("image_dir", "Media folder:", "directory"),
            ("repost_content_file", "Content file:", "file"),
        ):
            picker = PathPicker(label, mode=mode)
            body.addWidget(picker)
            self.pickers[key] = picker
        layout.addWidget(card)

        prefs_card, prefs = make_card("Preferences")
        row = QHBoxLayout()
        row.addWidget(QLabel("ntfy topic:"))
        self.ntfy_edit = QLineEdit()
        row.addWidget(self.ntfy_edit, stretch=1)
        prefs.addLayout(row)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Deal max posts:"))
        self.max_posts_spin = QSpinBox()
        self.max_posts_spin.setRange(1, 100000)
        row2.addWidget(self.max_posts_spin)
        row2.addStretch(1)
        prefs.addLayout(row2)

        row2b = QHBoxLayout()
        row2b.addWidget(QLabel("LLM model:"))
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.model_combo.setMinimumContentsLength(12)
        self.model_combo.setMaximumWidth(300)
        self.model_combo.addItems(list(_MODEL_VALUES))
        row2b.addWidget(self.model_combo)
        row2b.addStretch(1)
        prefs.addLayout(row2b)

        row3 = QHBoxLayout()
        row3.addWidget(QLabel("Theme:"))
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(["dark", "light"])
        self.theme_combo.setMaximumWidth(140)
        row3.addWidget(self.theme_combo)
        row3.addStretch(1)
        prefs.addLayout(row3)

        self.use_llm_check = QCheckBox("Use Gemma pass by default")
        self.use_llm_check.setToolTip(
            "Enable the batched Gemma classification pass for deal watch by default"
        )
        prefs.addWidget(self.use_llm_check)
        layout.addWidget(prefs_card)

        save_row = QHBoxLayout()
        save_button = QPushButton("Save settings")
        save_button.setObjectName("primaryButton")
        save_button.clicked.connect(self.save)
        save_row.addWidget(save_button)
        save_row.addStretch(1)
        layout.addLayout(save_row)

        hint = QLabel(
            "Log in manually in Chrome, then click Save cookies in the top bar. "
            "The saved session is reused automatically when the browser starts."
        )
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch(1)
        self.refresh_from_settings()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scrollable(content))

    def refresh_from_settings(self) -> None:
        settings = self.ctx.settings
        for key, picker in self.pickers.items():
            picker.set_text(str(getattr(settings, key)))
        self.ntfy_edit.setText(settings.ntfy_topic)
        try:
            self.max_posts_spin.setValue(int(settings.deal_max_posts))
        except (TypeError, ValueError):
            pass
        self.model_combo.setCurrentText(settings.deal_model)
        self.theme_combo.setCurrentText(settings.theme if settings.theme in ("dark", "light") else "dark")
        self.use_llm_check.setChecked(bool(settings.deal_use_llm))

    def save(self) -> None:
        settings = self.ctx.settings
        theme_changed = self.theme_combo.currentText() != settings.theme
        for key, picker in self.pickers.items():
            setattr(settings, key, picker.text())
        settings.ntfy_topic = self.ntfy_edit.text().strip() or "social-deals"
        settings.deal_max_posts = self.max_posts_spin.value()
        settings.deal_model = self.model_combo.currentText().strip() or "gemini-3.1-flash-lite"
        settings.deal_use_llm = self.use_llm_check.isChecked()
        settings.theme = self.theme_combo.currentText()
        settings.save()
        self.ctx.logs(f"Saved settings to {settings.path}")
        if theme_changed and self.ctx.on_theme_changed is not None:
            self.ctx.on_theme_changed(settings.theme)
        if self.ctx.on_settings_saved is not None:
            self.ctx.on_settings_saved()
        QMessageBox.information(self, "Settings", "Settings saved.")

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh_from_settings()
