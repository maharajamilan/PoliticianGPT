#!/usr/bin/env python3
"""
Search a politician's press releases and tweets database.

Usage:
    python3 search.py --db kelly.db "immigration border"
    python3 search.py --db kelly.db "gun control" --from 2023-01-01 --to 2024-12-31
    python3 search.py --db kelly.db "water" --tweets
    python3 search.py --db kelly.db "water" --press
    python3 search.py --db kelly.db "water" --all --limit 20

FTS5 syntax:
    "exact phrase"     phrase search
    term1 AND term2    both required
    term1 OR term2     either
    term1 NOT term2    exclude
    term*              prefix wildcard
"""

import sqlite3
import argparse
import os
import textwrap


def table_has_rows(conn, table):
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] > 0
    except sqlite3.OperationalError:
        return False


def count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def search_press_releases(conn, query, date_from=None, date_to=None, limit=15):
    sql = """
        SELECT pr.date, pr.title, pr.url,
               snippet(press_releases_fts, 2, '[', ']', '...', 30) AS snip
        FROM press_releases_fts
        JOIN press_releases pr ON pr.id = press_releases_fts.rowid
        WHERE press_releases_fts MATCH ?
    """
    params = [query]
    if date_from:
        sql += " AND pr.date >= ?"
        params.append(date_from)
    if date_to:
        sql += " AND pr.date <= ?"
        params.append(date_to)
    sql += " ORDER BY rank LIMIT ?"
    params.append(limit)
    return conn.execute(sql, params).fetchall()


def search_tweets(conn, query, date_from=None, date_to=None, limit=15):
    sql = """
        SELECT t.date, t.text, t.url, t.handle,
               snippet(tweets_fts, 0, '[', ']', '...', 40) AS snip
        FROM tweets_fts
        JOIN tweets t ON t.id = tweets_fts.rowid
        WHERE tweets_fts MATCH ?
    """
    params = [query]
    if date_from:
        sql += " AND t.date >= ?"
        params.append(date_from)
    if date_to:
        sql += " AND t.date <= ?"
        params.append(date_to)
    sql += " ORDER BY rank LIMIT ?"
    params.append(limit)
    return conn.execute(sql, params).fetchall()


def search_op_eds(conn, query, date_from=None, date_to=None, limit=15):
    sql = """
        SELECT oe.date, oe.title, oe.outlet, oe.url, oe.needs_manual_retrieval,
               snippet(op_eds_fts, 1, '[', ']', '...', 30) AS snip
        FROM op_eds_fts
        JOIN op_eds oe ON oe.id = op_eds_fts.rowid
        WHERE op_eds_fts MATCH ?
    """
    params = [query]
    if date_from:
        sql += " AND oe.date >= ?"
        params.append(date_from)
    if date_to:
        sql += " AND oe.date <= ?"
        params.append(date_to)
    sql += " ORDER BY rank LIMIT ?"
    params.append(limit)
    return conn.execute(sql, params).fetchall()


def main():
    parser = argparse.ArgumentParser(description="Search politician press releases and tweets")
    parser.add_argument("query", help="Search terms")
    parser.add_argument("--db", required=True, help="Path to SQLite database")
    parser.add_argument("--from", dest="date_from", metavar="YYYY-MM-DD")
    parser.add_argument("--to", dest="date_to", metavar="YYYY-MM-DD")
    parser.add_argument("--limit", type=int, default=15)
    parser.add_argument("--press", action="store_true")
    parser.add_argument("--tweets", action="store_true")
    parser.add_argument("--all", dest="all_sources", action="store_true")
    args = parser.parse_args()

    conn = sqlite3.connect(args.db)
    has_press = table_has_rows(conn, "press_releases")
    has_tweets = table_has_rows(conn, "tweets")

    if args.tweets:
        do_press, do_tweets = False, True
    elif args.press:
        do_press, do_tweets = True, False
    elif args.all_sources:
        do_press, do_tweets = True, True
    else:
        do_press, do_tweets = has_press, has_tweets

    print(f'\nSearching for: "{args.query}"', end="")
    if args.date_from or args.date_to:
        print(f" | {args.date_from or '…'} → {args.date_to or 'present'}", end="")
    print()

    if do_press and has_press:
        pr_count = count(conn, "press_releases")
        print(f"\n{'='*70}\nPRESS RELEASES ({pr_count:,} total)\n{'='*70}")
        results = search_press_releases(conn, args.query, args.date_from, args.date_to, args.limit)
        if not results:
            print("  No results.")
        for i, (date, title, url, snip) in enumerate(results, 1):
            print(f"\n{i}. [{date}] {title}")
            print(f"   {url}")
            print(textwrap.fill(snip, 66, initial_indent="   ", subsequent_indent="   "))
        print(f"\n  — {len(results)} result(s) —")

    if do_tweets:
        if not has_tweets:
            print("\nNo tweets in DB yet. Run scrape_tweets.py first.")
        else:
            tw_count = count(conn, "tweets")
            print(f"\n{'='*70}\nTWEETS ({tw_count:,} total)\n{'='*70}")
            results = search_tweets(conn, args.query, args.date_from, args.date_to, args.limit)
            if not results:
                print("  No results.")
            for i, (date, text, url, handle, snip) in enumerate(results, 1):
                print(f"\n{i}. [@{handle}] [{date}] {url}")
                print(textwrap.fill(snip, 66, initial_indent="   ", subsequent_indent="   "))
            print(f"\n  — {len(results)} result(s) —")

    # Op-eds (shown unless the user restricted to press or tweets only)
    if table_has_rows(conn, "op_eds") and not args.tweets and not args.press:
        oe_count = count(conn, "op_eds")
        print(f"\n{'='*70}\nOP-EDS ({oe_count:,} total)\n{'='*70}")
        results = search_op_eds(conn, args.query, args.date_from, args.date_to, args.limit)
        if not results:
            print("  No results.")
        for i, (date, title, outlet, url, manual, snip) in enumerate(results, 1):
            flag = "  [EXCERPT ONLY — full text needs manual retrieval]" if manual else ""
            print(f"\n{i}. [{date}] [{outlet}] {title}{flag}")
            print(f"   {url}")
            print(textwrap.fill(snip, 66, initial_indent="   ", subsequent_indent="   "))
        print(f"\n  — {len(results)} result(s) —")

    conn.close()
    print()


if __name__ == "__main__":
    main()
