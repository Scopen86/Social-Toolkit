"""Optional Gemma 4 extraction via the Gemini API.

Keyword matching in ``deal_extractor`` stays the first pass. This module only
runs when an API key is present and the caller explicitly asks for it.

Gemma models are served by the Gemini API as ``gemma-4-31b-it`` and
``gemma-4-26b-a4b-it``. This module calls the regular ``generateContent``
endpoint (never the Batch API) and groups up to 30 posts into each request,
which is what matters for a daily request quota.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request

API_KEY_ENVS = ("GOOGLE_API_KEY", "GEMINI_API_KEY", "GEMMA_API_KEY")
DEFAULT_MODEL = "gemma-4-31b-it"
DEFAULT_BATCH_SIZE = 30
# Gemma on the free tier allows only 16K tokens per minute, so keep requests small.
GEMMA_MAX_BATCH = 5
RETRYABLE_CODES = (429, 500, 502, 503, 504)
API_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    "{model}:generateContent"
)


def _registry_value(name: str) -> str | None:
    """Read a persisted user environment variable on Windows."""
    if os.name != "nt":
        return None
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            value, _ = winreg.QueryValueEx(key, name)
            return value or None
    except (OSError, ImportError):
        return None


def _api_key() -> str | None:
    for name in API_KEY_ENVS:
        value = os.environ.get(name) or _registry_value(name)
        if value:
            return value
    return None


def api_key_available() -> bool:
    """True when a Gemini/Gemma key is set in the environment or registry."""
    return _api_key() is not None


def _call_model(
    prompt: str, *, model: str, key: str, expect: type, log=print, attempts: int = 3
) -> object | None:
    """Send one regular generateContent request; return parsed JSON or None.

    Rate-limit and overload responses (429/5xx) are retried with backoff so a
    short quota spike does not throw away the batch.
    """
    body = json.dumps(
        {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0,
                "responseMimeType": "application/json",
            },
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        API_URL.format(model=model) + f"?key={key}",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                payload = json.loads(response.read().decode("utf-8"))
            candidate = payload["candidates"][0]
            finish_reason = candidate.get("finishReason")
            text = candidate["content"]["parts"][0]["text"].strip()
            text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError as exc:
                log(f"LLM returned invalid JSON (finish={finish_reason}): {exc}")
                return None
            if not isinstance(parsed, expect):
                log(f"LLM returned {type(parsed).__name__}, expected {expect.__name__}")
                return None
            return parsed
        except urllib.error.HTTPError as exc:
            if exc.code in RETRYABLE_CODES and attempt < attempts:
                wait = 20 * attempt
                retry_after = (exc.headers or {}).get("Retry-After")
                if retry_after and retry_after.isdigit():
                    wait = int(retry_after)
                log(f"LLM busy (HTTP {exc.code}); retrying in {wait}s")
                time.sleep(wait)
                continue
            log(f"LLM request failed: HTTP {exc.code}")
            return None
        except Exception as exc:
            if attempt < attempts:
                wait = 10 * attempt
                log(f"LLM request failed ({type(exc).__name__}); retrying in {wait}s")
                time.sleep(wait)
                continue
            log(f"LLM request failed: {type(exc).__name__}: {exc}")
            return None
    return None


def _item_block(index: int, item: dict) -> str:
    # Kept short on purpose: Gemma's free tier allows only 16K tokens per minute.
    lines = [f"[{index}] POST: {(item.get('text') or '')[:800]}"]
    for number, comment in enumerate((item.get("comments") or [])[:12]):
        lines.append(
            f"    comment {number} (replies {comment.get('reply_count') or 0}): "
            f"{(comment.get('text') or '')[:250]}"
        )
    return "\n".join(lines)


def postings_to_items(postings: list[dict]) -> list[dict]:
    """Convert scraped postings into the prompt format used by the LLM calls."""
    return [
        {
            "text": posting.get("message") or "",
            "comments": posting.get("comments") or [],
        }
        for posting in postings
    ]


def build_prompt(items: list[dict]) -> str:
    """Build one extraction prompt containing several posts and comments."""
    lines = [
        "Extract sale listings from these Facebook group posts and comments.",
        "All prices are VND integers. Ignore posts with no listed price, 'ib'/'pm',",
        "Shopee links, and buyer requests. Return ONLY a JSON array with one entry",
        "per input item; each entry is an array of objects with keys:",
        "product (string), price (integer VND), condition (NEW/USED/BROKEN/UNKNOWN).",
        "Return [] for items with no listings.",
        "Items:",
    ]
    lines.extend(_item_block(i, item) for i, item in enumerate(items))
    return "\n".join(lines)


def build_classify_prompt(items: list[dict]) -> str:
    """Build one prompt that classifies every post and its listings."""
    lines = [
        "Classify these Facebook marketplace posts. Prices are VND integers.",
        "Return ONLY a JSON array with exactly one object per input item, in order:",
        '{"intent": "SELL|WTB|GIVEAWAY|DISCUSSION",',
        ' "condition": "NEW|USED|BROKEN|UNKNOWN",',
        ' "listings": [{"product": string, "price": integer VND or null,',
        '               "condition": "NEW|USED|BROKEN|UNKNOWN",',
        '               "specs": "short specs, e.g. 24 inch 144hz IPS / 8gb ddr4 3200"}]}',
        "Rules: intent SELL means the poster is selling; WTB means buying/asking;",
        "GIVEAWAY means free; otherwise DISCUSSION. Comments often contain the",
        "real prices; use them. Ignore model numbers, years, quantities and phone",
        "numbers as prices. If a price is only available on request (ib/pm), use null.",
        "Items:",
    ]
    lines.extend(_item_block(i, item) for i, item in enumerate(items))
    return "\n".join(lines)


def _process_chunk(prompt_builder, chunk, model, key, expect, log):
    """Classify one chunk, splitting it in half when the model call fails."""
    parsed = _call_model(
        prompt_builder(chunk), model=model, key=key, expect=expect, log=log
    )
    if parsed is not None and len(parsed) >= len(chunk):
        log(f"LLM batch: {len(chunk)} item(s)")
        return list(parsed[: len(chunk)])
    if len(chunk) > 1:
        middle = len(chunk) // 2
        log(f"LLM batch failed; retrying as {middle} + {len(chunk) - middle}")
        return _process_chunk(
            prompt_builder, chunk[:middle], model, key, expect, log
        ) + _process_chunk(prompt_builder, chunk[middle:], model, key, expect, log)
    log("LLM item failed")
    return [None]


CATEGORY_VALUES = (
    "mouse", "keyboard", "monitor", "headset", "speaker", "controller",
    "ram", "ssd", "hdd", "gpu", "cpu", "mainboard", "psu", "case", "cooler",
    "laptop", "phone", "tablet", "webcam", "other",
)


def build_categorize_prompt(items: list[dict]) -> str:
    """Prompt to split product names into category / brand / model."""
    lines = [
        "Classify each product name into category, brand and model.",
        f"category must be one of: {', '.join(CATEGORY_VALUES)}.",
        "brand is the maker (logitech, msi, kz, ...). model is the specific",
        'model (g502, mag 255xf, kuten pro). Return ONLY a JSON array with one',
        'object per item, in order: {"category": ..., "brand": ..., "model": ...}.',
        "Items:",
    ]
    for index, item in enumerate(items):
        lines.append(f"[{index}] {(item.get('name') or '')[:160]}")
    return "\n".join(lines)


def categorize_products(
    names: list[str],
    *,
    model: str = DEFAULT_MODEL,
    batch_size: int = DEFAULT_BATCH_SIZE,
    log=print,
    pause: float = 0,
) -> list[dict | None] | None:
    """Return category / brand / model for each product name."""
    if not names:
        return []
    results = _batched(
        build_categorize_prompt,
        [{"name": name} for name in names],
        model,
        batch_size,
        list,
        log,
        pause=pause,
    )
    if results is None:
        return None
    cleaned = []
    for entry in results:
        if not isinstance(entry, dict):
            cleaned.append(None)
            continue
        category = str(entry.get("category") or "other").lower()
        cleaned.append(
            {
                "category": category if category in CATEGORY_VALUES else "other",
                "brand": str(entry.get("brand") or "").strip().lower() or None,
                "model": str(entry.get("model") or "").strip() or None,
            }
        )
    return cleaned


def _batched(prompt_builder, items, model, batch_size, expect, log, pause=0):
    key = _api_key()
    if not key:
        return None
    if model.startswith("gemma") and batch_size > GEMMA_MAX_BATCH:
        log(f"Gemma TPM limit: using {GEMMA_MAX_BATCH} posts per request instead of {batch_size}")
        batch_size = GEMMA_MAX_BATCH
    results = []
    for index, start in enumerate(range(0, len(items), batch_size)):
        if index and pause:
            time.sleep(pause)
        results.extend(
            _process_chunk(
                prompt_builder,
                items[start : start + batch_size],
                model,
                key,
                expect,
                log,
            )
        )
    return results


def batch_extract(
    items: list[dict],
    *,
    model: str = DEFAULT_MODEL,
    batch_size: int = DEFAULT_BATCH_SIZE,
    log=print,
    pause: float = 0,
) -> list[list[dict]] | None:
    """Return listings per item, batching ``batch_size`` items per request.

    Returns ``None`` when no API key is configured. Failed batches yield empty
    listings so keyword extraction can still handle those items.
    """
    if not items:
        return []
    results = _batched(build_prompt, items, model, batch_size, list, log, pause=pause)
    if results is None:
        return None
    return [
        [entry for entry in batch if isinstance(entry, dict)] if isinstance(batch, list) else []
        for batch in results
    ]


def classify_posts(
    items: list[dict],
    *,
    model: str = DEFAULT_MODEL,
    batch_size: int = DEFAULT_BATCH_SIZE,
    log=print,
    pause: float = 0,
) -> list[dict | None] | None:
    """Classify intent, condition and listings per item.

    Returns ``None`` for an item whose batch call failed so callers can keep
    the existing database rows instead of overwriting good data.
    """
    if not items:
        return []
    results = _batched(
        build_classify_prompt, items, model, batch_size, list, log, pause=pause
    )
    if results is None:
        return None
    cleaned = []
    for entry in results:
        if not isinstance(entry, dict):
            cleaned.append(None)
            continue
        listings = entry.get("listings")
        cleaned.append(
            {
                "intent": entry.get("intent"),
                "condition": entry.get("condition"),
                "listings": [
                    listing for listing in (listings or []) if isinstance(listing, dict)
                ],
            }
        )
    return cleaned
