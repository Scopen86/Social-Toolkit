import os
import argparse
import sys

from selenium import webdriver
from selenium.webdriver.chrome.options import Options

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
AUTH_DIR = os.path.join(DATA_DIR, "auth")
DEFAULT_GROUPS_DB = os.path.join(DATA_DIR, "facebook_groups.db")
DEFAULT_DEALS_DB = os.path.join(DATA_DIR, "deals.db")

if ROOT_DIR not in sys.path:
    sys.path.append(ROOT_DIR)

from lib import deal_engine, deal_llm, deal_pipeline, deal_scraper
from lib.facebook_engine import login
from lib.groups_db import load_group_urls


def run_deal_watch(
    driver,
    group_links,
    *,
    max_posts,
    db_path,
    ntfy_topic,
    use_llm=False,
    query=None,
    marketplace=False,
    log=print,
):
    targets = [("group", link) for link in group_links]
    if query:
        targets.append(("search", query))
        if marketplace:
            targets.append(("marketplace", query))

    processed = 0
    postings_seen = 0
    sent = 0
    for kind, value in targets:
        processed += 1
        log(f"Scraping {kind} ({processed}/{len(targets)}): {value}")
        try:
            if kind == "group":
                postings = deal_scraper.scrape_group_feed(
                    driver=driver, group_url=value, max_posts=max_posts, log=log
                )
            elif kind == "search":
                postings = deal_scraper.scrape_search(
                    driver=driver, query=value, max_posts=max_posts, log=log
                )
            else:
                postings = deal_scraper.scrape_marketplace(
                    driver=driver, query=value, max_posts=max_posts, log=log
                )
            log(f"Scraped {len(postings)} post(s) from {kind} {value}")
            postings_seen += len(postings)
            if not postings:
                continue
            log(f"Processing {len(postings)} post(s) from {kind} {value} (DB entries are logged below as they are written)...")
            alerts = deal_pipeline.process_postings(
                postings,
                db_path=db_path,
                ntfy_topic=ntfy_topic,
                send_alert=deal_engine.send_good_deal,
                llm_extract=deal_llm.batch_extract if use_llm else None,
                log=log,
            )
            sent += len(alerts)
        except Exception as exc:
            log(f"ERROR processing {kind} {value}: {exc}")
    return {"groups": processed, "postings": postings_seen, "alerts": sent}


def main():
    log = print
    parser = argparse.ArgumentParser(description="Facebook group deal watch: scrape, extract, alert good deals via ntfy")
    parser.add_argument("-l", "--login", action="store_true", help="Force credential login (skip cookies)")
    parser.add_argument(
        "--credential_file",
        nargs="?",
        default=os.path.join(AUTH_DIR, "facebook_credentials.txt"),
        help="Path to the credential file",
    )
    parser.add_argument(
        "--cookies_file",
        nargs="?",
        default=os.path.join(AUTH_DIR, "facebook_cookies.json"),
        help="Path to the cookie file",
    )
    parser.add_argument(
        "--groups_db",
        nargs="?",
        default=DEFAULT_GROUPS_DB,
        help="Path to the Facebook groups SQLite database",
    )
    parser.add_argument(
        "--deals_db",
        nargs="?",
        default=DEFAULT_DEALS_DB,
        help="Path to the deals SQLite database",
    )
    parser.add_argument(
        "--ntfy_topic",
        default="social-deals",
        help="ntfy topic to publish good-deal alerts to",
    )
    parser.add_argument(
        "--max-posts",
        type=int,
        default=deal_scraper.DEFAULT_MAX_POSTS,
        help="Maximum posts to scrape per group",
    )
    parser.add_argument(
        "--use-llm",
        action="store_true",
        help="Add a batched Gemma 4 extraction pass (needs GEMINI_API_KEY)",
    )
    parser.add_argument(
        "--query",
        default=None,
        help="Also scrape Facebook search results for this query",
    )
    parser.add_argument(
        "--marketplace",
        action="store_true",
        help="With --query, also scrape Marketplace search results",
    )
    parser.add_argument(
        "--include-groups",
        action="store_true",
        help="With --query, still scrape the groups database",
    )
    args = parser.parse_args()

    if args.query and not args.include_groups:
        group_links = []
        log("Query mode: skipping groups (use --include-groups to include them).")
    else:
        group_links = load_group_urls(args.groups_db)
        log(f"Loaded {len(group_links)} group(s) from {args.groups_db}")

    chrome_options = Options()
    driver = webdriver.Chrome(options=chrome_options)
    driver.maximize_window()

    try:
        login(
            driver=driver,
            use_cookies=not args.login,
            credential_file=args.credential_file,
            cookies_file=args.cookies_file,
        )
        result = run_deal_watch(
            driver=driver,
            group_links=group_links,
            max_posts=args.max_posts,
            db_path=args.deals_db,
            ntfy_topic=args.ntfy_topic,
            use_llm=args.use_llm,
            query=args.query,
            marketplace=args.marketplace,
            log=log,
        )
    finally:
        driver.quit()

    log(f"Deal watch finished. Processed {result['groups']} group(s). Alerts sent: {result['alerts']}.")


if __name__ == "__main__":
    main()
