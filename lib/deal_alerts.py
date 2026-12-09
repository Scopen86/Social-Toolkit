"""ntfy deal alerts with simple in-memory dedup and throttling."""

from __future__ import annotations

import json
import time
import urllib.request

ALERT_TTL_SECONDS = 24 * 60 * 60
_recent_alerts: dict[str, float] = {}


def _ntfy_publish(topic: str, payload: dict) -> bool:
    url = f"https://ntfy.sh/{topic}"
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return response.status == 200


def send_good_deal(
    listing: dict,
    baseline: dict,
    evaluation: dict,
    topic: str,
    log=print,
) -> bool:
    """Publish a good-deal alert to ntfy, honoring dedup/throttle rules."""
    key = f"{listing.get('product_key')}|{listing.get('post_id') or listing.get('url')}"
    now = time.monotonic()
    last_sent = _recent_alerts.get(key)
    if last_sent is not None and now - last_sent < ALERT_TTL_SECONDS:
        return False
    _recent_alerts[key] = now

    median = baseline.get("median_price") or 0.0
    message = (
        f"🔥 Good Deal: {listing.get('product_raw') or listing.get('product_key')}\n"
        f"Price: {int(listing.get('price') or 0):,} VND\n"
        f"Discount: {evaluation.get('discount_pct', 0.0):.0%}\n"
        f"Avg: {median} ({baseline.get('sample_count')} listings)\n"
        f"Condition: {listing.get('condition')}\n"
        f"Comments: {listing.get('comment_count')} ({evaluation.get('interest')})\n"
        f"Price from: {evaluation.get('source')} "
        f"(replies: {evaluation.get('reply_count')})\n"
        f"Link: {listing.get('url') or listing.get('post_id')}"
    )
    sent = _ntfy_publish(
        topic,
        {
            "id": key,
            "title": f"🔥 Good Deal: {listing.get('product_raw') or listing.get('product_key')}",
            "message": message,
            "priority": "high",
            "tags": ["deal"],
        },
    )
    if sent:
        log(f"Deal alert sent to ntfy topic {topic}: {key}")
    return sent
