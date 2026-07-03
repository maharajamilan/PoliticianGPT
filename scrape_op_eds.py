#!/usr/bin/env python3
"""
Scrape a politician's op-eds into the database, from two sources:

1. Op-ed announcements among their press releases (already scraped by
   scrape_press_releases.py). Offices typically post these with titles like
   "ICYMI: ... Pens Op-Ed", "READ: ...", or "OP-ED: ...". This script
   re-fetches those posts from the WordPress API to recover the external
   outlet links, then fetches the outlet page for full text. Paywalled
   pieces are tried against the Internet Archive; if that fails they keep
   the office's excerpt and are flagged needs_manual_retrieval=1.
2. Optionally, a Medium account via RSS (--medium HANDLE).

Usage:
    python3 scrape_op_eds.py --url https://www.kelly.senate.gov --db kelly.db --medium SenMarkKelly
    python3 scrape_op_eds.py --url https://www.warren.senate.gov --db warren.db

Customizing detection: if the office uses different title conventions,
add patterns with --patterns (SQL LIKE syntax, comma-separated):
    python3 scrape_op_eds.py --url ... --db ... --patterns "%column%,%writes in%"
"""

import argparse
import requests
import sqlite3
import re
import time
from html.parser import HTMLParser

HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}

PAYWALLED_DOMAINS = ["nytimes.com", "wsj.com", "washingtonpost.com", "bloomberg.com", "ft.com", "theatlantic.com"]

SKIP_DOMAINS = [
    "twitter.com", "x.com", "facebook.com", "youtube.com", "instagram.com",
    "senate.gov", "house.gov", "congress.gov",
]

DEFAULT_PATTERNS = [
    "%op-ed%", "%op ed%", "%oped%", "%READ:%", "%Pens %",
    "%Posts Piece%", "%Letter to the Editor%", "%Writes in%", "%Authors %",
]

OUTLET_NAMES = {
    "nytimes.com": "New York Times",
    "wsj.com": "Wall Street Journal",
    "washingtonpost.com": "Washington Post",
    "foxnews.com": "Fox News",
    "cnn.com": "CNN",
    "usatoday.com": "USA Today",
    "azcentral.com": "Arizona Republic",
    "medium.com": "Medium",
    "defensenews.com": "Defense News",
    "defenseone.com": "Defense One",
    "militarytimes.com": "Military Times",
    "thehill.com": "The Hill",
    "politico.com": "Politico",
}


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


def clean_boilerplate(text: str) -> str:
    """Remove CSS/junk that leaks through archive.org page extractions."""
    text = re.sub(r"@media[^{]*\{[^}]*\}", " ", text)
    text = re.sub(r"\.css-[\w-]+\s*\{[^}]*\}", " ", text)
    text = re.sub(r"\.css-[\w-]+[^ ]*", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def init_db(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS op_eds (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            date        TEXT,
            title       TEXT,
            outlet      TEXT,
            url         TEXT UNIQUE,
            source_url  TEXT,
            content     TEXT,
            needs_manual_retrieval INTEGER DEFAULT 0
        )
    """)
    conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS op_eds_fts
        USING fts5(title, content, content='op_eds', content_rowid='id')
    """)
    conn.execute("""
        CREATE TRIGGER IF NOT EXISTS oe_ai AFTER INSERT ON op_eds BEGIN
            INSERT INTO op_eds_fts(rowid, title, content)
            VALUES (new.id, new.title, new.content);
        END
    """)
    conn.commit()


def outlet_from_url(url):
    m = re.search(r"https?://(?:www\.)?([^/]+)", url)
    domain = m.group(1) if m else url
    for d, n in OUTLET_NAMES.items():
        if d in domain:
            return n
    return domain


def is_paywalled(url):
    return any(d in url for d in PAYWALLED_DOMAINS)


def extract_paragraphs(html):
    paras = re.findall(r"<p[^>]*>(.*?)</p>", html, re.DOTALL)
    text = " ".join(strip_html(p) for p in paras)
    return clean_boilerplate(text)


def fetch_article_text(url, min_chars=800):
    try:
        r = requests.get(url, headers=HEADERS, timeout=25)
        if r.status_code != 200:
            return None
        text = extract_paragraphs(r.text)
        return text if len(text) > min_chars else None
    except requests.RequestException:
        return None


def fetch_from_wayback(url, min_chars=1500):
    """Try the Internet Archive for paywalled/dead pieces."""
    try:
        r = requests.get(
            "https://archive.org/wayback/available",
            params={"url": url.split("?")[0]},
            headers=HEADERS, timeout=20,
        )
        snap = r.json().get("archived_snapshots", {}).get("closest", {})
        if not snap.get("available"):
            return None, None
        a = requests.get(snap["url"], headers=HEADERS, timeout=45)
        text = extract_paragraphs(a.text)
        if len(text) > min_chars:
            return text[:50000], snap["url"]
        return None, None
    except requests.RequestException:
        return None, None


def find_post_type_slug(base_url):
    """Detect which WP post type holds press releases (same logic as scrape_press_releases)."""
    for slug in ["press_releases", "press-releases", "posts", "news", "newsroom"]:
        try:
            r = requests.get(
                f"{base_url}/wp-json/wp/v2/{slug}",
                params={"per_page": 1}, headers=HEADERS, timeout=10,
            )
            if r.status_code == 200 and int(r.headers.get("X-WP-Total", 0)) > 0:
                return slug
        except Exception:
            continue
    return None


def scrape_announcements(conn, base_url, patterns, slug=None):
    print("=== Source 1: press release op-ed announcements ===")
    where = " OR ".join(["title LIKE ? COLLATE NOCASE"] * len(patterns))
    rows = conn.execute(
        f"SELECT id, date, title FROM press_releases WHERE {where}", patterns
    ).fetchall()
    print(f"Found {len(rows)} candidate announcements")

    slug = slug or find_post_type_slug(base_url)
    if not slug:
        print("ERROR: could not detect WP post type; pass --slug")
        return

    site_domain = re.sub(r"https?://(www\.)?", "", base_url).strip("/")
    skip = SKIP_DOMAINS + [site_domain]

    added = 0
    for pid, date, title in rows:
        try:
            r = requests.get(
                f"{base_url}/wp-json/wp/v2/{slug}/{pid}",
                params={"_fields": "content,link"},
                headers=HEADERS, timeout=30,
            )
            data = r.json()
        except Exception as e:
            print(f"  ERROR fetching {pid}: {e}")
            continue

        html = data.get("content", {}).get("rendered", "")
        source_url = data.get("link", "")
        excerpt = strip_html(html)

        links = re.findall(r'href="(https?://[^"]+)"', html)
        ext = [l for l in links if not any(d in l for d in skip)]
        outlet_url = ext[0] if ext else source_url

        if conn.execute("SELECT 1 FROM op_eds WHERE url = ?", (outlet_url,)).fetchone():
            continue

        outlet = outlet_from_url(outlet_url) if ext else "unknown"
        content = excerpt
        needs_manual = 0

        if ext:
            full = None
            if not is_paywalled(outlet_url):
                full = fetch_article_text(outlet_url)
            if not full:
                full, snap_url = fetch_from_wayback(outlet_url)
                if full:
                    source_url = snap_url
            if full:
                content = full
            else:
                needs_manual = 1

        conn.execute(
            "INSERT OR IGNORE INTO op_eds (date, title, outlet, url, source_url, content, needs_manual_retrieval) VALUES (?,?,?,?,?,?,?)",
            (date, title, outlet, outlet_url, source_url, content, needs_manual),
        )
        added += 1
        flag = " [NEEDS MANUAL]" if needs_manual else ""
        print(f"  + [{date}] {outlet}: {title[:65]}{flag}")
        time.sleep(0.4)

    conn.commit()
    print(f"Added {added} from press releases\n")


def scrape_medium(conn, handle, since=None):
    print(f"=== Source 2: Medium (@{handle}) ===")
    try:
        r = requests.get(
            "https://api.rss2json.com/v1/api.json",
            params={"rss_url": f"https://medium.com/feed/@{handle}"},
            headers=HEADERS, timeout=30,
        )
        data = r.json()
    except Exception as e:
        print(f"  ERROR: {e}")
        return

    if data.get("status") != "ok":
        print(f"  RSS fetch failed: {data.get('message')}")
        return

    added = 0
    for item in data.get("items", []):
        url = item.get("link", "").split("?")[0]
        if conn.execute("SELECT 1 FROM op_eds WHERE url = ?", (url,)).fetchone():
            continue
        date = item.get("pubDate", "")[:10]
        if since and date < since:
            continue
        conn.execute(
            "INSERT OR IGNORE INTO op_eds (date, title, outlet, url, source_url, content, needs_manual_retrieval) VALUES (?,?,?,?,?,?,0)",
            (date, item.get("title", ""), "Medium", url, url, strip_html(item.get("content", ""))),
        )
        added += 1
        print(f"  + [{date}] Medium: {item.get('title','')[:65]}")

    conn.commit()
    print(f"Added {added} from Medium\n")


def main():
    parser = argparse.ArgumentParser(description="Scrape politician op-eds into SQLite")
    parser.add_argument("--url", required=True, help="Base website URL (e.g. https://www.kelly.senate.gov)")
    parser.add_argument("--db", required=True, help="Path to SQLite database (must already contain press_releases)")
    parser.add_argument("--slug", default=None, help="WP post type slug (auto-detected if omitted)")
    parser.add_argument("--medium", default=None, help="Medium handle to also scrape (without @)")
    parser.add_argument("--since", default=None, help="Ignore items before this date (YYYY-MM-DD)")
    parser.add_argument("--patterns", default=None, help="Comma-separated extra SQL LIKE patterns for op-ed titles")
    args = parser.parse_args()

    conn = sqlite3.connect(args.db)

    try:
        n = conn.execute("SELECT COUNT(*) FROM press_releases").fetchone()[0]
    except sqlite3.OperationalError:
        print("ERROR: no press_releases table in this DB. Run scrape_press_releases.py first.")
        return
    print(f"Press releases in DB: {n}")

    init_db(conn)

    patterns = DEFAULT_PATTERNS[:]
    if args.patterns:
        patterns += [p.strip() for p in args.patterns.split(",") if p.strip()]

    scrape_announcements(conn, args.url.rstrip("/"), patterns, args.slug)

    if args.medium:
        scrape_medium(conn, args.medium, args.since)

    total = conn.execute("SELECT COUNT(*) FROM op_eds").fetchone()[0]
    manual = conn.execute("SELECT COUNT(*) FROM op_eds WHERE needs_manual_retrieval = 1").fetchone()[0]
    print(f"op_eds table: {total} total, {manual} flagged for manual retrieval")
    if manual:
        print("\nFlagged for manual retrieval (try web.archive.org or library access):")
        for d, t, u in conn.execute("SELECT date, title, url FROM op_eds WHERE needs_manual_retrieval = 1 ORDER BY date"):
            print(f"  [{d}] {t[:70]}")
            print(f"      {u}")
    conn.close()


if __name__ == "__main__":
    main()
