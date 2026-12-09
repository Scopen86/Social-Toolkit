"""Re-read posts in the deals database and reclassify them with an LLM.

Opens each stored post on Facebook, extracts the post text and comments, asks
Gemma to classify intent / condition / listings, then replaces the stored rows
for that post. Posts whose Gemma call fails keep their existing rows.
"""

import argparse
import os
import re
import sys
from datetime import datetime, timezone

from selenium import webdriver
from selenium.webdriver.chrome.options import Options

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
AUTH_DIR = os.path.join(DATA_DIR, "auth")
DEFAULT_DEALS_DB = os.path.join(DATA_DIR, "deals.db")

if ROOT_DIR not in sys.path:
    sys.path.append(ROOT_DIR)

from lib import (
    deal_comments,
    deal_engine,
    deal_extractor,
    deal_llm,
    deal_validation,
    deals_db,
)
from lib.facebook_engine import get_dialog, login

def _backfill_product_keys(db_path: str, log=print) -> int:
    """Re-derive generic/missing keys and specs from stored text (no network)."""
    connection = deals_db._connect(db_path)
    updated = 0
    try:
        rows = [
            dict(row)
            for row in connection.execute(
                "SELECT id, product_key, product_raw, message, specs FROM listings "
                "WHERE product_raw IS NOT NULL OR message IS NOT NULL"
            )
        ]
        generic = deal_engine.GENERIC_PRODUCT_KEYS
        for row in rows:
            source = row["product_raw"] or row["message"] or ""
            changes = {}
            # Product names are authoritative, so always re-derive from them;
            # message-only rows are only filled when nothing specific is stored.
            if row["product_raw"] or row["product_key"] is None or row["product_key"] in generic:
                key = deal_extractor.product_key_from_name(source)
                if key and key != row["product_key"]:
                    changes["product_key"] = key
            if not row["specs"]:
                specs = deal_extractor.extract_specs(source)
                if specs:
                    changes["specs"] = specs
            if not changes:
                continue
            assignments = ", ".join(f"{column} = ?" for column in changes)
            connection.execute(
                f"UPDATE listings SET {assignments} WHERE id = ?",
                (*changes.values(), row["id"]),
            )
            updated += 1
        connection.commit()
    finally:
        connection.close()
    log(f"Backfilled keys/specs for {updated} row(s)")
    return updated


def _sanitize_prices(db_path: str, log=print) -> int:
    """Flag stored rows whose price is implausible for their product."""
    connection = deals_db._connect(db_path)
    flagged = 0
    try:
        rows = [
            dict(row)
            for row in connection.execute(
                "SELECT id, product_key, price, is_suspect FROM listings "
                "WHERE price IS NOT NULL"
            )
        ]
        for row in rows:
            ok, reason = deal_validation.validate_price(row["product_key"], row["price"])
            suspect = 0 if ok else 1
            if suspect == row["is_suspect"]:
                continue
            connection.execute(
                "UPDATE listings SET is_suspect = ? WHERE id = ?", (suspect, row["id"])
            )
            flagged += 1
            if suspect:
                log(f"id {row['id']}: suspect {row['price']:,.0f} ({reason})")
        connection.commit()
    finally:
        connection.close()
    log(f"Sanitized {flagged} row(s)")
    return flagged


def _categorize_products(
    db_path: str, model: str, batch_size: int, log=print
) -> int:
    """Fill category/brand/model for stored product names (no Chrome needed)."""
    connection = deals_db._connect(db_path)
    try:
        names = [
            row[0]
            for row in connection.execute(
                "SELECT DISTINCT product_raw FROM listings "
                "WHERE product_raw IS NOT NULL AND product_raw != '' "
                "AND (category IS NULL OR brand IS NULL OR model IS NULL)"
            )
        ]
    finally:
        connection.close()
    if not names:
        log("No product names need categorizing.")
        return 0
    log(f"Categorizing {len(names)} product name(s)")
    results = deal_llm.categorize_products(
        names, model=model, batch_size=batch_size, log=log
    )
    if results is None:
        log("LLM returned nothing; categories unchanged.")
        return 0
    updated = 0
    connection = deals_db._connect(db_path)
    try:
        for name, info in zip(names, results):
            if not info:
                continue
            cursor = connection.execute(
                "UPDATE listings SET category = ?, brand = ?, model = ? "
                "WHERE product_raw = ?",
                (info["category"], info["brand"], info["model"], name),
            )
            updated += cursor.rowcount
        connection.commit()
    finally:
        connection.close()
    log(f"Categorized {updated} row(s)")
    return updated


def _post_ids(
    db_path: str, limit: int | None = None, include_rechecked: bool = False
) -> list[dict]:
    connection = deals_db._connect(db_path)
    try:
        sql = (
            "SELECT post_id, MAX(url) AS url, MAX(group_slug) AS group_slug, "
            "MAX(comment_count) AS comment_count, MAX(posted_at) AS posted_at, "
            "MAX(CASE WHEN source = 'gemma-recheck' THEN 1 ELSE 0 END) AS rechecked "
            "FROM listings "
            "WHERE post_id IS NOT NULL GROUP BY post_id ORDER BY MIN(id)"
        )
        rows = [dict(row) for row in connection.execute(sql)]
    finally:
        connection.close()
    if not include_rechecked:
        rows = [row for row in rows if not row.get("rechecked")]
    return rows[:limit] if limit else rows


def _read_posts(driver, posts, log):
    items = []
    for index, post in enumerate(posts):
        log(f"Reading post {index + 1}/{len(posts)}: {post['post_id']}")
        dialog = get_dialog(driver, post["url"], log=log)
        if dialog is None:
            items.append(None)
            continue
        try:
            from lib.facebook_engine import extract_post_details

            details = extract_post_details(dialog, post["url"])
        except Exception as exc:
            log(f"Could not read {post['post_id']}: {exc}")
            items.append(None)
            continue
        items.append(
            {
                "post": post,
                "text": details.get("message") or "",
                "comments": details.get("comments") or [],
                "comment_count": details.get("comment_count"),
                "posted_at": post.get("posted_at"),
            }
        )
    return items


def _apply(db_path, item, classification, log):
    post = item["post"]
    post_id = post["post_id"]
    now = datetime.now(timezone.utc).isoformat()
    stored_comments = deal_comments.save_comments(
        item["comments"],
        post_id=post_id,
        url=post["url"] or "",
        group_slug=post.get("group_slug") or "",
        db_path=db_path,
    )
    if stored_comments:
        log(f"{post_id}: stored {stored_comments} comment(s)")
    removed = deals_db.delete_listings_for_post(db_path, post_id)
    written = 0
    for listing in classification["listings"]:
        price = listing.get("price")
        if not isinstance(price, (int, float)) or price <= 0:
            continue
        product = str(listing.get("product") or "").strip()
        product_key = deal_extractor.product_key_from_name(product or item["text"])
        ok, reason = deal_validation.validate_price(product_key, price)
        if not ok:
            log(f"{post_id}: suspect price {price:,.0f} ({reason}) for {ascii(product[:40])}")
        deals_db.save_listing(
            {
                "intent": classification.get("intent") or "DISCUSSION",
                "condition": listing.get("condition")
                or classification.get("condition")
                or "UNKNOWN",
                "price": int(price),
                "product_raw": product or None,
                "product_key": product_key,
                "specs": listing.get("specs")
                or deal_extractor.extract_specs(f"{product} {item['text']}"),
                "status": deal_extractor.detect_status(item["text"]),
                "is_suspect": 0 if ok else 1,
                "confidence": 0.95,
                "comment_count": item["comment_count"],
                "source": "gemma-recheck",
                "reply_count": 0,
                "message": item["text"],
                "posted_at": item["posted_at"],
                "captured_at": now,
            },
            post_id=post_id,
            url=post["url"] or "",
            group_slug=post.get("group_slug") or "",
            db_path=db_path,
        )
        written += 1
    if not written:
        # Keep a record of the post without feeding it into price baselines.
        deals_db.save_listing(
            {
                "intent": classification.get("intent") or "DISCUSSION",
                "condition": classification.get("condition") or "UNKNOWN",
                "price": None,
                "is_placeholder": True,
                "confidence": 0.95,
                "comment_count": item["comment_count"],
                "source": "gemma-recheck",
                "message": item["text"],
                "posted_at": item["posted_at"],
                "captured_at": now,
            },
            post_id=post_id,
            url=post["url"] or "",
            group_slug=post.get("group_slug") or "",
            db_path=db_path,
        )
        written += 1
    log(f"{post_id}: replaced {removed} row(s) with {written}")


def main():
    log = print
    parser = argparse.ArgumentParser(
        description="Re-read and reclassify deals database rows with Gemma"
    )
    parser.add_argument("-l", "--login", action="store_true")
    parser.add_argument(
        "--credential_file",
        default=os.path.join(AUTH_DIR, "facebook_credentials.txt"),
    )
    parser.add_argument(
        "--cookies_file", default=os.path.join(AUTH_DIR, "facebook_cookies.json")
    )
    parser.add_argument("--deals_db", default=DEFAULT_DEALS_DB)
    parser.add_argument("--model", default="gemini-3.1-flash-lite")
    parser.add_argument("--batch-size", type=int, default=deal_llm.DEFAULT_BATCH_SIZE)
    parser.add_argument(
        "--pause", type=float, default=0, help="Seconds to wait between model requests"
    )
    parser.add_argument("--limit", type=int, default=None, help="Only the first N posts")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Recheck posts that were already rechecked",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Classify and print, do not write"
    )
    parser.add_argument(
        "--keys-only",
        action="store_true",
        help="Only backfill missing product keys from stored text (no network)",
    )
    parser.add_argument(
        "--sanitize",
        action="store_true",
        help="Only flag implausible stored prices as suspect (no network)",
    )
    parser.add_argument(
        "--categorize",
        action="store_true",
        help="Fill category/brand/model from stored product names via the LLM",
    )
    args = parser.parse_args()

    if args.keys_only:
        _backfill_product_keys(args.deals_db, log)
        return 0
    if args.sanitize:
        _sanitize_prices(args.deals_db, log)
        return 0
    if args.categorize:
        if not deal_llm.api_key_available():
            log("No GEMINI_API_KEY / GOOGLE_API_KEY found; aborting.")
            return 1
        _categorize_products(
            args.deals_db, args.model, args.batch_size, log
        )
        return 0

    if not deal_llm.api_key_available():
        log("No GEMINI_API_KEY / GOOGLE_API_KEY found; aborting.")
        return 1

    posts = _post_ids(args.deals_db, args.limit, args.force)
    log(f"{len(posts)} post(s) to recheck in {args.deals_db}")
    if not posts:
        return 0

    driver = webdriver.Chrome(options=Options())
    driver.maximize_window()
    try:
        login(
            driver=driver,
            use_cookies=not args.login,
            credential_file=args.credential_file,
            cookies_file=args.cookies_file,
        )
        items = _read_posts(driver, posts, log)
    finally:
        driver.quit()

    readable = [item for item in items if item]
    log(f"{len(readable)} post(s) read successfully")
    if not readable:
        return 0

    classifications = deal_llm.classify_posts(
        [{"text": item["text"], "comments": item["comments"]} for item in readable],
        model=args.model,
        batch_size=args.batch_size,
        pause=args.pause,
        log=log,
    )
    if classifications is None:
        log("Gemma returned nothing; no rows were changed.")
        return 1

    updated = skipped = 0
    for item, classification in zip(readable, classifications):
        if classification is None:
            skipped += 1
            log(f"{item['post']['post_id']}: LLM failed, keeping existing rows")
            continue
        if args.dry_run:
            log(f"{item['post']['post_id']}: {classification}")
            updated += 1
            continue
        _apply(args.deals_db, item, classification, log)
        updated += 1
    log(f"Done. Updated {updated} post(s), skipped {skipped}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
