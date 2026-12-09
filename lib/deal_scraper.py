"""Scrape group feeds, Facebook search results and Marketplace for deals."""

from __future__ import annotations

import re
import time
from urllib.parse import quote_plus, urlparse

from selenium.common.exceptions import StaleElementReferenceException
from selenium.webdriver.common.by import By

from lib import facebook_engine as fb

DEFAULT_MAX_POSTS = 50
_FEED_ARTICLE_SELECTOR = "div[role='article']"
_FEED_POST_LINK_SELECTOR = (
    "a[href*='/posts/'], a[href*='/photo/'], a[href*='multi_permalinks'], "
    "a[href*='story_fbid']"
)
_MARKETPLACE_LINK_SELECTOR = "a[href*='/marketplace/item/']"
_MESSAGE_SELECTORS = (
    "div[data-ad-preview='message']",
    "div[data-ad-comet-preview='message']",
)
_PRICE_IN_TEXT = re.compile(r"[\d.,]+\s*(?:₫|đ|vnd|vnđ)", re.IGNORECASE)


def _group_id_from_url(group_url: str) -> str:
    parsed = urlparse(group_url or "")
    parts = [part for part in parsed.path.split("/") if part]
    if not parts or parts[0] != "groups" or len(parts) < 2:
        raise ValueError("Group URL must look like https://www.facebook.com/groups/<id>/...")
    return parts[1]


def _collect_hrefs(driver, selector: str, max_items: int, rounds: int = 10) -> list[str]:
    """Scroll a page and snapshot unique hrefs as plain strings."""
    hrefs: list[str] = []
    seen: set[str] = set()
    stale_rounds = 0
    for _ in range(rounds):
        for link in driver.find_elements(By.CSS_SELECTOR, selector):
            try:
                href = link.get_attribute("href") or ""
            except StaleElementReferenceException:
                continue
            if href and href not in seen:
                seen.add(href)
                hrefs.append(href)
        if len(hrefs) >= max_items or stale_rounds >= 3:
            break
        before = len(hrefs)
        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
        time.sleep(2.5)
        stale_rounds = stale_rounds + 1 if len(hrefs) == before else 0
    return hrefs[:max_items]


def _is_top_level_article(article) -> bool:
    """True for feed cards, false for comments/replies nested inside them."""
    try:
        return not article.find_elements(By.XPATH, "ancestor::div[@role='article']")
    except StaleElementReferenceException:
        return False


def _card_post_link(card) -> tuple[str | None, str | None]:
    """Return the (post_id, url) carried by a feed card."""
    for link in card.find_elements(By.CSS_SELECTOR, _FEED_POST_LINK_SELECTOR):
        try:
            href = link.get_attribute("href") or ""
        except StaleElementReferenceException:
            continue
        post_id = fb._facebook_post_id(href)
        if post_id:
            return post_id, href
    return None, None


def _card_author(card):
    for link in card.find_elements(By.CSS_SELECTOR, "a[href]"):
        try:
            label = (link.text or "").strip()
            href = link.get_attribute("href") or ""
        except StaleElementReferenceException:
            continue
        path = urlparse(href).path.lower()
        if label and ("/user/" in path or "/profile.php" in path):
            return label
    for selector in ("h2 a[href]", "h3 a[href]", "h4 a[href]", "strong a[href]"):
        for link in card.find_elements(By.CSS_SELECTOR, selector):
            label = (link.text or "").strip()
            if label:
                return label
    return None


def _card_message(card) -> str:
    for selector in _MESSAGE_SELECTORS:
        texts: list[str] = []
        for element in card.find_elements(By.CSS_SELECTOR, selector):
            try:
                text = (element.text or "").strip()
            except StaleElementReferenceException:
                continue
            if text and text not in texts:
                texts.append(text)
        if texts:
            return "\n".join(texts)
    # Fallback: the longest standalone text block that is not inside a nested
    # comment or a button.
    best = ""
    for node in card.find_elements(By.CSS_SELECTOR, "div[dir='auto']"):
        try:
            closest_article = node.find_elements(
                By.XPATH, "ancestor::div[@role='article'][1]"
            )
            if closest_article and closest_article[0] != card:
                continue
            if node.find_elements(By.XPATH, "ancestor::*[@role='button']"):
                continue
            text = (node.text or "").strip()
        except StaleElementReferenceException:
            continue
        if len(text) > len(best):
            best = text
    return best


def _read_feed_posts(
    driver, max_posts: int, log, group_slug: str, rounds: int = 10
) -> list[dict]:
    """Read multiple post cards straight from the feed, opening no permalinks."""
    postings: list[dict] = []
    seen_posts: set[str] = set()
    stale_rounds = 0
    for _ in range(rounds):
        added = 0
        try:
            articles = driver.find_elements(By.CSS_SELECTOR, _FEED_ARTICLE_SELECTOR)
        except StaleElementReferenceException:
            articles = []
        for card in articles:
            if len(postings) >= max_posts:
                break
            try:
                if not _is_top_level_article(card):
                    continue
                post_id, href = _card_post_link(card)
                if not post_id or post_id in seen_posts:
                    continue
                message = _card_message(card)
                author = _card_author(card)
                timestamp = fb._absolute_timestamp_from_container(card)
                comment_count = fb._extract_comment_count(card)
                comments = fb._extract_comments(card)
            except StaleElementReferenceException:
                continue
            seen_posts.add(post_id)
            if not message:
                continue
            postings.append(
                {
                    "post_id": post_id,
                    "url": href,
                    "message": message,
                    "author": author,
                    "comment_count": comment_count,
                    "comments": comments,
                    "posted_at": fb._parse_facebook_timestamp(timestamp),
                    "group_slug": group_slug,
                }
            )
            added += 1
            log(f"Read post {post_id} in place ({len(postings)}/{max_posts}).")

        if len(postings) >= max_posts:
            break
        stale_rounds = stale_rounds + 1 if added == 0 else 0
        if stale_rounds >= 3:
            break
        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
        time.sleep(2.5)
    return postings


def scrape_group_feed(
    driver,
    group_url: str,
    max_posts: int = DEFAULT_MAX_POSTS,
    log=print,
) -> list[dict]:
    """Scrape recent public posts from a Facebook group feed."""
    group_id = _group_id_from_url(group_url)
    driver.get(group_url)
    time.sleep(5)
    postings = _read_feed_posts(driver, max_posts, log, f"groups/{group_id}")
    log(f"Group feed: read {len(postings)} post(s) without opening permalinks.")
    return postings


def scrape_search(
    driver,
    query: str,
    max_posts: int = DEFAULT_MAX_POSTS,
    log=print,
) -> list[dict]:
    """Search Facebook posts for ``query`` and scrape the matching posts."""
    driver.get("https://www.facebook.com/search/posts/?q=" + quote_plus(query))
    time.sleep(5)
    postings = _read_feed_posts(driver, max_posts, log, "search")
    log(f"Search '{query}': read {len(postings)} post(s) without opening permalinks.")
    return postings


def scrape_marketplace(
    driver,
    query: str,
    max_posts: int = DEFAULT_MAX_POSTS,
    log=print,
) -> list[dict]:
    """Scrape Marketplace search results for ``query``."""
    driver.get("https://www.facebook.com/marketplace/search/?query=" + quote_plus(query))
    time.sleep(5)
    hrefs = _collect_hrefs(driver, _MARKETPLACE_LINK_SELECTOR, max_posts)
    log(f"Marketplace '{query}': {len(hrefs)} item link(s)")

    postings: list[dict] = []
    seen: set[str] = set()
    for href in hrefs:
        if len(seen) >= max_posts:
            break
        item_id = urlparse(href).path.rstrip("/").split("/")[-1]
        if not item_id or item_id in seen:
            continue
        seen.add(item_id)
        driver.get(href)
        time.sleep(2.5)
        try:
            body = driver.find_element(By.TAG_NAME, "body").text or ""
        except Exception:
            continue
        lines = [line.strip() for line in body.splitlines() if line.strip()]
        title = lines[0] if lines else ""
        try:
            title = driver.find_element(By.CSS_SELECTOR, "h1").text.strip() or title
        except Exception:
            pass
        price_match = _PRICE_IN_TEXT.search(body)
        price_line = price_match.group(0) if price_match else ""
        description = " ".join(
            line for line in lines[1:6] if line != price_line and not _PRICE_IN_TEXT.search(line)
        )[:400]
        message = "\n".join(part for part in (title, price_line, description) if part)
        if not message:
            continue
        postings.append(
            {
                "post_id": f"mp-{item_id}",
                "url": href,
                "message": message,
                "author": None,
                "comment_count": None,
                "comments": [],
                "posted_at": None,
                "group_slug": "marketplace",
            }
        )
    return postings
