"""Discord API client page (message / slash command / button click).

Ports the legacy Tkinter ``DiscordTab`` behaviour onto the shared task
queue: sending a slash command or clicking a button records the action
time, switches to Click Button mode, polls briefly for the bot's reply and
shows enabled buttons as clickable chips.
"""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from lib.discord_engine import DiscordEngine
from tools.ui.pages._common import make_card, page_title, scrollable


class _FlowLayoutWidgets(QWidget):
    """Simple wrapping row of chips (buttons) using a grid layout."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from PySide6.QtWidgets import QGridLayout

        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(6)
        self._count = 0

    def add_chip(self, button: QPushButton) -> None:
        col = self._count % 3
        row = self._count // 3
        self._grid.addWidget(button, row, col)
        self._count += 1

    def clear(self) -> None:
        while self._grid.count():
            item = self._grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._count = 0


def _read_saved_session_id(auth_file: str) -> str:
    try:
        auth_data = json.loads(Path(auth_file).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    return str(auth_data.get("session_id", "")) if isinstance(auth_data, dict) else ""


def _entry_row(label: str) -> tuple[QLabel, QLineEdit]:
    text = QLabel(label)
    text.setFixedWidth(170)
    return text, QLineEdit()


class DiscordPage(QWidget):
    """Redesigned Discord interactions page."""

    def __init__(self, ctx) -> None:
        super().__init__()
        self.ctx = ctx
        self._last_interaction_at: float | None = None
        self._current_buttons: dict[str, str] = {}

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        layout.addWidget(page_title(
            "Discord",
            "Send messages and slash commands or click bot buttons. "
            "The token is read from the saved auth file and never shown here.",
        ))

        # --------------------------------------------------------- mode switch
        mode_card, mode_body = make_card("Request type")
        modes = QHBoxLayout()
        self.mode_group = QButtonGroup(self)
        self.message_radio = QRadioButton("Send Message")
        self.slash_radio = QRadioButton("Slash Command")
        self.button_radio = QRadioButton("Click Button")
        for radio in (self.message_radio, self.slash_radio, self.button_radio):
            self.mode_group.addButton(radio)
            modes.addWidget(radio)
        modes.addStretch(1)
        self.slash_radio.setChecked(True)
        mode_body.addLayout(modes)
        layout.addWidget(mode_card)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_message_form())
        self.stack.addWidget(self._build_slash_form())
        self.stack.addWidget(self._build_button_form())
        self.mode_group.buttonToggled.connect(self._on_mode_toggled)
        self._show_mode("interaction")
        layout.addWidget(self.stack)

        # -------------------------------------------------------------- output
        card, body = make_card("Response")
        self.send_button = QPushButton("Send request")
        self.send_button.setObjectName("primaryButton")
        self.send_button.clicked.connect(self._send)
        send_row = QHBoxLayout()
        send_row.addWidget(self.send_button)
        send_row.addStretch(1)
        body.addLayout(send_row)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setMinimumHeight(140)
        self.output.setPlainText("Nothing sent yet.")
        body.addWidget(self.output, stretch=1)
        layout.addWidget(card, stretch=1)

        area = scrollable(content)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(area)

    # ------------------------------------------------------------------- forms
    def _form(self, title: str) -> tuple[QWidget, QVBoxLayout]:
        widget = QWidget()
        card_layout = QVBoxLayout(widget)
        card_layout.setContentsMargins(0, 0, 0, 0)
        frame, body = make_card(title)
        card_layout.addWidget(frame)
        return widget, body

    def _add_entry(self, body: QVBoxLayout, label: str) -> QLineEdit:
        text, edit = _entry_row(label)
        row = QHBoxLayout()
        row.addWidget(text)
        row.addWidget(edit, stretch=1)
        body.addLayout(row)
        return edit

    def _build_message_form(self) -> QWidget:
        widget, body = self._form("Message")
        self.channel_id_edit = self._add_entry(body, "Channel ID")
        row = QHBoxLayout()
        label = QLabel("Message content")
        label.setFixedWidth(170)
        row.addWidget(label)
        self.message_edit = QPlainTextEdit()
        self.message_edit.setMaximumHeight(90)
        row.addWidget(self.message_edit, stretch=1)
        body.addLayout(row)
        return widget

    def _build_slash_form(self) -> QWidget:
        widget, body = self._form("Slash command")
        self.slash_channel_edit = self._add_entry(body, "Channel ID")
        self.session_edit = self._add_entry(body, "Session ID")
        self.session_edit.setText(_read_saved_session_id(self.ctx.settings.discord_auth_file))
        self.application_edit = self._add_entry(body, "Application ID")
        self.guild_edit = self._add_entry(body, "Guild ID")
        self.command_id_edit = self._add_entry(body, "Command ID")
        self.command_version_edit = self._add_entry(body, "Command version")
        self.command_name_edit = self._add_entry(body, "Command name")
        row = QHBoxLayout()
        label = QLabel("Options (JSON list)")
        label.setFixedWidth(170)
        row.addWidget(label)
        self.options_edit = QPlainTextEdit("[]")
        self.options_edit.setMaximumHeight(90)
        row.addWidget(self.options_edit, stretch=1)
        body.addLayout(row)
        self.json_status = QLabel("")
        self.json_status.setObjectName("muted")
        body.addWidget(self.json_status)
        self.options_edit.textChanged.connect(self._update_json_status)
        self._update_json_status()
        return widget

    def _build_button_form(self) -> QWidget:
        widget, body = self._form("Button on a bot message")
        self.button_channel_edit = self._add_entry(body, "Channel ID")
        self.button_session_edit = self._add_entry(body, "Session ID")
        self.button_session_edit.setText(_read_saved_session_id(self.ctx.settings.discord_auth_file))
        self.button_application_edit = self._add_entry(body, "Application ID")
        self.button_guild_edit = self._add_entry(body, "Guild ID")
        self.message_id_edit = self._add_entry(body, "Message ID")
        self.custom_id_edit = self._add_entry(body, "Button custom_id")
        hint = QLabel("Fetch scans recent messages from this application and lists their enabled buttons.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        body.addWidget(hint)
        row = QHBoxLayout()
        self.fetch_button = QPushButton("Fetch recent bot buttons")
        self.fetch_button.clicked.connect(self._load_recent_buttons)
        row.addWidget(self.fetch_button)
        self.button_chips = _FlowLayoutWidgets()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setMaximumHeight(110)
        scroll.setWidget(self.button_chips)
        row.addWidget(scroll, stretch=1)
        body.addLayout(row)
        return widget

    # -------------------------------------------------------------------- mode
    def current_mode(self) -> str:
        if self.message_radio.isChecked():
            return "message"
        if self.button_radio.isChecked():
            return "component"
        return "interaction"

    def _show_mode(self, mode: str) -> None:
        index = {"message": 0, "interaction": 1, "component": 2}[mode]
        self.stack.setCurrentIndex(index)
        if mode == "message":
            self.message_radio.setChecked(True)
        elif mode == "interaction":
            self.slash_radio.setChecked(True)
        else:
            self.button_radio.setChecked(True)

    def _on_mode_toggled(self, _button, _checked) -> None:
        self._show_mode(self.current_mode())

    def _channel_id(self) -> str:
        mode = self.current_mode()
        if mode == "message":
            return self.channel_id_edit.text().strip()
        if mode == "interaction":
            return self.slash_channel_edit.text().strip()
        return self.button_channel_edit.text().strip()

    def _set_channel_id(self, value: str) -> None:
        for edit in (self.channel_id_edit, self.slash_channel_edit, self.button_channel_edit):
            edit.setText(value)

    def _application_id(self) -> str:
        mode = self.current_mode()
        if mode == "interaction":
            return self.application_edit.text().strip()
        return self.button_application_edit.text().strip()

    # -------------------------------------------------------------- validation
    def _update_json_status(self) -> None:
        text = self.options_edit.toPlainText()
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            self.json_status.setText(f"✗ Invalid JSON: {exc.msg}")
            self.json_status.setStyleSheet("color: #f85149;")
            return
        if not isinstance(parsed, list):
            self.json_status.setText("✗ Options must be a JSON list")
            self.json_status.setStyleSheet("color: #f85149;")
            return
        self.json_status.setText("✓ Valid JSON list")
        self.json_status.setStyleSheet("color: #3fb950;")

    def json_is_valid(self) -> bool:
        try:
            return isinstance(json.loads(self.options_edit.toPlainText()), list)
        except json.JSONDecodeError:
            return False

    def _interaction_payload(self) -> dict[str, Any]:
        try:
            options = json.loads(self.options_edit.toPlainText())
        except json.JSONDecodeError as exc:
            raise ValueError("Options must be valid JSON") from exc
        if not isinstance(options, list):
            raise ValueError("Options must be a JSON list")
        required = {
            "Channel ID": self.slash_channel_edit.text().strip(),
            "Session ID": self.session_edit.text().strip(),
            "Application ID": self.application_edit.text().strip(),
            "Guild ID": self.guild_edit.text().strip(),
            "Command ID": self.command_id_edit.text().strip(),
            "Command version": self.command_version_edit.text().strip(),
            "Command name": self.command_name_edit.text().strip(),
        }
        missing = [label for label, value in required.items() if not value]
        if missing:
            raise ValueError("Fill in: " + ", ".join(missing))
        data: dict[str, Any] = {
            "version": self.command_version_edit.text().strip(),
            "id": self.command_id_edit.text().strip(),
            "name": self.command_name_edit.text().strip(),
        }
        if options:
            data["options"] = options
        return {
            "type": 2,
            "application_id": self.application_edit.text().strip(),
            "guild_id": self.guild_edit.text().strip(),
            "channel_id": self.slash_channel_edit.text().strip(),
            "session_id": self.session_edit.text().strip(),
            "data": data,
        }

    # ----------------------------------------------------------- bot messages
    @staticmethod
    def _message_buttons(components: list[dict[str, Any]]) -> list[tuple[str, str, bool]]:
        buttons: list[tuple[str, str, bool]] = []
        for component in components:
            custom_id = component.get("custom_id")
            if custom_id:
                label = str(component.get("label") or "(unlabeled button)")
                buttons.append((label, str(custom_id), bool(component.get("disabled"))))
            children = component.get("components", [])
            if isinstance(children, list):
                buttons.extend(DiscordPage._message_buttons(children))
        return buttons

    @staticmethod
    def _message_timestamp(message: dict[str, Any]) -> float | None:
        value = message.get("edited_timestamp") or message.get("timestamp")
        if not value:
            return None
        try:
            return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None

    @classmethod
    def _format_bot_message(cls, message: dict[str, Any], active_buttons: dict[str, str] | None = None) -> str:
        author = message.get("author") or {}
        author_name = author.get("username") or author.get("global_name") or "Bot"
        lines = [f"Bot: {author_name}", f"Message ID: {message.get('id', '')}"]
        content = str(message.get("content") or "").strip()
        if content:
            lines.extend(("Content:", content))
        for index, embed in enumerate(message.get("embeds") or [], start=1):
            lines.append(f"Embed {index}:")
            embed_author = embed.get("author") or {}
            if embed_author.get("name"):
                lines.append(f"  {embed_author['name']}")
            if embed.get("title"):
                lines.append(f"  {embed['title']}")
            if embed.get("description"):
                lines.append(f"  {embed['description']}")
            for field in embed.get("fields") or []:
                name = str(field.get("name") or "").strip()
                value = str(field.get("value") or "").strip()
                if name or value:
                    lines.append(f"  {name}: {value}" if name else f"  {value}")
            footer = embed.get("footer") or {}
            if footer.get("text"):
                lines.append(f"  {footer['text']}")
        if active_buttons:
            lines.append("Enabled buttons: " + ", ".join(active_buttons))
        return "\n".join(lines)

    @classmethod
    def _collect_bot_state(cls, messages, application_id, action_time):
        newest_active = None
        newest_after_action = None
        newest_bot_message = None
        newest_bot_after_action = None
        for message in messages:
            author = message.get("author") or {}
            if not (
                message.get("application_id") == application_id
                or author.get("id") == application_id
            ):
                continue
            message_time = cls._message_timestamp(message)
            is_after_action = message_time is not None and action_time is not None and message_time >= action_time
            current_buttons = {
                label.strip().casefold(): custom_id
                for label, custom_id, disabled in cls._message_buttons(message.get("components") or [])
                if not disabled
            }
            if newest_bot_message is None:
                newest_bot_message = message
            if is_after_action and newest_bot_after_action is None:
                newest_bot_after_action = message
            if current_buttons:
                candidate = (str(message.get("id", "")), current_buttons, is_after_action)
                if newest_active is None:
                    newest_active = candidate
                if is_after_action and newest_after_action is None:
                    newest_after_action = candidate
        selected_reply = newest_after_action or newest_active
        selected_bot_message = newest_bot_after_action or newest_bot_message
        active_buttons = (
            selected_reply[1]
            if selected_bot_message is not None
            and selected_reply is not None
            and selected_reply[0] == str(selected_bot_message.get("id", ""))
            else None
        )
        if selected_bot_message is None:
            summary = "No messages from this application found in the 50 most recent channel messages."
        else:
            summary = cls._format_bot_message(selected_bot_message, active_buttons)
        used_fallback = newest_after_action is None and newest_active is not None
        has_new_response = newest_bot_after_action is not None
        return selected_reply, summary, used_fallback, has_new_response

    # ------------------------------------------------------------------- fetch
    def _load_recent_buttons(self) -> None:
        channel_id = self._channel_id() or self.slash_channel_edit.text().strip()
        application_id = self._application_id() or self.application_edit.text().strip()
        missing = []
        if not channel_id:
            missing.append("Channel ID")
        if not application_id:
            missing.append("Application ID")
        if missing:
            QMessageBox.warning(self, "Invalid request", "Fill in: " + ", ".join(missing))
            return
        action_time = self._last_interaction_at
        if action_time is None:
            self._show_output(
                "Send a slash command or click a bot button from this GUI first, "
                "then fetch its reply so older messages are excluded."
            )
            return
        try:
            engine = DiscordEngine(auth_file=self.ctx.settings.discord_auth_file)
        except Exception as exc:
            QMessageBox.warning(self, "Invalid request", str(exc))
            return
        self.fetch_button.setEnabled(False)
        self._show_output("Fetching recent bot messages…")

        def task():
            messages = engine.get_channel_messages(channel_id, limit=50)
            return self._collect_bot_state(messages, application_id, action_time)

        def on_success(state) -> None:
            reply, summary, used_fallback, _has_new = state
            self._show_current_buttons(reply, used_fallback=used_fallback, response_summary=summary)

        def on_finished(label: str, _ok: bool, _message: str) -> None:
            if label == "Fetch recent bot buttons":
                self.fetch_button.setEnabled(True)
                self.ctx.tasks.finished.disconnect(on_finished)

        self.ctx.tasks.finished.connect(on_finished)
        self.ctx.tasks.submit(
            "Fetch recent bot buttons", task, requires_browser=False,
            on_success=on_success,
        )

    def _show_current_buttons(self, reply, *, used_fallback: bool = False, response_summary: str = "") -> None:
        self.fetch_button.setEnabled(True)
        self._current_buttons = {}
        self.button_chips.clear()
        if reply is None:
            self.message_id_edit.setText("")
            self.custom_id_edit.setText("")
            self._show_output(
                f"{response_summary}\n\nNo enabled buttons found in the 50 most recent messages."
            )
            return
        message_id, buttons, _is_after = reply
        self.message_id_edit.setText(message_id)
        self.custom_id_edit.setText("")
        self._current_buttons = buttons
        for label in buttons:
            chip = QPushButton(f"Send {label}")
            chip.clicked.connect(lambda _checked=False, value=label: self._send_bot_button(value))
            self.button_chips.add_chip(chip)
        if used_fallback:
            note = (
                f"Button target: {message_id} (older than the latest interaction; "
                "confirm it is still current before choosing)."
            )
        else:
            note = f"Button target: {message_id}. Choose an enabled button."
        self._show_output(f"{response_summary}\n\n{note}")

    def _send_bot_button(self, label: str) -> None:
        custom_id = self._current_buttons.get(label.casefold())
        if not custom_id or not self.message_id_edit.text().strip():
            QMessageBox.warning(self, "No current button", "Fetch the current bot reply first.")
            return
        self.custom_id_edit.setText(custom_id)
        self._send()

    # -------------------------------------------------------------------- send
    def _send(self) -> None:
        action = self.current_mode()
        request_started_at = time.time()
        try:
            engine = DiscordEngine(auth_file=self.ctx.settings.discord_auth_file)
            if action == "message":
                channel_id = self.channel_id_edit.text().strip()
                content = self.message_edit.toPlainText().strip()
                request = lambda: engine.send_message(channel_id, content)
            elif action == "interaction":
                payload = self._interaction_payload()
                request = lambda: engine.invoke_interaction(payload)
            else:
                request = lambda: engine.click_component(
                    application_id=self.button_application_edit.text().strip(),
                    guild_id=self.button_guild_edit.text().strip(),
                    channel_id=self.button_channel_edit.text().strip(),
                    message_id=self.message_id_edit.text().strip(),
                    session_id=self.button_session_edit.text().strip(),
                    custom_id=self.custom_id_edit.text().strip(),
                )
        except Exception as exc:
            QMessageBox.warning(self, "Invalid request", str(exc))
            return

        self.send_button.setEnabled(False)
        if action in {"interaction", "component"}:
            self._current_buttons = {}
            self.button_chips.clear()
        self._show_output("Sending request…")

        def task():
            return request()

        def on_success(result) -> None:
            display = (
                json.dumps(result, ensure_ascii=False, indent=2)
                if result is not None
                else "Request succeeded (empty response)."
            )
            self._finish_action(display, action, request_started_at)

        self.ctx.tasks.submit(
            "Discord request", task, requires_browser=False, on_success=on_success,
        )

    def _finish_action(self, text: str, action: str, action_time: float) -> None:
        if action in {"interaction", "component"}:
            self._last_interaction_at = action_time
            if action == "interaction":
                self._show_mode("component")
                # Keep the shared ids in sync for the button form.
                self.button_channel_edit.setText(self.slash_channel_edit.text())
                self.button_session_edit.setText(self.session_edit.text())
                self.button_application_edit.setText(self.application_edit.text())
                self.button_guild_edit.setText(self.guild_edit.text())
            self._show_output(f"{text}\nWaiting briefly for the bot's response…")
            self._poll_bot_response(action_time)
            return
        self._finish(text)

    def _poll_bot_response(self, action_time: float) -> None:
        channel_id = self._channel_id()
        application_id = self._application_id()
        try:
            engine = DiscordEngine(auth_file=self.ctx.settings.discord_auth_file, timeout=8)
        except Exception as exc:
            self._finish(f"Request accepted, but could not refresh bot messages: {exc}")
            return
        self.fetch_button.setEnabled(False)

        def task():
            state = (None, "No reply from this application found.", False, False)
            for attempt in range(6):
                messages = engine.get_channel_messages(channel_id, limit=50)
                state = self._collect_bot_state(messages, application_id, action_time)
                if state[3]:
                    break
                if attempt < 5:
                    time.sleep(1)
            return state

        def on_success(state) -> None:
            self._finish_polled_bot_response(state)

        self.ctx.tasks.submit(
            "Poll bot response", task, requires_browser=False, on_success=on_success,
        )

    def _finish_polled_bot_response(self, state) -> None:
        reply, summary, used_fallback, has_new_response = state
        if has_new_response:
            self._show_current_buttons(reply, used_fallback=used_fallback, response_summary=summary)
        else:
            self.fetch_button.setEnabled(True)
            self._current_buttons = {}
            self.button_chips.clear()
            self.message_id_edit.setText("")
            self.custom_id_edit.setText("")
            self._show_output(
                "Discord accepted the interaction (204), but no new message "
                "from this application arrived yet. Use Fetch recent bot buttons to refresh.\n\n"
                f"Last visible bot message:\n{summary}"
            )
        self.send_button.setEnabled(True)

    def _show_output(self, text: str) -> None:
        self.output.setPlainText(text)

    def _finish(self, text: str) -> None:
        self._show_output(text)
        self.send_button.setEnabled(True)

    def refresh_settings(self) -> None:
        session_id = _read_saved_session_id(self.ctx.settings.discord_auth_file)
        if session_id:
            if not self.session_edit.text().strip():
                self.session_edit.setText(session_id)
            if not self.button_session_edit.text().strip():
                self.button_session_edit.setText(session_id)
