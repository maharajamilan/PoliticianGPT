#!/usr/bin/env python3
"""
Scrape press releases for any politician whose website runs on WordPress.
Works out of the box for U.S. Senate and House websites, and most
campaign/official sites built on WordPress + JetEngine.

Usage:
    python3 scrape_press_releases.py --url https://www.kelly.senate.gov --slug press_releases --db kelly.db
    python3 scrape_press_releases.py --url https://www.warren.senate.gov --slug press_releases --db warren.db
"""

import argparse
import requests
import sqlite3
import time
import re
from html.parser import HTMLParser


class HTMLStripper(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text = []

    def handle_data(self, d):
        self.text.append(d)

    def get_text(self):
        return " ".join(self.text)


def strip_html(html: str) -> str:
    s = HTMLStripper()
    s.feed(html)
    return re.sub(r"\s+", " ", s.get_text()).strip()


def init_db(conn: sqlite3.Connection):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS press_releases (
            id          INTEGER PRIMARY KEY,
            date        TEXT,
            title       TEXT,
            excerpt     TEXT,
            content     TEXT,
            url         TEXT,
            slug        TEXT
        )
    """)
    conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS press_releases_fts
        USING fts5(
            title, excerpt, content,
            content='press_releases',
            content_rowid='id'
        )
    """)
    conn.execute("""
        CREATE TRIGGER IF NOT EXISTS pr_ai AFTER INSERT ON press_releases BEGIN
            INSERT INTO press_releases_fts(rowid, title, excerpt, content)
            VALUES (new.id, new.title, new.excerpt, new.content);
        END
    """)
    conn.commit()


def fetch_page(session, base_url, slug, page, per_page=100):
    url = f"{base_url}/wp-json/wp/v2/{slug}"
    r = session.get(
        url,
        params={"per_page": per_page, "page": page, "_fields": "id,date,title,excerpt,content,link,slug"},
        headers={"User-Agent": "Mozilla/5.0 (research scraper)"},
        timeout=30,
    )
    r.raise_for_status()
    total = int(r.headers.get("X-WP-Total", 0))
    total_pages = int(r.headers.get("X-WP-TotalPages", 1))
    return r.json(), total, total_pages


def discover_post_type(base_url):
    """Try common post type slugs and return the first one that has content."""
    candidates = ["press_releases", "press-releases", "posts", "news", "newsroom"]
    session = requests.Session()
    for slug in candidates:
        try:
            r = session.get(
                f"{base_url}/wp-json/wp/v2/{slug}",
                params={"per_page": 1},
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=10,
            )
            if r.status_code == 200 and int(r.headers.get("X-WP-Total", 0)) > 0:
                print(f"  Found post type: {slug} ({r.headers.get('X-WP-Total')} items)")
                return slug
        except Exception:
            continue
    return None


def main():
    parser = argparse.ArgumentParser(description="Scrape politician press releases into SQLite")
    parser.add_argument("--url", required=True, help="Base website URL (e.g. https://www.kelly.senate.gov)")
    parser.add_argument("--slug", default=None, help="WordPress post type slug (auto-detected if omitted)")
    parser.add_argument("--db", required=True, help="Path to SQLite database file")
    args = parser.parse_args()

    base_url = args.url.rstrip("/")

    print(f"Target: {base_url}")

    slug = args.slug
    if not slug:
        print("Auto-detecting post type...")
        slug = discover_post_type(base_url)
        if not slug:
            print("ERROR: Could not find a press releases post type. Try passing --slug manually.")
            print("Hint: visit {base_url}/wp-json/wp/v2/types to see available post types.")
            return

    conn = sqlite3.connect(args.db)
    init_db(conn)

    existing_ids = set(row[0] for row in conn.execute("SELECT id FROM press_releases"))
    print(f"Already in DB: {len(existing_ids)}")

    session = requests.Session()
    _, total, total_pages = fetch_page(session, base_url, slug, 1)
    print(f"Total on site: {total} across {total_pages} pages")

    inserted = skipped = 0

    for page in range(1, total_pages + 1):
        try:
            posts, _, _ = fetch_page(session, base_url, slug, page)
        except requests.RequestException as e:
            print(f"\n  ERROR page {page}: {e}, retrying...")
            time.sleep(5)
            try:
                posts, _, _ = fetch_page(session, base_url, slug, page)
            except Exception as e2:
                print(f"  FAILED page {page}: {e2}, skipping")
                continue

        rows = []
        for p in posts:
            pid = p["id"]
            if pid in existing_ids:
                skipped += 1
                continue
            rows.append((
                pid,
                p.get("date", "")[:10],
                strip_html(p.get("title", {}).get("rendered", "")),
                strip_html(p.get("excerpt", {}).get("rendered", "")),
                strip_html(p.get("content", {}).get("rendered", "")),
                p.get("link", ""),
                p.get("slug", ""),
            ))
            existing_ids.add(pid)

        if rows:
            conn.executemany(
                "INSERT INTO press_releases (id, date, title, excerpt, content, url, slug) VALUES (?,?,?,?,?,?,?)",
                rows,
            )
            conn.commit()
            inserted += len(rows)

        print(f"\r  Page {page}/{total_pages} | inserted={inserted} skipped={skipped}", end="", flush=True)
        time.sleep(0.3)

    print(f"\nDone. Inserted {inserted} new press releases.")
    conn.close()


if __name__ == "__main__":
    main()
