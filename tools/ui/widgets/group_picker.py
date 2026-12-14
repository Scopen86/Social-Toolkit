"""Shared searchable category-tree group picker.

Consolidates the legacy multi-group ``ttk.Treeview`` and the deal-watch
``tk.Listbox`` into one component used by both the Repost and Deal Watch
pages. Selecting a category selects every group inside it (as the legacy UI
did). Move/remove operations write through to the groups database and the
saved ``group_categories.json`` overrides, exactly like the legacy tab.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from lib.group_classifier import (
    CONSOLIDATED_CATEGORIES,
    PERIPHERAL_SUBCATEGORIES,
)
from lib.groups_db import delete_groups, load_groups, set_groups_category
from tools.ui.widgets.flow_layout import FlowRow

ROLE_KEY = Qt.ItemDataRole.UserRole
TYPE_CATEGORY = "category"
TYPE_GROUP = "group"


def normalize_group_link(value: str) -> str:
    """Return ``value`` as an absolute Facebook URL, or an empty string."""
    link = (value or "").strip().strip("<>\"'")
    if not link:
        return ""
    if link.startswith("//"):
        link = "https:" + link
    elif "://" not in link:
        link = "https://" + link
    return link.rstrip("/")


def group_slug_from_link(link: str) -> str:
    """Extract the group slug from a Facebook group URL."""
    match = re.search(r"(?:facebook\.com|fb\.com)/groups/([^/?#]+)", link or "", re.IGNORECASE)
    return match.group(1) if match else ""


class GroupPicker(QWidget):
    """Category tree with search/filter, move/remove and add-by-URL."""

    selection_changed = Signal()
    groups_changed = Signal()
    add_group_requested = Signal(str)  # canonical group URL to fetch/add

    def __init__(self, log_bus=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._log = log_bus
        self._groups_db = ""
        self._groups: list[dict] = []
        self._open_state: dict[str, bool] = {}

        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)

        # ------------------------------------------------------------ filters
        filters = QVBoxLayout()
        filters.setSpacing(6)
        filter_top = QHBoxLayout()
        filter_top.setSpacing(6)
        filter_top.addWidget(QLabel("Category:"))
        self.category_combo = QComboBox()
        self.category_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.category_combo.setMinimumContentsLength(6)
        self.category_combo.setMaximumWidth(180)
        self.category_combo.addItem("All categories")
        self.category_combo.currentTextChanged.connect(lambda _t: self._rebuild())
        filter_top.addWidget(self.category_combo)
        filter_top.addStretch(1)
        self.show_hidden_check = QCheckBox("Show hidden")
        self.show_hidden_check.setToolTip("Include groups marked as hidden")
        self.show_hidden_check.toggled.connect(lambda _c: self._rebuild())
        filter_top.addWidget(self.show_hidden_check)
        filters.addLayout(filter_top)
        filter_bottom = QHBoxLayout()
        filter_bottom.setSpacing(6)
        filter_bottom.addWidget(QLabel("Search:"))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search name or URL…")
        self.search_edit.setMinimumWidth(60)
        self.search_edit.textChanged.connect(lambda _t: self._rebuild())
        filter_bottom.addWidget(self.search_edit, stretch=1)
        self.reload_button = QPushButton("Reload")
        self.reload_button.clicked.connect(lambda: self.reload())
        filter_bottom.addWidget(self.reload_button)
        filters.addLayout(filter_bottom)
        outer.addLayout(filters)

        # --------------------------------------------------------------- tree
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Group / category", "Category", "Subcategory", "URL"])
        self.tree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.tree.setUniformRowHeights(False)
        self.tree.setMinimumHeight(150)
        self.tree.setColumnWidth(0, 240)
        self.tree.setColumnWidth(1, 110)
        self.tree.setColumnWidth(2, 100)
        self.tree.header().setStretchLastSection(True)
        self.tree.itemExpanded.connect(self._on_toggle)
        self.tree.itemCollapsed.connect(self._on_toggle)
        self.tree.itemSelectionChanged.connect(self.selection_changed.emit)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_context_menu)
        from PySide6.QtGui import QKeySequence, QShortcut

        QShortcut(QKeySequence.StandardKey.Copy, self.tree, self.copy_selected_links)
        outer.addWidget(self.tree, stretch=1)

        # ------------------------------------------------------------- actions
        # A wrapping row keeps every button usable on narrow windows instead
        # of forcing the page wider than the screen.
        actions = FlowRow(self)
        actions.flow.setSpacing(6)
        self.select_all_button = QPushButton("Select visible")
        self.select_all_button.clicked.connect(self.select_all_visible)
        actions.add(self.select_all_button)
        self.clear_button = QPushButton("Clear selection")
        self.clear_button.clicked.connect(self.clear_selection)
        actions.add(self.clear_button)
        self.copy_button = QPushButton("Copy link(s)")
        self.copy_button.clicked.connect(self.copy_selected_links)
        actions.add(self.copy_button)
        self.remove_button = QPushButton("Remove from DB")
        self.remove_button.clicked.connect(lambda: self.remove_selected_groups())
        actions.add(self.remove_button)
        self.expand_button = QPushButton("Expand all")
        self.expand_button.clicked.connect(self.expand_all)
        actions.add(self.expand_button)
        self.collapse_button = QPushButton("Collapse all")
        self.collapse_button.clicked.connect(self.collapse_all)
        actions.add(self.collapse_button)
        outer.addWidget(actions)

        move_box = QVBoxLayout()
        move_box.setSpacing(3)
        move_row = QHBoxLayout()
        move_row.setSpacing(6)
        move_row.addWidget(QLabel("Move to:"))
        self.move_category_combo = QComboBox()
        self.move_category_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.move_category_combo.setMinimumContentsLength(6)
        self.move_category_combo.setMaximumWidth(170)
        self.move_category_combo.addItems(list(CONSOLIDATED_CATEGORIES))
        if CONSOLIDATED_CATEGORIES:
            self.move_category_combo.setCurrentText(CONSOLIDATED_CATEGORIES[-1])
        move_row.addWidget(self.move_category_combo)
        move_row.addWidget(QLabel("Sub:"))
        self.move_subcategory_combo = QComboBox()
        self.move_subcategory_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.move_subcategory_combo.setMinimumContentsLength(6)
        self.move_subcategory_combo.setMaximumWidth(170)
        self.move_subcategory_combo.addItems(["(keep)"] + list(PERIPHERAL_SUBCATEGORIES))
        move_row.addWidget(self.move_subcategory_combo)
        move_button = QPushButton("Move")
        move_button.clicked.connect(lambda: self.move_selected_groups())
        move_row.addWidget(move_button)
        move_row.addStretch(1)
        move_box.addLayout(move_row)
        hint = QLabel("Tip: right-click a group or category to move it.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        move_box.addWidget(hint)
        outer.addLayout(move_box)

        add_row = QHBoxLayout()
        add_row.setSpacing(6)
        add_row.addWidget(QLabel("Add group link:"))
        self.add_url_edit = QLineEdit()
        self.add_url_edit.setPlaceholderText("https://www.facebook.com/groups/<group>/")
        self.add_url_edit.setMinimumWidth(60)
        self.add_url_edit.returnPressed.connect(self.request_add_group)
        add_row.addWidget(self.add_url_edit, stretch=1)
        add_button = QPushButton("Add")
        add_button.setToolTip("Fetch the group name and add it to the database")
        add_button.clicked.connect(self.request_add_group)
        add_row.addWidget(add_button)
        outer.addLayout(add_row)

        self.count_label = QLabel("0 selected")
        self.count_label.setWordWrap(True)
        outer.addWidget(self.count_label)
        self.selection_changed.connect(self._update_count)

    # ------------------------------------------------------------------ API
    def set_groups_db(self, path: str) -> None:
        self._groups_db = (path or "").strip()
        self.reload()

    def groups_db(self) -> str:
        return self._groups_db

    def groups(self) -> list[dict]:
        return list(self._groups)

    def reload(self, reveal_urls: list[str] | None = None, reselect_urls: list[str] | None = None) -> None:
        keep_selection = reselect_urls if reselect_urls is not None else self.selected_urls()
        try:
            self._groups = load_groups(self._groups_db) if self._groups_db else []
        except Exception as exc:
            self._groups = []
            self._emit_log(f"Could not load groups database: {exc}")
        self._refresh_category_combo()
        self._rebuild()
        if keep_selection:
            self.select_urls(keep_selection, reveal=bool(reveal_urls))
        elif reveal_urls:
            self.select_urls(reveal_urls, reveal=True)
        self._update_count()

    def _refresh_category_combo(self) -> None:
        categories = sorted(
            {(row.get("category") or "Other") for row in self._groups}, key=str.casefold
        )
        current = self.category_combo.currentText()
        self.category_combo.blockSignals(True)
        self.category_combo.clear()
        self.category_combo.addItems(["All categories"] + categories)
        self.category_combo.setCurrentText(current if current in ["All categories"] + categories else "All categories")
        self.category_combo.blockSignals(False)

    def _rebuild(self) -> None:
        # Preserve open-state for categories still on screen.
        for index in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(index)
            data = item.data(0, ROLE_KEY) or {}
            if data.get("type") == TYPE_CATEGORY:
                self._open_state[data.get("category", "")] = item.isExpanded()
        self.tree.clear()
        selected_category = self.category_combo.currentText()
        query = self.search_edit.text().strip().casefold()
        show_hidden = self.show_hidden_check.isChecked()

        by_category: dict[str, list[dict]] = {}
        for row in self._groups:
            if not show_hidden and row.get("is_hidden"):
                continue
            category = row.get("category") or "Other"
            if selected_category and selected_category != "All categories" and category != selected_category:
                continue
            name = row.get("name") or row.get("group_slug") or ""
            url = row.get("url") or ""
            if query and query not in f"{name} {url}".casefold():
                continue
            by_category.setdefault(category, []).append(row)

        bold = QFont()
        bold.setBold(True)
        for category in sorted(by_category, key=str.casefold):
            rows = by_category[category]
            parent = QTreeWidgetItem([f"{category} ({len(rows)})", "", "", ""])
            parent.setFont(0, bold)
            parent.setData(0, ROLE_KEY, {"type": TYPE_CATEGORY, "category": category})
            parent.setExpanded(bool(self._open_state.get(category, False)))
            self.tree.addTopLevelItem(parent)
            for row in rows:
                name = row.get("name") or row.get("group_slug") or ""
                url = row.get("url") or ""
                favorite = bool(row.get("is_favorite"))
                hidden = bool(row.get("is_hidden"))
                display = ("★ " if favorite else "") + name
                child = QTreeWidgetItem(
                    [display, category, row.get("subcategory") or "", url]
                )
                child.setData(
                    0, ROLE_KEY,
                    {
                        "type": TYPE_GROUP,
                        "id": row.get("id"),
                        "url": url,
                        "name": name,
                        "category": category,
                        "subcategory": row.get("subcategory") or "",
                        "group_slug": row.get("group_slug") or "",
                    },
                )
                if favorite:
                    child.setForeground(0, QBrush(QColor("#d29922")))
                if hidden:
                    child.setForeground(0, QBrush(QColor("#888888")))
                parent.addChild(child)
        self._update_count()

    def _on_toggle(self, item: QTreeWidgetItem) -> None:
        data = item.data(0, ROLE_KEY) or {}
        if data.get("type") == TYPE_CATEGORY:
            self._open_state[data.get("category", "")] = item.isExpanded()

    # -------------------------------------------------------------- selection
    def _leaf_items_for(self, item: QTreeWidgetItem) -> list[QTreeWidgetItem]:
        data = item.data(0, ROLE_KEY) or {}
        if data.get("type") == TYPE_GROUP:
            return [item]
        leaves = []
        for child_index in range(item.childCount()):
            child = item.child(child_index)
            child_data = child.data(0, ROLE_KEY) or {}
            if child_data.get("type") == TYPE_GROUP:
                leaves.append(child)
        return leaves

    def selected_items(self) -> list[QTreeWidgetItem]:
        items: list[QTreeWidgetItem] = []
        seen: set[int] = set()
        for item in self.tree.selectedItems():
            for leaf in self._leaf_items_for(item):
                if id(leaf) not in seen:
                    seen.add(id(leaf))
                    items.append(leaf)
        return items

    def selected_rows(self) -> list[dict]:
        rows = []
        for item in self.selected_items():
            data = item.data(0, ROLE_KEY) or {}
            gid = data.get("id")
            row = next((r for r in self._groups if r.get("id") == gid), None)
            if row is not None:
                rows.append(row)
            elif data.get("type") == TYPE_GROUP:
                rows.append(dict(data))
        return rows

    def selected_urls(self) -> list[str]:
        urls: list[str] = []
        seen: set[str] = set()
        for item in self.selected_items():
            data = item.data(0, ROLE_KEY) or {}
            url = data.get("url") or ""
            if url and url.casefold() not in seen:
                seen.add(url.casefold())
                urls.append(url)
        return urls

    def selected_ids(self) -> list:
        ids = []
        seen: set = set()
        for item in self.selected_items():
            data = item.data(0, ROLE_KEY) or {}
            gid = data.get("id")
            if gid is not None and gid not in seen:
                seen.add(gid)
                ids.append(gid)
        return ids

    def select_urls(self, urls: list[str], reveal: bool = True) -> None:
        targets = {u.casefold() for u in urls if u}
        if not targets:
            return
        self.tree.clearSelection()
        first: QTreeWidgetItem | None = None
        for top_index in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(top_index)
            for child_index in range(parent.childCount()):
                child = parent.child(child_index)
                data = child.data(0, ROLE_KEY) or {}
                if (data.get("url") or "").casefold() in targets:
                    if reveal:
                        parent.setExpanded(True)
                        pdata = parent.data(0, ROLE_KEY) or {}
                        self._open_state[pdata.get("category", "")] = True
                    child.setSelected(True)
                    if first is None:
                        first = child
        if reveal and first is not None:
            self.tree.scrollToItem(first)
            self.tree.setCurrentItem(first)
        self._update_count()

    def set_selection_urls(self, urls: list[str]) -> None:
        self.select_urls(urls, reveal=True)

    def clear_selection(self) -> None:
        self.tree.clearSelection()
        self._update_count()

    def select_all_visible(self) -> None:
        for top_index in range(self.tree.topLevelItemCount()):
            self.tree.topLevelItem(top_index).setSelected(True)
        self._update_count()

    def expand_all(self) -> None:
        for top_index in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(top_index)
            item.setExpanded(True)
            data = item.data(0, ROLE_KEY) or {}
            self._open_state[data.get("category", "")] = True

    def collapse_all(self) -> None:
        for top_index in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(top_index)
            item.setExpanded(False)
            data = item.data(0, ROLE_KEY) or {}
            self._open_state[data.get("category", "")] = False

    def _update_count(self) -> None:
        selected = len(self.selected_urls())
        total = len(self._groups)
        self.count_label.setText(
            f"{selected} selected · {total} group{'s' if total != 1 else ''} in database"
        )

    # ---------------------------------------------------------------- actions
    def copy_selected_links(self) -> None:
        from PySide6.QtGui import QGuiApplication

        links = self.selected_urls()
        if not links:
            QMessageBox.information(self, "Copy group links", "Select one or more groups from the list first.")
            return
        text = links[0] if len(links) == 1 else "\n".join(links)
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text)
        message = f"Copied {len(links)} group link{'s' if len(links) != 1 else ''} to clipboard"
        self._emit_log(message)

    def request_add_group(self) -> None:
        raw = self.add_url_edit.text().strip()
        if not raw:
            QMessageBox.information(self, "Add group", "Paste a Facebook group link first.")
            return
        link = normalize_group_link(raw)
        slug = group_slug_from_link(link)
        if not slug:
            QMessageBox.warning(
                self, "Invalid group link",
                "Expected a link like https://www.facebook.com/groups/<group>.",
            )
            return
        url = f"https://www.facebook.com/groups/{slug}/"
        self.add_group_requested.emit(url)
        self.add_url_edit.clear()

    def handle_group_added(self, url: str) -> None:
        """Reload after a successful add and reveal the new group."""
        self.category_combo.setCurrentText("All categories")
        self.search_edit.clear()
        self.reload(reveal_urls=[url] if url else [])

    def move_selected_groups(self, target: str | None = None, subcategory_choice: str | None = None, confirm: bool = True) -> bool:
        """Move selected groups; returns True when rows were moved."""
        target = (target if target is not None else self.move_category_combo.currentText()).strip()
        if not target or target not in CONSOLIDATED_CATEGORIES:
            QMessageBox.warning(self, "Move groups", "Choose a valid target category first.")
            return False
        ids = self.selected_ids()
        if not ids:
            QMessageBox.information(self, "Move groups", "Select one or more groups from the list first.")
            return False
        chosen = (subcategory_choice if subcategory_choice is not None else self.move_subcategory_combo.currentText()).strip()
        if chosen in ("", "(keep)"):
            chosen = None
        if target == "PC Peripherals":
            subcategory = chosen
        else:
            subcategory = ""

        def needs_move(row: dict) -> bool:
            if (row.get("category") or "Other") != target:
                return True
            current_sub = row.get("subcategory") or ""
            if target == "PC Peripherals":
                return subcategory is not None and current_sub != subcategory
            return bool(current_sub)

        rows = [row for row in self._groups if row.get("id") in ids and needs_move(row)]
        if not rows:
            QMessageBox.information(
                self, "Move groups",
                "The selected groups are already in that category and subcategory.",
            )
            return False
        detail = f" ({subcategory})" if subcategory else ""
        if confirm and QMessageBox.question(
            self, "Move groups",
            f"Move {len(rows)} selected group{'s' if len(rows) != 1 else ''} to {target}{detail}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return False
        try:
            set_groups_category(
                self._groups_db, [row["id"] for row in rows], target, subcategory=subcategory
            )
            for row in rows:
                final_sub = subcategory if subcategory is not None else (row.get("subcategory") or "")
                self._save_category_override(row, target, final_sub)
        except Exception as exc:
            QMessageBox.warning(self, "Could not move groups", str(exc))
            return False
        urls = [row.get("url") or "" for row in rows]
        self.category_combo.setCurrentText("All categories")
        self.search_edit.clear()
        self.reload(reselect_urls=urls)
        message = f"Moved {len(rows)} group{'s' if len(rows) != 1 else ''} to {target}"
        self._emit_log(message)
        self.groups_changed.emit()
        return True

    def remove_selected_groups(self, confirm: bool = True) -> bool:
        ids = self.selected_ids()
        if not ids:
            QMessageBox.information(self, "Remove groups", "Select one or more groups from the list first.")
            return False
        rows = [row for row in self._groups if row.get("id") in ids]
        if not rows:
            return False
        names = [row.get("name") or row.get("url") or str(row["id"]) for row in rows]
        preview = "\n".join(names[:8])
        if len(names) > 8:
            preview += f"\n... and {len(names) - 8} more"
        if confirm and QMessageBox.question(
            self, "Remove groups from database",
            f"Permanently remove {len(rows)} selected group{'s' if len(rows) != 1 else ''} "
            f"from the database?\n\n{preview}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return False
        try:
            removed = delete_groups(self._groups_db, ids)
            self._remove_category_overrides(rows)
        except Exception as exc:
            QMessageBox.warning(self, "Could not remove groups", str(exc))
            return False
        self.reload(reselect_urls=[])
        message = f"Removed {removed} group{'s' if removed != 1 else ''} from the database"
        self._emit_log(message)
        self.groups_changed.emit()
        return True

    # ------------------------------------------------------------- overrides
    def _overrides_path(self) -> Path:
        return Path(self._groups_db).resolve().parent / "group_categories.json"

    def _load_overrides(self) -> dict:
        try:
            data = json.loads(self._overrides_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save_category_override(self, row: dict, category: str, subcategory: str = "") -> None:
        slug = str(row.get("group_slug") or "").strip()
        if not slug:
            return
        try:
            data = self._load_overrides()
            groups = data.get("groups")
            if isinstance(groups, dict):
                data = groups
            data[slug] = {
                "name": row.get("name") or "",
                "category": category,
                "subcategory": subcategory or "",
            }
            self._overrides_path().write_text(
                json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
            )
        except OSError as exc:
            self._emit_log(f"Could not save category override: {exc}")

    def _remove_category_overrides(self, rows: list[dict]) -> None:
        slugs = {str(row.get("group_slug") or "").strip() for row in rows}
        slugs.discard("")
        if not slugs:
            return
        try:
            data = self._load_overrides()
            changed = False
            for slug in slugs:
                if slug in data:
                    del data[slug]
                    changed = True
                groups = data.get("groups")
                if isinstance(groups, dict) and slug in groups:
                    del groups[slug]
                    changed = True
            if changed:
                self._overrides_path().write_text(
                    json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8"
                )
        except OSError as exc:
            self._emit_log(f"Could not update saved categories: {exc}")

    # ------------------------------------------------------------ context menu
    def _show_context_menu(self, position) -> None:
        item = self.tree.itemAt(position)
        if item is None:
            return
        if item not in self.tree.selectedItems():
            self.tree.clearSelection()
            item.setSelected(True)
            self._update_count()
        menu = QMenu(self)
        menu.addAction("Copy group link(s)", self.copy_selected_links)
        menu.addSeparator()
        for category in CONSOLIDATED_CATEGORIES:
            menu.addAction(
                f"Move to {category}",
                lambda checked=False, value=category: self.move_selected_groups(value, "(keep)"),
            )
        menu.addSeparator()
        menu.addAction("Remove from database", lambda: self.remove_selected_groups())
        menu.exec(self.tree.viewport().mapToGlobal(position))

    # ---------------------------------------------------------------- helpers
    def _emit_log(self, message: str) -> None:
        if self._log is not None:
            self._log(message)
