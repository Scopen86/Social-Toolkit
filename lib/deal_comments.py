"""Persist scraped Facebook comments so their prices can be mined later."""

from __future__ import annotations

import contextlib
from datetime import datetime, timezone

from lib import deal_extractor, deals_db

COMMENTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS comments (
    id INTEGER PRIMARY KEY,
    post_id TEXT,
    url TEXT,
    group_slug TEXT,
    author TEXT,
    text TEXT NOT NULL,
    reply_count INTEGER NOT NULL DEFAULT 0,
    price INTEGER,
    captured_at TEXT NOT NULL,
    UNIQUE (post_id, text)
)
"""


def save_comments(
    comments: list[dict],
    *,
    post_id: str | None,
    url: str = "",
    group_slug: str = "",
    db_path: str = deals_db.DEFAULT_DEALS_DB,
) -> int:
    """Store comments for a post; duplicates are ignored. Returns new rows."""
    if not comments:
        return 0
    captured_at = datetime.now(timezone.utc).isoformat()
    added = 0
    with contextlib.closing(deals_db._connect(db_path)) as connection:
        connection.execute(COMMENTS_SCHEMA)
        for comment in comments:
            text = (comment.get("text") or "").strip()
            if not text:
                continue
            price = deal_extractor.extract_price(text).get("price")
            cursor = connection.execute(
                "INSERT OR IGNORE INTO comments "
                "(post_id, url, group_slug, author, text, reply_count, price, captured_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    post_id,
                    url,
                    group_slug,
                    comment.get("author"),
                    text,
                    int(comment.get("reply_count") or 0),
                    price,
                    captured_at,
                ),
            )
            added += cursor.rowcount
        connection.commit()
    return added


def load_comments(
    db_path: str = deals_db.DEFAULT_DEALS_DB, post_id: str | None = None
) -> list[dict]:
    """Return stored comments, newest first, optionally for one post."""
    with contextlib.closing(deals_db._connect(db_path)) as connection:
        connection.execute(COMMENTS_SCHEMA)
        if post_id:
            rows = connection.execute(
                "SELECT * FROM comments WHERE post_id = ? ORDER BY reply_count DESC, id",
                (post_id,),
            )
        else:
            rows = connection.execute(
                "SELECT * FROM comments ORDER BY id DESC"
            )
        return [dict(row) for row in rows]
