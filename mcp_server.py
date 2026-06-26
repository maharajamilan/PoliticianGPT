#!/usr/bin/env python3
"""
MCP server for PoliticianGPT — exposes search tools to Claude Code.
Configure in ~/.claude/settings.json:

{
  "mcpServers": {
    "politiciangpt-kelly": {
      "command": "python3",
      "args": ["/path/to/PoliticianGPT/mcp_server.py", "--db", "/path/to/kelly.db", "--name", "Senator Mark Kelly"]
    }
  }
}
"""

import sqlite3
import argparse
import os
import sys
from mcp.server.fastmcp import FastMCP

# Parse args before FastMCP starts
parser = argparse.ArgumentParser()
parser.add_argument("--db", required=True, help="Path to SQLite database")
parser.add_argument("--name", required=True, help="Politician's full name/title (e.g. 'Senator Mark Kelly')")
args, _ = parser.parse_known_args()

DB_PATH = os.path.abspath(args.db)
POLITICIAN_NAME = args.name

mcp = FastMCP("PoliticianGPT")


def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def table_has_rows(conn, table):
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] > 0
    except sqlite3.OperationalError:
        return False


@mcp.tool()
def search_press_releases(
    query: str,
    date_from: str = "",
    date_to: str = "",
    limit: int = 15,
) -> str:
    """
    Search a politician's press releases.

    Args:
        query: Search terms. Supports FTS5: "exact phrase", AND, OR, NOT, wild*
        date_from: Optional start date (YYYY-MM-DD)
        date_to: Optional end date (YYYY-MM-DD)
        limit: Max results (default 15, max 100)
    """
    limit = min(limit, 100)
    conn = get_conn()

    sql = """
        SELECT pr.date, pr.title, pr.url,
               snippet(press_releases_fts, 2, '[[', ']]', '...', 30) AS snip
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

    try:
        rows = conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError as e:
        return f"Query error: {e}"
    finally:
        conn.close()

    if not rows:
        return f'No press releases found for "{query}" ({POLITICIAN_NAME}).'

    total = get_conn().execute("SELECT COUNT(*) FROM press_releases").fetchone()[0]
    out = [f'[{POLITICIAN_NAME}] {len(rows)} press release(s) for "{query}" (searched {total:,} total):\n']
    for i, row in enumerate(rows, 1):
        out.append(f"{i}. [{row['date']}] {row['title']}")
        out.append(f"   {row['url']}")
        out.append(f"   ...{row['snip']}...")
        out.append("")
    return "\n".join(out)


@mcp.tool()
def search_tweets(
    query: str,
    date_from: str = "",
    date_to: str = "",
    limit: int = 15,
) -> str:
    """
    Search a politician's tweets.

    Args:
        query: Search terms (FTS5 syntax)
        date_from: Optional start date (YYYY-MM-DD)
        date_to: Optional end date (YYYY-MM-DD)
        limit: Max results (default 15, max 100)
    """
    limit = min(limit, 100)
    conn = get_conn()

    if not table_has_rows(conn, "tweets"):
        conn.close()
        return "No tweets in DB yet. Run scrape_tweets.py first."

    sql = """
        SELECT t.date, t.text, t.url, t.handle,
               snippet(tweets_fts, 0, '[[', ']]', '...', 40) AS snip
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

    try:
        rows = conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError as e:
        return f"Query error: {e}"
    finally:
        conn.close()

    if not rows:
        return f'No tweets found for "{query}" ({POLITICIAN_NAME}).'

    total = get_conn().execute("SELECT COUNT(*) FROM tweets").fetchone()[0]
    out = [f'[{POLITICIAN_NAME}] {len(rows)} tweet(s) for "{query}" (searched {total:,} total):\n']
    for i, row in enumerate(rows, 1):
        out.append(f"{i}. [@{row['handle']}] [{row['date']}] {row['url']}")
        out.append(f"   {row['snip']}")
        out.append("")
    return "\n".join(out)


@mcp.tool()
def db_status() -> str:
    """Returns the current status of the database — record counts and date ranges."""
    conn = get_conn()
    pr = conn.execute("SELECT COUNT(*), MIN(date), MAX(date) FROM press_releases").fetchone()
    lines = [
        f"PoliticianGPT — {POLITICIAN_NAME}",
        "=" * 40,
        f"Press releases: {pr[0]:,}  ({pr[1]} → {pr[2]})",
    ]
    if table_has_rows(conn, "tweets"):
        tw = conn.execute("SELECT COUNT(*), MIN(date), MAX(date) FROM tweets").fetchone()
        lines.append(f"Tweets:         {tw[0]:,}  ({tw[1]} → {tw[2]})")
    else:
        lines.append("Tweets:         0  (run scrape_tweets.py to populate)")
    conn.close()
    return "\n".join(lines)


if __name__ == "__main__":
    mcp.run(transport="stdio")
