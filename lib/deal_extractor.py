"""Extract product, price, condition, and intent values from group post text."""

from __future__ import annotations

import re
import unicodedata

# Absolute price sanity limits (VND). Marketplace text is noisy: model
# numbers, years, quantities, and phone numbers are easily mistaken for prices.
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


INTENT_SELL = "SELL"
INTENT_WANT_TO_BUY = "WTB"
INTENT_GIVEAWAY = "GIVEAWAY"
INTENT_DISCUSSION = "DISCUSSION"

CONDITION_NEW = "NEW"
CONDITION_USED = "USED"
CONDITION_BROKEN = "BROKEN"
CONDITION_UNKNOWN = "UNKNOWN"

# Keyword sets for intent detection (Vietnamese + English, diacritics folded).
_WANT_TO_BUY_PATTERNS = (
    "muon",
    "mua",
    "tim",
    "tim mua",
    "muc tieu",
    "xin gia",
    "hoi gia",
    "hoi em",
    "thiem",
    "looking for",
    "want to buy",
    "wm",
)
_GIVEAWAY_PATTERNS = (
    "tang",
    "mieng phi",
    "free",
    "pass",
)
_SELL_PATTERNS = (
    "ban",
    "mua ban",
    "sal",
    "sale",
    "giam",
    "khuyen mai",
    "khem",
    "mai",
    "discount",
    "hot",
    "xa hang",
    "fix",
    "hop cho",
    "chot",
)

# Texts that point at a price that is not written in the post itself.
_PLACEHOLDER_PATTERNS = (
    "pm for price",
    "xin gia",
    "gia cho",
    "see description",
    "inbox",
    "in box",
    "huong dan",
    "contact",
    "mo phi",
    "price in",
)

# Multiplier suffixes for compact Vietnamese / English price notation.
_SUFFIX_MULTIPLIER = {
    "k": 1_000,
    "nghin": 1_000,
    "ngan": 1_000,
    "m": 1_000_000,
    "tr": 1_000_000,
    "trieu": 1_000_000,
    "t": 1_000_000_000,
    "ty": 1_000_000_000,
    "d": 1,
    "dong": 1,
    "vnd": 1,
}

_BROKEN_PATTERNS = (
    "hon",
    "broken",
    "dead",
    "ko chay",
    "khong chay",
    "not working",
    "can thay",
    "phuc",
)
_USED_PATTERNS = ("cu", "used", "second", "2nd")
_NEW_PATTERNS = ("moi", "new", "brand new")


def _fold(value: str) -> str:
    """Lowercase and strip diacritics for resilient keyword/price matching."""
    normalized = unicodedata.normalize("NFKD", value or "")
    return "".join(ch for ch in normalized if not unicodedata.combining(ch)).lower()


def _contains_any(text: str, patterns) -> bool:
    lowered = text or ""
    for pattern in patterns:
        if " " in pattern:
            if pattern in lowered:
                return True
        elif re.search(rf"\b{re.escape(pattern)}\b", lowered):
            return True
    return False


def detect_intent(message: str) -> str:
    """Return the post intent: SELL, WTB, GIVEAWAY, or DISCUSSION."""
    text = _fold(message)
    if _contains_any(text, _GIVEAWAY_PATTERNS):
        return INTENT_GIVEAWAY
    if _contains_any(text, _SELL_PATTERNS):
        return INTENT_SELL
    if _contains_any(text, _WANT_TO_BUY_PATTERNS):
        return INTENT_WANT_TO_BUY
    return INTENT_DISCUSSION


_SOLD_PATTERNS = (
    "sold",
    "sold out",
    "da ban",
    "ban het",
    "het hang",
    "het roi",
    "close",
    "giao dich xong",
)


def detect_status(message: str) -> str:
    """Return 'SOLD' when the post says the item is gone, else 'NOT SOLD'."""
    text = _fold(message)
    return "SOLD" if _contains_any(text, _SOLD_PATTERNS) else "NOT SOLD"


def detect_condition(message: str) -> str:
    """Return the item condition: NEW, USED, BROKEN, or UNKNOWN."""
    text = _fold(message)
    if _contains_any(text, _BROKEN_PATTERNS):
        return CONDITION_BROKEN
    if _contains_any(text, _USED_PATTERNS):
        return CONDITION_USED
    if _contains_any(text, _NEW_PATTERNS):
        return CONDITION_NEW
    return CONDITION_UNKNOWN


def extract_price(message: str) -> dict:
    """Extract a VND price from post text.

    All prices are normalised to VND integers. A bare number in the hundreds
    is read as thousands (``900`` -> 900,000), and ``k``/``tr``/``ty`` suffixes
    are expanded. Returns ``price``, ``is_placeholder`` and ``is_best_offer``.
    """
    text = _fold(message)
    placeholder = any(pattern in text for pattern in _PLACEHOLDER_PATTERNS)
    if re.search(r"\b(ib|pm)\b", text):
        placeholder = True
    best_offer = "obo" in text or "best offer" in text or "hoi" in text

    # Facebook's copy-protection watermark interleaves combining marks with
    # digits; strip them so they cannot be parsed as part of a price.
    cleaned = "".join(
        ch
        for ch in text
        if not unicodedata.combining(ch) and ch not in "\u200b\u200c\u200d\u2060\ufeff"
    )

    candidates: list[tuple[float, float, float, bool, int]] = []
    for match in re.finditer(r"\d[\d.,]*", cleaned):
        raw = match.group(0).rstrip(".,")
        if not raw:
            continue
        digits = re.sub(r"[.,\s-]", "", raw)
        # Vietnamese phone numbers start with 0 and have 10-11 digits.
        if raw.startswith("0") and re.fullmatch(r"0\d{9,10}", digits):
            continue
        try:
            if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", raw):
                value = float(digits)
                decimal = False
            else:
                value = float(raw.replace(",", "."))
                decimal = "." in raw or "," in raw
        except ValueError:
            continue

        suffix_match = re.match(r"\s*([a-z]+)", cleaned[match.end():])
        suffix = suffix_match.group(1) if suffix_match else ""
        multiplier = float(_SUFFIX_MULTIPLIER.get(suffix, 1))

        prefix = cleaned[max(0, match.start() - 24):match.start()]
        score = 0.0
        if multiplier > 1:
            score += 4
        if re.search(r"(?:gia|price|chot|cost|ban)\b", prefix):
            score += 3
        if suffix in ("d", "dong", "vnd"):
            score += 2
        if match.start() >= len(cleaned) - 30:
            score += 2
        if not decimal and 100 <= value <= 999:
            score += 1
        if not decimal and 1000 <= value < 10**12:
            score += 1
        if re.fullmatch(r"(?:19|20)\d{2}", raw):
            score -= 5
        if len(raw) >= 12:
            score -= 4
        candidates.append((score, value, multiplier, decimal, match.start()))

    if placeholder or not candidates:
        return {
            "price": None,
            "is_placeholder": True,
            "is_best_offer": best_offer,
        }

    candidates.sort(key=lambda item: (item[0], item[4]), reverse=True)
    score, base, multiplier, decimal, _ = candidates[0]
    if score < 2:
        return {
            "price": None,
            "is_placeholder": True,
            "is_best_offer": best_offer,
        }

    if multiplier == 1:
        if decimal and base < 100:
            base *= 1_000_000
        elif not decimal and 100 <= base <= 999:
            base *= 1_000
    price = int(round(base * multiplier))
    if price < MIN_PRICE or price > MAX_PRICE:
        return {
            "price": None,
            "is_placeholder": True,
            "is_best_offer": best_offer,
        }
    return {
        "price": price,
        "is_placeholder": False,
        "is_best_offer": best_offer,
    }


def normalize_product(message: str) -> tuple[str | None, str | None]:
    """Return ``(raw_product_label, normalized_key)`` for a post message."""
    text = _fold(message)
    patterns = (
        re.compile(r"\b(rtx|gtx|geforce|rx)\s*(\d[\d.]*)", re.IGNORECASE),
        re.compile(r"\biphone[\d\w\s]*", re.IGNORECASE),
        re.compile(r"\bsamsung\s*galaxy\s*\w*", re.IGNORECASE),
        re.compile(r"\blogitech\s*g[\d\w]*", re.IGNORECASE),
        re.compile(r"\bkeychron\s*\w*", re.IGNORECASE),
        re.compile(r"\b(macbook|thinkpad|dell|hp|lenovo|asus|rog|legion|predator|sony|canon|fujifilm|nikon)[\w\s]*", re.IGNORECASE),
        re.compile(
            r"\b(msi|aoc|lg|dareu|hyperx|razer|corsair|steelseries|akko|scyrox|vxe|atk|pulsar|vaxee|artisan|glorious|toushuo|benq|zowie|kingston|samsung|crucial|wd|western digital|seagate|intel|amd|nvidia|gigabyte|zotac|sapphire|palit|colorful|kz|moondrop|fiio|edifier|anh vu|sony|jbl)[\w\s]*",
            re.IGNORECASE,
        ),
    )
    for pattern in patterns:
        match = pattern.search(text)
        if not match:
            continue
        raw_label = re.sub(r"\s+", " ", match.group(0)).strip()
        normalized_key = re.sub(r"[^a-z0-9]+", "", raw_label.lower())
        return raw_label, normalized_key
    return None, None


_NOISE_TOKENS = {
    "new", "used", "moi", "cu", "full", "box", "hang", "bh", "bao", "hanh",
    "chinh", "gia", "vnd", "cai", "con", "em", "ban", "va", "like", "keng",
    "ko", "khong", "ship", "hcm", "hn", "kv",
}


def product_key_from_name(product: str) -> str | None:
    """Build a specific baseline key from a full product name.

    The whole name is tokenized (e.g. ``logitech-g-pro-x-superlight``,
    ``ram-ddr4-8gb-3200``, ``kz-kuten-pro``). A brand alone is never a key:
    matching just "logitech" would merge every Logitech model into one bucket.
    """
    folded = _fold(product or "")
    tokens = re.findall(r"[a-z]+\d*|\d+[a-z]*", folded)
    tokens = [token for token in tokens if token not in _NOISE_TOKENS]
    if len(tokens) < 2 and not (tokens and re.search(r"\d", tokens[0])):
        return None
    return "-".join(tokens)[:60] or None


_SPEC_PATTERN = re.compile(
    r"\d+(?:[.,]\d+)?\s*"
    r"(?:inch|inche|\"|\u201d|\u201c|hz|khz|mhz|ms|gb|tb|mb|w|v|mm|cm|"
    r"ddr\d|nits|ips|va|tn|oled|pin|mah|bit|core|thread|fan)",
    re.IGNORECASE,
)


def extract_specs(message: str) -> str | None:
    """Collect short hardware specs such as ``24 inch, 144hz, 8gb, ddr4``."""
    text = _fold(message)
    found: list[str] = []
    for match in _SPEC_PATTERN.finditer(text):
        spec = re.sub(r"\s+", " ", match.group(0)).strip(" \"").replace("\u201d", "")
        spec = spec.replace("\u201c", "")
        key = spec.replace(" ", "")
        if spec and key not in {item.replace(" ", "") for item in found}:
            found.append(spec)
    ddr = re.search(r"\bddr\d\b", text)
    if ddr and not any("ddr" in spec for spec in found):
        found.append(ddr.group(0))
    return ", ".join(found) or None


def extract_listing(message: str) -> dict:
    """Combine intent, condition, price, and product signals into one listing."""
    price_info = extract_price(message)
    product_raw, product_key = normalize_product(message)
    intent = detect_intent(message)
    # A post with a concrete listed price is a sale even when it omits
    # explicit "ban"/"sale" keywords (common in the marketplace groups).
    if (
        intent == INTENT_DISCUSSION
        and price_info["price"] is not None
        and not price_info["is_placeholder"]
    ):
        intent = INTENT_SELL
    condition = detect_condition(message)

    confidence = 0.0
    if not price_info["is_placeholder"] and price_info["price"] is not None:
        confidence += 0.5
    if product_raw:
        confidence += 0.3
    if condition != CONDITION_UNKNOWN:
        confidence += 0.2

    return {
        "intent": intent,
        "condition": condition,
        "price": price_info["price"],
        "is_placeholder": price_info["is_placeholder"],
        "is_best_offer": price_info["is_best_offer"],
        "product_raw": product_raw,
        "product_key": product_key,
        "specs": extract_specs(message),
        "status": detect_status(message),
        "confidence": round(confidence, 2),
    }


def has_shopee_link(message: str) -> bool:
    """True when a post points at a Shopee listing instead of a local sale."""
    return bool(re.search(r"shopee", _fold(message)))


def extract_listings(message: str) -> list[dict]:
    """Return one listing per product in a multi-product post.

    Each non-empty line is checked for a product and a price. If at least two
    distinct products are found, each becomes its own listing; otherwise the
    whole message is treated as a single listing.
    """
    whole = extract_listing(message)
    lines = [line.strip() for line in (message or "").splitlines() if line.strip()]
    if len(lines) < 2:
        return [whole]

    items: list[dict] = []
    seen: set[tuple] = set()
    for line in lines:
        item = extract_listing(line)
        if (
            not item.get("product_key")
            or item.get("price") is None
            or item.get("is_placeholder")
        ):
            continue
        if (
            item.get("condition") == CONDITION_UNKNOWN
            and whole.get("condition") != CONDITION_UNKNOWN
        ):
            item["condition"] = whole["condition"]
        if (
            item.get("intent") == INTENT_DISCUSSION
            and whole.get("intent") != INTENT_DISCUSSION
        ):
            item["intent"] = whole["intent"]
        signature = (item["product_key"], item["price"], item["condition"])
        if signature in seen:
            continue
        seen.add(signature)
        items.append(item)

    return items if len(items) >= 2 else [whole]
