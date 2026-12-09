"""SQLite persistence for extracted deal listings."""

from __future__ import annotations

import contextlib
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

LISTINGS_SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
    id INTEGER PRIMARY KEY,
    post_id TEXT,
    url TEXT NOT NULL,
    group_slug TEXT,
    product_key TEXT,
    product_raw TEXT,
    condition TEXT NOT NULL DEFAULT 'UNKNOWN',
    intent TEXT NOT NULL DEFAULT 'DISCUSSION',
    price REAL,
    is_placeholder INTEGER NOT NULL DEFAULT 0,
    is_best_offer INTEGER NOT NULL DEFAULT 0,
    is_suspect INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'NOT SOLD',
    confidence REAL NOT NULL DEFAULT 0.0,
    comment_count INTEGER,
    source TEXT NOT NULL DEFAULT 'post',
    reply_count INTEGER NOT NULL DEFAULT 0,
    message TEXT,
    specs TEXT,
    category TEXT,
    brand TEXT,
    model TEXT,
    posted_at TEXT,
    captured_at TEXT NOT NULL
)
"""

BASELINES_SCHEMA = """
CREATE TABLE IF NOT EXISTS baselines (
    product_key TEXT NOT NULL,
    condition TEXT NOT NULL,
    sample_count INTEGER NOT NULL,
    median_price REAL,
    trimmed_mean_price REAL,
    p25_price REAL,
    p75_price REAL,
    window_days INTEGER,
    computed_at TEXT NOT NULL,
    PRIMARY KEY (product_key, condition)
)
"""

ALERTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY,
    post_id TEXT,
    product_key TEXT,
    price REAL,
    baseline_median REAL,
    discount_pct REAL,
    tier TEXT,
    sent INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
)
"""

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

DEFAULT_DEALS_DB = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "tools",
    "facebook_group_repost",
    "data",
    "deals.db",
)


def _connect(db_path: str) -> sqlite3.Connection:
    resolved = os.path.abspath(os.path.expanduser(db_path))
    os.makedirs(os.path.dirname(resolved), exist_ok=True)
    connection = sqlite3.connect(resolved)
    connection.row_factory = sqlite3.Row
    connection.execute(LISTINGS_SCHEMA)
    connection.execute(BASELINES_SCHEMA)
    connection.execute(ALERTS_SCHEMA)
    connection.execute(COMMENTS_SCHEMA)
    columns = {row["name"] for row in connection.execute("PRAGMA table_info(listings)")}
    if "comment_count" not in columns:
        connection.execute("ALTER TABLE listings ADD COLUMN comment_count INTEGER")
    if "currency" in columns:
        connection.execute("ALTER TABLE listings DROP COLUMN currency")
    if "source" not in columns:
        connection.execute(
            "ALTER TABLE listings ADD COLUMN source TEXT NOT NULL DEFAULT 'post'"
        )
    if "reply_count" not in columns:
        connection.execute(
            "ALTER TABLE listings ADD COLUMN reply_count INTEGER NOT NULL DEFAULT 0"
        )
    if "message" not in columns:
        connection.execute("ALTER TABLE listings ADD COLUMN message TEXT")
    if "is_suspect" not in columns:
        connection.execute(
            "ALTER TABLE listings ADD COLUMN is_suspect INTEGER NOT NULL DEFAULT 0"
        )
    for column in ("specs", "category", "brand", "model"):
        if column not in columns:
            connection.execute(f"ALTER TABLE listings ADD COLUMN {column} TEXT")
    if "status" not in columns:
        connection.execute(
            "ALTER TABLE listings ADD COLUMN status TEXT NOT NULL DEFAULT 'NOT SOLD'"
        )
    connection.commit()
    return connection


def _format_price(price) -> str:
    if isinstance(price, (int, float)):
        return f"{price:,.0f}"
    return str(price)


def save_listing(
    listing: dict,
    *,
    post_id: str | None = None,
    url: str = "",
    group_slug: str = "",
    db_path: str = DEFAULT_DEALS_DB,
    log=None,
) -> bool:
    """Insert or update a listing row; returns True when a row was written.

    When ``log`` is given, one line describing the written row is emitted.
    """
    with contextlib.closing(_connect(db_path)) as connection:
        # One post can list several products and the same product can appear
        # at several prices in comments, so the dedup key is post + product
        # + price. IS handles missing product keys.
        product_key = listing.get("product_key")
        price = listing.get("price")
        if post_id:
            row = connection.execute(
                "SELECT id FROM listings WHERE post_id = ? AND product_key IS ? "
                "AND price IS ? ORDER BY id LIMIT 1",
                (post_id, product_key, price),
            ).fetchone()
        else:
            row = connection.execute(
                "SELECT id FROM listings WHERE url = ? AND product_key IS ? "
                "AND price IS ? ORDER BY id LIMIT 1",
                (url, product_key, price),
            ).fetchone()

        values = (
            post_id,
            url,
            group_slug,
            listing.get("product_key"),
            listing.get("product_raw"),
            listing.get("condition") or "UNKNOWN",
            listing.get("intent") or "DISCUSSION",
            listing.get("price"),
            1 if listing.get("is_placeholder") else 0,
            1 if listing.get("is_best_offer") else 0,
            1 if listing.get("is_suspect") else 0,
            listing.get("status") or "NOT SOLD",
            float(listing.get("confidence") or 0.0),
            listing.get("comment_count"),
            listing.get("source") or "post",
            int(listing.get("reply_count") or 0),
            listing.get("message"),
            listing.get("specs"),
            listing.get("category"),
            listing.get("brand"),
            listing.get("model"),
            listing.get("posted_at"),
            listing.get("captured_at") or "",
        )
        if row:
            connection.execute(
                "UPDATE listings SET post_id=?, url=?, group_slug=?, product_key=?, "
                "product_raw=?, condition=?, intent=?, price=?, is_placeholder=?, "
                "is_best_offer=?, is_suspect=?, status=?, confidence=?, comment_count=?, "
                "source=?, "
                "reply_count=?, message=?, specs=?, category=?, brand=?, model=?, "
                "posted_at=?, captured_at=? WHERE id=?",
                (*values, row["id"]),
            )
        else:
            connection.execute(
                "INSERT INTO listings "
                "(post_id, url, group_slug, product_key, product_raw, condition, intent, "
                "price, is_placeholder, is_best_offer, is_suspect, status, confidence, "
                "comment_count, source, reply_count, message, specs, category, "
                "brand, model, posted_at, captured_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                values,
            )
        connection.commit()
        if log:
            action = "updated" if row else "added"
            product = str(listing.get("product_raw") or listing.get("product_key") or "?")
            product = " ".join(product.split())[:80]
            log(
                f"DB {action} listing: post_id={post_id or '?'} "
                f"product={product!r} key={listing.get('product_key')} "
                f"price={_format_price(listing.get('price'))} "
                f"condition={listing.get('condition') or 'UNKNOWN'} "
                f"intent={listing.get('intent') or 'DISCUSSION'} "
                f"source={listing.get('source') or 'post'} "
                f"comments={listing.get('comment_count')} "
                f"group={group_slug or '?'} url={url or '?'}"
            )
        return True


def save_baselines(baselines: dict, db_path: str = DEFAULT_DEALS_DB, log=None) -> int:
    """Replace the stored price baselines with a freshly computed set."""
    now = datetime.now(timezone.utc).isoformat()
    with contextlib.closing(_connect(db_path)) as connection:
        connection.execute("DELETE FROM baselines")
        for baseline in baselines.values():
            connection.execute(
                "INSERT INTO baselines (product_key, condition, sample_count, "
                "median_price, trimmed_mean_price, p25_price, p75_price, "
                "window_days, computed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    baseline.get("product_key"),
                    baseline.get("condition") or "UNKNOWN",
                    int(baseline.get("sample_count") or 0),
                    baseline.get("median_price"),
                    baseline.get("trimmed_mean_price"),
                    baseline.get("p25_price"),
                    baseline.get("p75_price"),
                    int(baseline.get("window_days") or 0),
                    now,
                ),
            )
        connection.commit()
        if log:
            log(f"DB replaced baselines: {len(baselines)} item(s)")
        return len(baselines)


def load_baselines(db_path: str = DEFAULT_DEALS_DB) -> dict:
    """Return stored baselines keyed as ``product_key|condition``."""
    with contextlib.closing(_connect(db_path)) as connection:
        rows = [
            dict(row) for row in connection.execute("SELECT * FROM baselines")
        ]
    return {f"{row['product_key']}|{row['condition']}": row for row in rows}


def was_alerted(
    db_path: str,
    *,
    post_id: str | None,
    product_key: str | None,
    price: float | None,
    hours: int = 24,
) -> bool:
    """True when the same deal was already alerted within ``hours``."""
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    with contextlib.closing(_connect(db_path)) as connection:
        row = connection.execute(
            "SELECT 1 FROM alerts WHERE post_id IS ? AND product_key IS ? "
            "AND price IS ? AND created_at >= ? LIMIT 1",
            (post_id, product_key, price, cutoff),
        ).fetchone()
    return row is not None


def save_alert(
    db_path: str,
    *,
    post_id: str | None,
    product_key: str | None,
    price: float | None,
    baseline_median: float | None,
    discount_pct: float | None,
    tier: str | None,
    sent: bool,
    log=None,
) -> None:
    """Record a detected deal so later runs can deduplicate it."""
    with contextlib.closing(_connect(db_path)) as connection:
        connection.execute(
            "INSERT INTO alerts (post_id, product_key, price, baseline_median, "
            "discount_pct, tier, sent, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                post_id,
                product_key,
                price,
                baseline_median,
                discount_pct,
                tier,
                1 if sent else 0,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        connection.commit()
        if log:
            pct = f"{discount_pct:.0%}" if isinstance(discount_pct, (int, float)) else discount_pct
            log(
                f"DB recorded alert: post_id={post_id or '?'} key={product_key} "
                f"price={_format_price(price)} median={_format_price(baseline_median)} "
                f"discount={pct} tier={tier} sent={sent}"
            )


def delete_listings_for_post(db_path: str, post_id: str) -> int:
    """Delete every listing row for a post; returns rows removed."""
    with contextlib.closing(_connect(db_path)) as connection:
        cursor = connection.execute(
            "DELETE FROM listings WHERE post_id = ?", (post_id,)
        )
        connection.commit()
        return cursor.rowcount


def load_valid_sell_listings(db_path: str, product_key: str | None = None) -> list[dict]:
    """Return listings eligible to feed deal baselines."""
    sql = (
        "SELECT * FROM listings WHERE intent = 'SELL' AND is_placeholder = 0 "
        "AND is_best_offer = 0 AND is_suspect = 0 AND price IS NOT NULL"
    )
    params: list[Any] = []
    if product_key:
        sql += " AND product_key = ?"
        params.append(product_key)
    sql += " ORDER BY captured_at DESC"
    with contextlib.closing(_connect(db_path)) as connection:
        rows = [dict(row) for row in connection.execute(sql, params)]
        connection.commit()
        return rows


def save_comments(
    comments: list[dict],
    *,
    post_id: str | None,
    url: str = "",
    group_slug: str = "",
    db_path: str = DEFAULT_DEALS_DB,
    log=None,
) -> int:
    """Store visible comments for a post; duplicates are ignored. Returns new rows."""
    if not comments:
        return 0
    # Local import: the extractor stays independent of the DB layer.
    from lib import deal_extractor

    captured_at = datetime.now(timezone.utc).isoformat()
    added = 0
    with contextlib.closing(_connect(db_path)) as connection:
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
            if log and cursor.rowcount:
                snippet = " ".join(text.split())[:80]
                log(
                    f"DB added comment: post_id={post_id or '?'} "
                    f"author={comment.get('author') or '?'} price={_format_price(price)} "
                    f"replies={int(comment.get('reply_count') or 0)} text={snippet!r}"
                )
        connection.commit()
    return added


def load_comments(
    db_path: str = DEFAULT_DEALS_DB, post_id: str | None = None
) -> list[dict]:
    """Return stored comments, newest first, optionally for one post."""
    with contextlib.closing(_connect(db_path)) as connection:
        if post_id:
            rows = connection.execute(
                "SELECT * FROM comments WHERE post_id = ? ORDER BY reply_count DESC, id",
                (post_id,),
            )
        else:
            rows = connection.execute("SELECT * FROM comments ORDER BY id DESC")
        return [dict(row) for row in rows]
