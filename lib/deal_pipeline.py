"""End-to-end deal pipeline: extract, persist, baseline, evaluate, alert."""

from __future__ import annotations

import re
from datetime import datetime, timezone

from lib import (
    deal_engine,
    deal_extractor,
    deal_llm,
    deals_db,
)

DEFAULT_NTFY_TOPIC = "social-deals"


def process_postings(
    postings: list[dict],
    *,
    db_path: str = deals_db.DEFAULT_DEALS_DB,
    ntfy_topic: str = DEFAULT_NTFY_TOPIC,
    send_alert=deal_engine.send_good_deal,
    llm_extract=None,
    log=print,
) -> list[dict]:
    """Run the deal pipeline over a batch of scraped postings.

    Keyword extraction is always the first pass. If ``llm_extract`` is given,
    its per-item listings are merged in as an extra pass. Returns the alerts
    that were sent.
    """
    alerts_sent: list[dict] = []
    llm_results = llm_extract(deal_llm.postings_to_items(postings)) if llm_extract else None
    listings: list[dict] = []
    logged_skips: set[tuple] = set()

    def add_listing(listing, posting, source, replies, seen):
        listing.update(
            {
                "post_id": posting.get("post_id"),
                "url": posting.get("url") or "",
                "group_slug": posting.get("group_slug") or "",
                "posted_at": posting.get("posted_at"),
                "comment_count": posting.get("comment_count"),
                "reply_count": replies,
                "source": source,
                "captured_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        def skip(reason):
            marker = (listing.get("post_id"), reason)
            if marker not in logged_skips:
                logged_skips.add(marker)
                log(f"Skipping {listing.get('post_id')}: {reason}")

        if listing.get("is_placeholder") or listing.get("price") is None:
            skip("no listed price (ib/pm).")
            return
        comments_count = listing.get("comment_count")
        min_comments = (
            deal_engine.MIN_COMMENTS_FROM_COMMENTS
            if source == "comment"
            else deal_engine.MIN_COMMENTS_PRICED
        )
        if comments_count is not None and comments_count < min_comments:
            skip(f"{comments_count} comment(s) (< {min_comments}).")
            return
        signature = (listing.get("product_key"), listing["price"])
        if signature in seen:
            return
        seen.add(signature)
        deals_db.save_listing(
            listing,
            post_id=listing.get("post_id"),
            url=listing.get("url") or "",
            group_slug=listing.get("group_slug") or "",
            db_path=db_path,
            log=log,
        )
        listings.append(listing)

    for index, posting in enumerate(postings):
        # Comments often carry the real prices (e.g. "họp chợ" market posts),
        # so treat them as sources too. Reply-rich comments are processed first
        # so they win exact-price dedup.
        sources = [("post", posting.get("message") or "", 0)]
        deals_db.save_comments(
            posting.get("comments") or [],
            post_id=posting.get("post_id"),
            url=posting.get("url") or "",
            group_slug=posting.get("group_slug") or "",
            db_path=db_path,
            log=log,
        )
        comments = sorted(
            posting.get("comments") or [],
            key=lambda comment: comment.get("reply_count") or 0,
            reverse=True,
        )
        for comment in comments:
            sources.append(
                ("comment", comment.get("text") or "", comment.get("reply_count") or 0)
            )

        seen: set[tuple] = set()
        for source, text, replies in sources:
            if deal_extractor.has_shopee_link(text):
                log(f"Skipping {posting.get('post_id')} ({source}): Shopee link.")
                continue
            for listing in deal_extractor.extract_listings(text):
                add_listing(listing, posting, source, replies, seen)

        if llm_results and index < len(llm_results):
            for entry in llm_results[index] or []:
                product = str(entry.get("product") or "").strip()
                if not product:
                    continue
                _, key = deal_extractor.normalize_product(product)
                key = key or re.sub(r"[^a-z0-9]+", "", product.lower())
                add_listing(
                    {
                        "intent": "SELL",
                        "condition": entry.get("condition") or "UNKNOWN",
                        "price": entry.get("price"),
                        "product_raw": product,
                        "product_key": key,
                        "is_placeholder": False,
                        "is_best_offer": False,
                        "confidence": 0.9,
                    },
                    posting,
                    "llm",
                    0,
                    seen,
                )

    history = deals_db.load_valid_sell_listings(db_path)
    baselines = deal_engine.compute_baselines(history)
    deals_db.save_baselines(baselines, db_path, log=log)
    for listing in listings:
        if listing.get("status") == "SOLD":
            continue  # keep the price history, but never alert on sold items
        key = deal_engine.item_key(listing)
        baseline = baselines.get(key)
        if baseline is None:
            continue
        evaluation = deal_engine.evaluate_deal(listing, baseline)
        if not evaluation.get("is_good_deal"):
            continue
        if deals_db.was_alerted(
            db_path,
            post_id=listing.get("post_id"),
            product_key=listing.get("product_key"),
            price=listing.get("price"),
        ):
            log(f"Already alerted within 24h: {listing.get('post_id')} {key}")
            continue
        sent = send_alert(listing, baseline, evaluation, ntfy_topic, log=log)
        deals_db.save_alert(
            db_path,
            post_id=listing.get("post_id"),
            product_key=listing.get("product_key"),
            price=listing.get("price"),
            baseline_median=baseline.get("median_price"),
            discount_pct=evaluation.get("discount_pct"),
            tier=evaluation.get("tier"),
            sent=sent,
            log=log,
        )
        alerts_sent.append(
            {
                "listing": listing,
                "evaluation": evaluation,
                "sent": sent,
            }
        )

    return alerts_sent
