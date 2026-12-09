"""Offline test: read 10 posts in place from a saved feed page, no Facebook.

Builds a synthetic Facebook-style feed with 10 top-level ``div[role='article']``
cards, nested comment articles, and duplicate permalinks, loads it from disk in
headless Chrome, and checks ``_read_feed_posts`` extraction. Nothing touches
facebook.com. Run directly: ``python tests/test_deal_scraper_offline.py``.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from selenium import webdriver  # noqa: E402
from selenium.webdriver.chrome.options import Options  # noqa: E402

from lib import facebook_engine as fb  # noqa: E402
from lib.deal_scraper import _read_feed_posts  # noqa: E402

CHROME_BINARY = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
N_POSTS = 10
GROUP_SLUG = "groups/testgroup"
GROUP_URL = "https://www.facebook.com/groups/testgroup/posts/"

SCROLL_SCRIPT = "window.scrollTo(0, document.body.scrollHeight);"


def post_id_for(i: int) -> str:
    return str(1000 + i)


def post_url_for(i: int) -> str:
    return GROUP_URL + post_id_for(i) + "/"


def message_for(i: int) -> str:
    return f"Message body for post {i} - price 450k"


def comment_for(i: int) -> str:
    return f"Great price on post {i}!"


def card(i: int, pid: str | None = None, href: str | None = None) -> str:
    pid = pid or post_id_for(i)
    href = href or post_url_for(i)
    minute = i % 10
    comment_href = GROUP_URL + str(900000 + i) + "/"
    return f"""
<div role="article" aria-label="Post {i}">
  <h2><a href="https://www.facebook.com/user/{5000 + i}">Author {i}</a></h2>
  <a href="{href}"><time datetime="2026-12-05T15:3{minute}:00+00:00">4h</time></a>
  <div data-ad-preview="message"><div dir="auto">{message_for(i)}</div></div>
  <div aria-label="{i + 1} comments"></div>
  <div role="article" aria-label="Comment by Jane {i}">
    <div dir="auto">{comment_for(i)}</div>
    <a href="{comment_href}">shared post</a>
  </div>
</div>
"""


def wrapper_card(i: int) -> str:
    """Logged-in Comet shape: aria-posinset wrapper, comments are articles inside it."""
    pid = post_id_for(i)
    href = post_url_for(i)
    minute = i % 10
    comment_permalink = f"{href}?comment_id={880000 + i}"
    return f"""
<div aria-posinset="{i}">
  <h2><a href="https://www.facebook.com/user/{6000 + i}">Wrapper Author {i}</a></h2>
  <a href="{href}"><time datetime="2026-12-05T15:3{minute}:00+00:00">4h</time></a>
  <div data-ad-preview="message"><div dir="auto">{message_for(i)}</div></div>
  <div aria-label="{i + 1} bình luận"></div>
  <div role="article" aria-label="Bình luận dưới tên Jane {i} vào 1 ngày trước">
    <time aria-label="Thứ Ba, 8 tháng 12, 2026 lúc 11:13" datetime="2026-12-08T11:13:00+00:00">1d</time>
    <div dir="auto">{comment_for(i)}</div>
    <a href="{comment_permalink}">comment permalink</a>
  </div>
</div>
"""


def long_card(i: int) -> str:
    """Collapsed long post: remainder is hidden until Xem thêm is clicked."""
    href = post_url_for(i)
    minute = i % 10
    return f"""
<div aria-posinset="{i}">
  <h2><a href="https://www.facebook.com/user/{7000 + i}">Long Author {i}</a></h2>
  <a href="{href}"><time datetime="2026-12-05T15:3{minute}:00+00:00">4h</time></a>
  <div data-ad-preview="message">
    <div dir="auto">Short start {i}<span id="rest{i}" style="display:none"> SECRET REMAINDER {i} price 5090</span></div>
    <div role="button" onclick="document.getElementById('rest{i}').style.display='inline'; this.remove();">Xem thêm</div>
  </div>
  <div aria-label="{i + 1} bình luận"></div>
</div>
"""


def build_feed(cards: list[str]) -> str:
    body = "\n".join(cards)
    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Offline feed</title></head>
<body>{body}</body></html>
"""


def inject_scroll_fixture(first_cards: list[str]) -> str:
    """Feed with the given cards; on first scroll, JS appends posts 11 and 12."""
    extra_fragment = card(11) + "\n" + card(12)
    scroll_script = """
<script>
window.addEventListener('scroll', function () {
  if (window.__extraLoaded) return;
  window.__extraLoaded = true;
  var holder = document.createElement('div');
  holder.innerHTML = %s;
  while (holder.firstChild) { document.body.appendChild(holder.firstChild); }
});
</script>
""" % json.dumps(extra_fragment)
    body = "\n".join(first_cards)
    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Offline feed</title>
<style>body {{ min-height: 3000px; }}</style></head>
<body>{body}</body>{scroll_script}</html>
"""


def make_driver() -> webdriver.Chrome:
    options = Options()
    if os.path.exists(CHROME_BINARY):
        options.binary_location = CHROME_BINARY
    options.add_argument("--headless=new")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    return webdriver.Chrome(options=options)


def tmp_dir() -> str:
    base = os.environ.get("OPENCODE_TEMP") or tempfile.gettempdir()
    os.makedirs(base, exist_ok=True)
    return tempfile.mkdtemp(dir=base)


def run_feed(html: str, max_posts: int, driver: webdriver.Chrome):
    """Load ``html`` from disk and run _read_feed_posts with tracking.

    Returns (postings, scroll_calls, navigations). Any navigation attempted by
    ``_read_feed_posts`` raises; scroll calls are recorded.
    """
    workdir = tmp_dir()
    try:
        fixture = Path(workdir) / "feed.html"
        fixture.write_text(html, encoding="utf-8")
        fixture_url = fixture.as_uri()
        driver.get(fixture_url)

        scroll_calls: list[str] = []
        navigations: list = []
        original_execute_script = driver.execute_script
        original_get = driver.get

        def tracking_execute_script(script, *args):
            if "scrollTo" in script:
                scroll_calls.append(script)
            return original_execute_script(script, *args)

        def forbidden_get(url, *args, **kwargs):
            navigations.append(url)
            raise AssertionError(f"_read_feed_posts navigated to {url!r}")

        driver.execute_script = tracking_execute_script  # type: ignore[assignment]
        driver.get = forbidden_get  # type: ignore[assignment]
        try:
            postings = _read_feed_posts(
                driver, max_posts, lambda *_a, **_k: None, GROUP_SLUG
            )
        finally:
            driver.execute_script = original_execute_script  # type: ignore[assignment]
            driver.get = original_get  # type: ignore[assignment]
        assert driver.current_url == fixture_url, driver.current_url
        return postings, scroll_calls, navigations
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def test_ten_posts_from_feed(driver: webdriver.Chrome) -> None:
    """10-post test: every field extracted per card, no navigation, no scroll."""
    cards = [card(i) for i in range(1, N_POSTS + 1)]
    postings, scroll_calls, navigations = run_feed(
        build_feed(cards), max_posts=N_POSTS, driver=driver
    )

    assert len(postings) == N_POSTS, len(postings)
    assert navigations == [], navigations
    assert scroll_calls == [], scroll_calls  # all 10 already on page; no scrolling
    ids = [p["post_id"] for p in postings]
    assert ids == [post_id_for(i) for i in range(1, N_POSTS + 1)], ids
    assert len(set(ids)) == N_POSTS  # no duplicates

    for idx, post in enumerate(postings, start=1):
        assert post["post_id"] == post_id_for(idx), post
        assert post["url"] == post_url_for(idx), post["url"]
        assert post["message"] == message_for(idx), post["message"]
        assert comment_for(idx) not in post["message"], post["message"]
        assert post["author"] == f"Author {idx}", post["author"]
        expected_ts = fb._parse_facebook_timestamp(
            f"2026-12-05T15:3{idx % 10}:00+00:00"
        )
        assert post["posted_at"] == expected_ts, (post["posted_at"], expected_ts)
        assert post["comment_count"] == idx + 1, post["comment_count"]
        assert isinstance(post["comments"], list) and len(post["comments"]) == 1, post["comments"]
        assert comment_for(idx) in post["comments"][0]["text"], post["comments"]
        assert post["comments"][0]["reply_count"] == 0
        assert post["group_slug"] == GROUP_SLUG

    # No nested comment article leaked in as a top-level post.
    nested_ids = {str(900000 + i) for i in range(1, N_POSTS + 1)}
    assert not nested_ids.intersection(ids), ids
    print(f"test_ten_posts_from_feed: OK ({len(postings)} posts)")


def test_duplicates_and_nested_articles(driver: webdriver.Chrome) -> None:
    """Duplicated permalinks and nested comment articles do not inflate results."""
    cards = [card(i) for i in range(1, N_POSTS + 1)]
    cards[0] += card(1, href=post_url_for(1))  # adjacent duplicate of post 1001
    cards.append(card(1, href=post_url_for(1)))  # trailing duplicate of post 1001
    cards.append(card(2, href=post_url_for(2)))  # trailing duplicate of post 1002
    postings, _scroll_calls, _navigations = run_feed(
        build_feed(cards), max_posts=50, driver=driver
    )
    ids = [p["post_id"] for p in postings]
    assert len(postings) == N_POSTS, len(postings)
    assert sorted(ids) == [post_id_for(i) for i in range(1, N_POSTS + 1)], ids
    assert len(set(ids)) == len(ids)
    # Nested comment articles referencing other posts were skipped.
    assert not any(pid.startswith("9000") for pid in ids), ids
    print(f"test_duplicates_and_nested_articles: OK ({len(postings)} unique posts)")


def test_posinset_wrappers_with_comment_articles(driver: webdriver.Chrome) -> None:
    """Real logged-in shape: post wrappers carry aria-posinset; comments inside
    them are role=article nodes whose only permalinks carry comment_id. Those
    comment nodes must be attached as comments, not harvested as posts."""
    cards = [wrapper_card(i) for i in range(1, N_POSTS + 1)]
    postings, _scroll_calls, navigations = run_feed(
        build_feed(cards), max_posts=N_POSTS, driver=driver
    )
    ids = [p["post_id"] for p in postings]
    assert navigations == [], navigations
    assert len(postings) == N_POSTS, len(postings)
    assert ids == [post_id_for(i) for i in range(1, N_POSTS + 1)], ids
    for idx, post in enumerate(postings, start=1):
        assert post["url"] == post_url_for(idx), post["url"]
        assert "comment_id=" not in post["url"], post["url"]
        assert post["message"] == message_for(idx), post["message"]
        assert post["author"] == f"Wrapper Author {idx}", post["author"]
        expected_ts = fb._parse_facebook_timestamp(f"2026-12-05T15:3{idx % 10}:00+00:00")
        assert post["posted_at"] == expected_ts, (post["posted_at"], expected_ts)
        assert post["comment_count"] == idx + 1, post["comment_count"]
        assert len(post["comments"]) == 1, post["comments"]
        assert comment_for(idx) in post["comments"][0]["text"], post["comments"]
    print(f"test_posinset_wrappers_with_comment_articles: OK ({len(postings)} posts)")


def test_see_more_expansion(driver: webdriver.Chrome) -> None:
    """Long collapsed posts: expand Xem thêm inside the message, then read it."""
    cards = [long_card(1), long_card(2)]
    postings, _scroll_calls, navigations = run_feed(
        build_feed(cards), max_posts=2, driver=driver
    )
    assert navigations == [], navigations
    assert len(postings) == 2, postings
    for idx, post in enumerate(postings, start=1):
        assert f"SECRET REMAINDER {idx}" in post["message"], post["message"]
        assert not post["message"].rstrip().endswith("Xem thêm"), post["message"]
    print("test_see_more_expansion: OK (2 expanded posts)")


def test_scrolling_only_to_load_more(driver: webdriver.Chrome) -> None:
    """Scroll happens only while under max_posts; newly loaded cards are read."""
    first = [card(i) for i in range(1, N_POSTS + 1)]
    postings, scroll_calls, navigations = run_feed(
        inject_scroll_fixture(first), max_posts=N_POSTS + 2, driver=driver
    )
    ids = [p["post_id"] for p in postings]
    assert len(postings) == N_POSTS + 2, ids
    assert post_id_for(11) in ids and post_id_for(12) in ids, ids
    assert scroll_calls, "expected scrolling to load more cards"
    assert navigations == []
    print(f"test_scrolling_only_to_load_more: OK ({len(scroll_calls)} scroll(s))")


def main() -> None:
    driver = make_driver()
    try:
        test_ten_posts_from_feed(driver)
        test_duplicates_and_nested_articles(driver)
        test_posinset_wrappers_with_comment_articles(driver)
        test_see_more_expansion(driver)
        test_scrolling_only_to_load_more(driver)
    finally:
        driver.quit()
    print("All offline deal_scraper feed tests passed.")


if __name__ == "__main__":
    main()
