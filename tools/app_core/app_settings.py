"""Persistent UI settings stored as JSON in the gitignored data directory."""

from __future__ import annotations

import json
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
_FB_DATA_DIR = PROJECT_ROOT / "tools" / "facebook_group_repost" / "data"
_AUTH_DIR = _FB_DATA_DIR / "auth"

DEFAULT_SETTINGS_PATH = _FB_DATA_DIR / "ui_settings.json"

# Field name -> default value. These mirror the paths the Tkinter UI used.
_FIELDS: dict[str, object] = {
    "cookies_file": str(_AUTH_DIR / "facebook_cookies.json"),
    "groups_db": str(_FB_DATA_DIR / "facebook_groups.db"),
    "posts_db": str(_FB_DATA_DIR / "posts.db"),
    "deals_db": str(_FB_DATA_DIR / "deals.db"),
    "discord_auth_file": str(
        PROJECT_ROOT / "tools" / "discord_interaction" / "data" / "discord_auth.json"
    ),
    "image_dir": str(_FB_DATA_DIR / "Images"),
    "repost_content_file": str(_FB_DATA_DIR / "content.txt"),
    "ntfy_topic": "social-deals",
    "deal_max_posts": 50,
    "deal_use_llm": False,
    "deal_marketplace": False,
    "deal_search_query": "",
    "deal_model": "gemini-3.1-flash-lite",
    "theme": "dark",
}


class AppSettings:
    """User paths and preferences persisted to ``ui_settings.json``.

    Attributes are plain fields (``settings.groups_db`` etc.); call ``save()``
    after changing them. Unknown keys in the file are ignored so older/newer
    files stay loadable.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else DEFAULT_SETTINGS_PATH
        for name, default in _FIELDS.items():
            setattr(self, name, default)
        self._load()
        if self.theme not in ("dark", "light"):
            self.theme = "dark"
        try:
            self.deal_max_posts = int(self.deal_max_posts)
        except (TypeError, ValueError):
            self.deal_max_posts = 50

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        for name in _FIELDS:
            if name in raw:
                setattr(self, name, raw[name])

    def as_dict(self) -> dict[str, object]:
        return {name: getattr(self, name) for name in _FIELDS}

    def save(self) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(self.as_dict(), ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        os.replace(tmp_path, self.path)
        return self.path
