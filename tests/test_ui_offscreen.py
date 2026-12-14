"""Offscreen smoke test for the PySide6 UI (no display, no Facebook/Discord).

Builds the real ``MainWindow`` against the local data directory, navigates
every page at the 900x700 minimum size, and exercises the task queue,
group picker, media composer, Discord JSON validation and settings
round-trip. Run directly:

    python tests/test_ui_offscreen.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from PySide6.QtWidgets import QApplication, QMessageBox, QScrollArea  # noqa: E402

# Never block on modal dialogs under the offscreen platform.
QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)  # type: ignore[misc]
QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)  # type: ignore[misc]
QMessageBox.critical = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)  # type: ignore[misc]
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)  # type: ignore[misc]

from tools.app_core.app_settings import AppSettings  # noqa: E402
from tools.ui.main_window import MainWindow  # noqa: E402


def assert_no_overlap(layout, path: str) -> None:
    """Fail if any layout siblings overlap or escape their parent widget."""
    parent = layout.parentWidget()
    rects = []
    for index in range(layout.count()):
        item = layout.itemAt(index)
        if item is None or item.isEmpty():
            continue
        geo = item.geometry()
        if geo.width() <= 0 or geo.height() <= 0:
            continue
        rects.append((index, geo))
        if parent is not None:
            bounds = parent.rect()
            assert geo.left() >= bounds.left() - 1 and geo.top() >= bounds.top() - 1, (
                f"{path} item {index} escapes its parent: {geo} vs {bounds}"
            )
            assert geo.right() <= bounds.right() + 1 and geo.bottom() <= bounds.bottom() + 1, (
                f"{path} item {index} escapes its parent: {geo} vs {bounds}"
            )
        sub = item.layout()
        if sub is not None:
            assert_no_overlap(sub, f"{path}/{index}")
        widget = item.widget()
        if widget is not None and widget.layout() is not None:
            assert_no_overlap(widget.layout(), f"{path}/{type(widget).__name__}#{index}")
    for left in range(len(rects)):
        for right in range(left + 1, len(rects)):
            assert not rects[left][1].intersects(rects[right][1]), (
                f"{path}: items {rects[left][0]} and {rects[right][0]} overlap "
                f"{rects[left][1]} / {rects[right][1]}"
            )


def main() -> int:
    app = QApplication(sys.argv)

    defaults = AppSettings()
    with tempfile.TemporaryDirectory() as tmp:
        settings = AppSettings(Path(tmp) / "ui_settings.json")
        for field in (
            "cookies_file", "groups_db", "posts_db", "deals_db",
            "discord_auth_file", "image_dir", "repost_content_file",
        ):
            setattr(settings, field, getattr(defaults, field))
        settings.theme = "dark"
        settings.save()

        window = MainWindow(settings)
        window.apply_initial_theme(app)
        window.show()
        app.processEvents()

        # Every page builds and navigates at minimum size.
        assert set(window.pages) == {
            "Dashboard", "Repost", "Post Actions", "Deal Watch", "Discord", "Settings"
        }
        window.resize(900, 700)
        for name in window.pages:
            window.navigate_to(name)
            app.processEvents()

        # Layout guard: at the minimum window size no page may be wider than
        # its scroll viewport, otherwise content is clipped at the right edge.
        for name, page in window.pages.items():
            window.navigate_to(name)
            app.processEvents()
            area = page.findChild(QScrollArea, "pageScroll")
            if area is None:
                continue
            inner = area.widget()
            assert inner is not None
            assert (
                inner.minimumSizeHint().width() <= area.viewport().width()
            ), f"{name} page is wider than its viewport ({inner.minimumSizeHint().width()} > {area.viewport().width()})"
            assert not area.horizontalScrollBar().isVisible(), (
                f"{name} page needs horizontal scrolling at the minimum size"
            )
            # The scroll host reports the content minimum for its width as its
            # height so tall child widgets cannot add hundreds of pixels of
            # dead scroll space below the last card - and no sibling may be
            # squeezed/overlapped when that height is allocated.
            required = inner.layout().totalMinimumHeightForWidth(inner.width())
            assert inner.sizeHint().height() == required, (
                f"{name} scroll host height hint {inner.sizeHint().height()} != content minimum {required}"
            )
            # A few px of slack (splitter handle, rounding) is fine; the bug
            # this guards against was hundreds of px of dead scroll space.
            assert inner.height() <= max(area.viewport().height(), required) + 24, (
                f"{name} scroll content is {inner.height()}px tall but only {required}px is required"
            )
            assert_no_overlap(inner.layout(), name)
        window.navigate_to("Repost")
        app.processEvents()

        # Top bar controls must fit next to each other without covering the
        # status text at the minimum width.
        topbar = window.status_pill.parentWidget()
        assert topbar.minimumSizeHint().width() <= topbar.width()
        pill = window.status_pill.geometry()
        assert pill.right() < topbar.width(), "status pill is clipped by the top bar"

        # Group picker loads the real DB and honours search/selection rules.
        picker = window.pages["Repost"].group_picker
        total = len(picker.groups())
        assert total > 0, "expected groups in the local database"
        picker.search_edit.setText("zzz-no-match-zzz")
        app.processEvents()
        assert picker.tree.topLevelItemCount() == 0
        picker.search_edit.setText("")
        picker.select_all_visible()
        app.processEvents()
        visible = sum(1 for row in picker.groups() if not row.get("is_hidden"))
        assert len(picker.selected_urls()) == visible
        picker.clear_selection()

        # Media composer: add, reorder, remove (PIL-generated images).
        from PIL import Image

        media_dir = Path(tmp) / "media"
        media_dir.mkdir()
        paths = []
        for index, color in enumerate([(255, 0, 0), (0, 255, 0), (0, 0, 255)]):
            path = media_dir / f"img{index}.png"
            Image.new("RGB", (40, 30), color).save(path)
            paths.append(str(path))
        composer = window.pages["Repost"].media_composer
        composer.set_media_paths(paths)
        app.processEvents()
        assert composer.get_media_paths() == paths
        composer.select_index(2)
        composer.move_selected(-1)
        app.processEvents()
        assert composer.get_media_paths()[1] == paths[2]
        composer.remove_at(0)
        assert len(composer.get_media_paths()) == 2

        # Discord JSON validation indicator.
        discord = window.pages["Discord"]
        discord.options_edit.setPlainText('[{"name": "x"}]')
        app.processEvents()
        assert discord.json_is_valid()
        discord.options_edit.setPlainText("{oops")
        app.processEvents()
        assert not discord.json_is_valid()

        # Unified task queue: cancel drops queued work, callbacks run.
        done: list[str] = []

        def slow():
            time.sleep(0.4)
            window.tasks.raise_if_cancelled()
            done.append("slow")

        window.tasks.submit("slow-task", slow, requires_browser=False)
        window.tasks.submit("queued-task", lambda: done.append("queued"), requires_browser=False)
        time.sleep(0.1)
        window.tasks.cancel()
        deadline = time.time() + 5
        while time.time() < deadline and window.tasks.is_busy:
            app.processEvents()
            time.sleep(0.05)
        app.processEvents()
        assert "queued" not in done

        results: list = []
        window.tasks.submit(
            "cb-task", lambda: 42, requires_browser=False,
            on_success=lambda result: results.append(result),
        )
        deadline = time.time() + 5
        while time.time() < deadline and window.tasks.is_busy:
            app.processEvents()
            time.sleep(0.05)
        app.processEvents()
        assert results == [42]

        window.close()
        app.processEvents()
    print("test_ui_offscreen: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
