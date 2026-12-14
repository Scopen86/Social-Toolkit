"""Unified PySide6 app for the Discord and Facebook tools.

Entry points ``tools/social_toolkit_gui.py``,
``tools/social_toolkit_gui.pyw`` and ``run_gui.vbs`` all launch this module.
The legacy Tkinter tabs (``facebook_tab.py`` / ``discord_tab.py``) are kept
for reference but are no longer imported here.
"""

from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))


def main() -> int:
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError as exc:  # pragma: no cover - exercised by hand
        print(
            "PySide6 is not installed. Install dependencies first:\n"
            "    pip install -r requirements.txt",
            file=sys.stderr,
        )
        raise SystemExit(1) from exc

    from tools.app_core.app_settings import AppSettings
    from tools.ui.main_window import MainWindow
    from tools.ui.theme import apply_theme

    app = QApplication(sys.argv)
    app.setApplicationName("Social Toolkit")
    settings = AppSettings()
    apply_theme(app, settings.theme)

    window = MainWindow(settings)
    window.apply_initial_theme(app)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
