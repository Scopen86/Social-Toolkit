"""Plausibility checks for extracted VND prices.

Facebook marketplace text is noisy: model numbers ("4060"), years ("2027"),
quantities, and phone numbers are easily mistaken for prices. These ranges
catch the obvious nonsense before a row can feed a baseline.
"""

from __future__ import annotations

MIN_PRICE = 20_000
MAX_PRICE = 200_000_000

# (matching key fragments, plausible min, plausible max) in VND, checked in order.
CATEGORY_RANGES = (
    (("rtx", "gtx", "rx", "vga", "gpu"), 300_000, 120_000_000),
    (("laptop", "macbook", "thinkpad", "dell", "lenovo"), 1_000_000, 200_000_000),
    (("iphone", "samsung", "iphone"), 500_000, 120_000_000),
    (("monitor", "man-hinh"), 200_000, 40_000_000),
    (("keyboard", "keychron", "ban-phim"), 50_000, 15_000_000),
    (("mouse", "chuot", "logitechg"), 20_000, 5_000_000),
    (("headset", "tai-nghe", "headphone"), 30_000, 10_000_000),
    (("ram",), 50_000, 20_000_000),
    (("ssd", "nvme", "hdd"), 50_000, 25_000_000),
    (("cpu",), 100_000, 30_000_000),
    (("main", "mainboard"), 200_000, 30_000_000),
    (("psu", "nguon"), 100_000, 10_000_000),
    (("case", "bo-may-tinh"), 100_000, 80_000_000),
)


def price_range(product_key: str | None) -> tuple[int, int]:
    """Return the plausible VND range for a product key."""
    key = (product_key or "").lower()
    for fragments, low, high in CATEGORY_RANGES:
        if any(fragment in key for fragment in fragments):
            return low, high
    return MIN_PRICE, MAX_PRICE


def validate_price(product_key: str | None, price) -> tuple[bool, str]:
    """Return ``(ok, reason)`` for a price against absolute and category limits."""
    if not isinstance(price, (int, float)) or price <= 0:
        return False, "NO_PRICE"
    if price < MIN_PRICE:
        return False, "TOO_LOW"
    if price > MAX_PRICE:
        return False, "TOO_HIGH"
    low, high = price_range(product_key)
    if price < low:
        return False, "BELOW_CATEGORY_RANGE"
    if price > high:
        return False, "ABOVE_CATEGORY_RANGE"
    return True, "OK"
