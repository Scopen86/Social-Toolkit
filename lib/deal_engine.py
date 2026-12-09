"""Deal baselines, scoring, and threshold evaluation for group listings."""

from __future__ import annotations

import statistics
from datetime import datetime, timedelta, timezone

MIN_BASELINE_SAMPLES = 5
DEFAULT_WINDOW_DAYS = 30
GOOD_DEAL_MIN_DISCOUNT = 0.20
SUSPECT_PRICE_RATIO = 0.25
HIGH_INTEREST_COMMENTS = 3
# Priced posts only need one comment as a spam floor; posts whose prices come
# from comments (market-day posts) need a real demand signal.
MIN_COMMENTS_PRICED = 1
MIN_COMMENTS_FROM_COMMENTS = 3

# Category-only keys are too coarse to compare prices ("monitor", "ram", ...).
GENERIC_PRODUCT_KEYS = {
    "monitor", "manhinh", "ram", "keyboard", "banphim", "mouse", "chuot",
    "headset", "tainghe", "vga", "cpu", "main", "mainboard", "nguon", "psu",
    "case", "ssd", "hdd", "nvme", "laptop", "iphone", "samsung", "unknown",
}


def interest_level(comment_count: int | None) -> str:
    """Coarse buyer-interest signal from a post's comment count."""
    if comment_count is None:
        return "UNKNOWN"
    return "HIGH" if comment_count >= HIGH_INTEREST_COMMENTS else "LOW"


def rolling_median(prices: list[float]) -> float:
    """Return the median of a list of prices, or 0.0 for an empty list."""
    if not prices:
        return 0.0
    return float(statistics.median(prices))


def _window_cutoff(window_days: int):
    if not window_days or window_days <= 0:
        return None
    # Keep the cutoff naive-UTC to match the normalized posting timestamps below.
    return datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=window_days)


def _in_window(listing: dict, cutoff) -> bool:
    posted_at = listing.get("posted_at")
    if not cutoff or not posted_at:
        return True
    try:
        posted_dt = posted_at
        if isinstance(posted_dt, str):
            posted_dt = datetime.fromisoformat(posted_dt.replace("Z", "+00:00"))
        if posted_dt.tzinfo:
            posted_dt = posted_dt.astimezone(timezone.utc).replace(tzinfo=None)
        return posted_dt >= cutoff
    except (ValueError, TypeError):
        return True


def item_key(listing: dict) -> str:
    """Baseline bucket for a listing: canonical product plus condition."""
    return f"{(listing.get('product_key') or 'unknown')}|{(listing.get('condition') or 'UNKNOWN')}"


def compute_baselines(listings: list[dict], window_days: int = DEFAULT_WINDOW_DAYS) -> dict:
    """Compute baselines per item from valid SELL listings in the window."""
    cutoff = _window_cutoff(window_days)
    grouped: dict[str, list[dict]] = {}
    for listing in listings:
        if listing.get("intent") != "SELL":
            continue
        if listing.get("is_placeholder") or listing.get("is_best_offer"):
            continue
        if not listing.get("price"):
            continue
        # Without a specific product key, unrelated items would share one
        # baseline and produce false "good deals"; leave them out.
        product_key = listing.get("product_key")
        if not product_key or product_key in GENERIC_PRODUCT_KEYS:
            continue
        if not _in_window(listing, cutoff):
            continue
        grouped.setdefault(item_key(listing), []).append(listing)

    baselines = {}
    for key, item_listings in grouped.items():
        prices = [float(listing["price"]) for listing in item_listings]
        if len(prices) >= 5:
            # Drop wild outliers (model numbers, whole-PC prices under a part
            # key, ...) so one bad row cannot skew the baseline.
            rough = rolling_median(prices)
            kept = [p for p in prices if rough / 5 <= p <= rough * 5]
            if len(kept) >= 5:
                prices = kept
        median = rolling_median(prices)
        trimmed_prices = sorted(prices)[1:-1] if len(prices) > 4 else prices
        trimmed_mean = float(statistics.mean(trimmed_prices)) if trimmed_prices else median
        baselines[key] = {
            "product_key": key.split("|")[0],
            "condition": key.split("|")[1],
            "sample_count": len(prices),
            "median_price": median,
            "trimmed_mean_price": trimmed_mean,
            "p25_price": float(statistics.quantiles(prices, n=4)[0]) if len(prices) >= 2 else median,
            "p75_price": float(statistics.quantiles(prices, n=4)[2]) if len(prices) >= 2 else median,
            "window_days": window_days,
        }
    return baselines


def evaluate_deal(listing: dict, baseline: dict) -> dict:
    """Score a listing against its item baseline and decide alert eligibility."""
    result = {
        "listing": listing,
        "baseline": baseline,
        "is_good_deal": False,
        "deal_score": 0.0,
        "tier": "NONE",
        "reason": "INSUFFICIENT_BASELINE",
        "discount_pct": 0.0,
        "savings_abs": 0.0,
        "comment_count": listing.get("comment_count"),
        "interest": interest_level(listing.get("comment_count")),
        "source": listing.get("source") or "post",
        "reply_count": listing.get("reply_count") or 0,
    }

    if baseline.get("sample_count", 0) < MIN_BASELINE_SAMPLES:
        return result

    median = baseline.get("median_price") or 0.0
    price = listing.get("price") or 0.0
    if not median or not price:
        return result

    if price < (median * SUSPECT_PRICE_RATIO):
        result["reason"] = "SUSPECT_PRICE"
        return result

    discount_pct = (median - price) / median
    savings_abs = median - price

    meets_discount = discount_pct >= GOOD_DEAL_MIN_DISCOUNT

    score = 0.0
    if meets_discount:
        score = 100.0
        result["is_good_deal"] = True
        result["tier"] = "HIGH"
        result["reason"] = "GOOD_DEAL"
    else:
        result["tier"] = "NONE"
        result["reason"] = "NOT_DEAL"

    result["discount_pct"] = discount_pct
    result["savings_abs"] = savings_abs
    result["deal_score"] = round(score, 2)
    return result
