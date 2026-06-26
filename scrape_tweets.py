#!/usr/bin/env python3
"""
Scrape tweets for any Twitter/X account using twscrape.

Setup (one-time):
    pip3 install twscrape
    python3 scrape_tweets.py --setup

Then scrape one or more accounts:
    python3 scrape_tweets.py --handles SenMarkKelly CaptMarkKelly --db kelly.db
"""

import asyncio
import sqlite3
import sys
import os
import argparse


def init_db(conn: sqlite3.Connection):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS tweets (
            id            INTEGER PRIMARY KEY,
            date          TEXT,
            text          TEXT,
            url           TEXT,
            handle        TEXT,
            reply_count   INTEGER,
            retweet_count INTEGER,
            like_count    INTEGER
        )
    """)
    conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS tweets_fts
        USING fts5(
            text,
            content='tweets',
            content_rowid='id'
        )
    """)
    conn.execute("""
        CREATE TRIGGER IF NOT EXISTS tweet_ai AFTER INSERT ON tweets BEGIN
            INSERT INTO tweets_fts(rowid, text) VALUES (new.id, new.text);
        END
    """)
    conn.commit()


async def scrape(db_path, handles):
    try:
        from twscrape import API
    except ImportError:
        print("ERROR: twscrape not installed. Run: pip3 install twscrape")
        sys.exit(1)

    # Look for accounts.db in same directory as the db file
    accounts_db = os.path.join(os.path.dirname(os.path.abspath(db_path)), "accounts.db")
    api = API(accounts_db)

    conn = sqlite3.connect(db_path)
    init_db(conn)
    existing = set(row[0] for row in conn.execute("SELECT id FROM tweets"))
    print(f"Already in DB: {len(existing)} tweets")

    inserted = 0
    for handle in handles:
        user = await api.user_by_login(handle)
        if not user:
            print(f"Could not find @{handle} — skipping.")
            continue

        print(f"Fetching tweets for @{handle} (id={user.id})...")
        async for tweet in api.user_tweets(user.id, limit=10000):
            if tweet.id in existing:
                continue
            conn.execute(
                "INSERT INTO tweets (id, date, text, url, handle, reply_count, retweet_count, like_count) VALUES (?,?,?,?,?,?,?,?)",
                (
                    tweet.id,
                    tweet.date.strftime("%Y-%m-%d"),
                    tweet.rawContent,
                    f"https://twitter.com/{handle}/status/{tweet.id}",
                    handle,
                    tweet.replyCount,
                    tweet.retweetCount,
                    tweet.likeCount,
                ),
            )
            existing.add(tweet.id)
            inserted += 1
            if inserted % 100 == 0:
                conn.commit()
                print(f"  {inserted} tweets inserted...")

        conn.commit()
        print(f"  Done with @{handle}.")

    print(f"\nFinished. Inserted {inserted} new tweets. DB has {len(existing)} total.")
    conn.close()


async def setup(db_path):
    try:
        from twscrape import API
    except ImportError:
        print("ERROR: twscrape not installed. Run: pip3 install twscrape")
        sys.exit(1)

    print("""
Cookie-based setup (bypasses Cloudflare):

1. Open x.com in Firefox and log in
2. Press F12 to open DevTools → Storage tab → Cookies → https://x.com
3. Find 'auth_token' and copy its Value
4. Find 'ct0' and copy its Value
""")
    username = input("Your Twitter username (without @): ").strip()
    email = input("Your Twitter email: ").strip()
    auth_token = input("auth_token cookie value: ").strip()
    ct0 = input("ct0 cookie value: ").strip()
    cookies = f"auth_token={auth_token}; ct0={ct0}"

    accounts_db = os.path.join(os.path.dirname(os.path.abspath(db_path)), "accounts.db")
    api = API(accounts_db)
    await api.pool.delete_accounts(username)
    await api.pool.add_account_cookies(username, cookies)

    accounts = await api.pool.get_all()
    active = [a for a in accounts if a.active]
    if active:
        print(f"\nSuccess! {len(active)} active account(s). Ready to scrape.")
    else:
        print("\nCookies may be expired or ct0 was missing. Try again with fresh cookies.")


def main():
    parser = argparse.ArgumentParser(description="Scrape politician tweets into SQLite")
    parser.add_argument("--handles", nargs="+", help="Twitter handles to scrape (without @)")
    parser.add_argument("--db", default="politician.db", help="Path to SQLite database file")
    parser.add_argument("--setup", action="store_true", help="One-time Twitter account setup")
    args = parser.parse_args()

    if args.setup:
        asyncio.run(setup(args.db))
    else:
        if not args.handles:
            print("ERROR: Provide --handles, e.g. --handles SenMarkKelly CaptMarkKelly")
            sys.exit(1)
        asyncio.run(scrape(args.db, args.handles))


if __name__ == "__main__":
    main()
