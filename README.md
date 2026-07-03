# PoliticianGPT

A tool that scrapes a politician's press releases and tweets into a local, searchable database, then lets you ask Claude about their positions on any topic — directly inside Claude Code.

Built for researchers, journalists, and political analysts who want a fast, citation-backed way to track what a politician has actually said.

---

## What you'll need before starting

- A Mac or Linux computer
- **Claude Code** installed and running in Terminal. If you haven't set it up yet, follow [Anthropic's installation guide](https://docs.anthropic.com/en/docs/claude-code).
- **Python 3** — you probably already have it. To check, open Terminal and type `python3 --version`. If you see a version number, you're good.
- A **Twitter/X account** (your real one is fine) for scraping tweets.
- The politician you want to track must have a public website built on WordPress (this covers nearly all U.S. Senate and House websites).

---

## Step 1 — Download the project

Open Terminal and run:

```bash
git clone https://github.com/maharajamilan/PoliticianGPT.git
cd ~/Desktop/PoliticianGPT
```

If you don't have git, you can also click the green "Code" button on this GitHub page and choose "Download ZIP", then unzip it to your Desktop.

---

## Step 2 — Install dependencies

In Terminal, run:

```bash
pip3 install requests beautifulsoup4 mcp twscrape
```

This installs the Python libraries the project needs. It may take a minute.

---

## Step 3 — Scrape press releases

Run this command, replacing the URL and file name with your politician:

```bash
python3 scrape_press_releases.py \
  --url https://www.kelly.senate.gov \
  --db kelly.db
```

**What to put for `--url`:** Just the homepage of their official website. For U.S. senators it's usually `https://www.[lastname].senate.gov`. For House members it's usually `https://[lastname].house.gov`.

**What to put for `--db`:** A filename for the database. Use something recognizable like `kelly.db` or `warren.db`. This file will be created automatically in the same folder.

The script will auto-detect the press releases section of the site and download everything. You'll see a progress counter. For a senator with several years of releases, expect a minute or two.

> **Tip:** If the script can't find press releases automatically, try adding `--slug posts` or `--slug news` to the command. You can also visit `https://[their-website]/wp-json/wp/v2/types` in your browser to see all available content types.

---

## Step 4 — Set up Twitter scraping (one-time)

This step connects your Twitter account so the tool can pull tweets. You only need to do this once.

**4a.** Open Firefox and log into x.com.

**4b.** Press **F12** to open Developer Tools. Click the **Storage** tab in the panel that appears. In the left sidebar, click **Cookies**, then click `https://x.com`.

**4c.** In the table, find the row named `auth_token`. Click it and copy the long string in the **Value** column.

**4d.** Find the row named `ct0`. Copy its Value too.

**4e.** Back in Terminal, run:

```bash
python3 scrape_tweets.py --setup --db kelly.db
```

Paste the values when prompted. You should see: `Success! 1 active account(s).`

---

## Step 5 — Scrape tweets

```bash
python3 scrape_tweets.py \
  --handles SenMarkKelly CaptMarkKelly \
  --db kelly.db
```

Replace the handles with the politician's actual Twitter username(s), without the `@`. You can include multiple handles if they run more than one account.

This will run for a while — Twitter rate-limits requests, so it may pause and resume automatically. Leave the Terminal window open. It's fine to do other things in the meantime.

---

## Step 5.5 (optional) — Scrape op-eds

Politicians' offices announce published op-eds in their press releases (with titles like "ICYMI: ... Pens Op-Ed" or "READ: ..."). This script finds those announcements, follows the links to the actual outlets (New York Times, Fox News, local papers, etc.), and pulls the full text where possible. For paywalled pieces it automatically tries the Internet Archive; anything it still can't retrieve keeps the office's excerpt and gets flagged for manual follow-up.

**Run this after Step 3** (it reads from the press releases you already scraped):

```bash
python3 scrape_op_eds.py \
  --url https://www.kelly.senate.gov \
  --db kelly.db \
  --medium SenMarkKelly
```

The `--medium` flag is optional — include it if the politician publishes essays on Medium (many do). Use their Medium handle without the `@`.

At the end, the script prints a list of any pieces it couldn't fully retrieve, with their URLs, so you can grab them manually (try pasting the URL into [web.archive.org](https://web.archive.org), or use library database access if you have it).

> **Tip:** If the office uses unusual title conventions for op-ed announcements, add custom patterns: `--patterns "%column%,%writes in%"` (SQL LIKE syntax, comma-separated).

---

## Step 6 — Connect to Claude Code

This step makes the tool available as a Claude Code MCP server, so Claude can search the database directly when you ask questions.

Open (or create) the file `~/.claude/settings.json` in any text editor and add the following. If the file already exists, merge the `mcpServers` block with whatever is already there — don't replace the whole file.

```json
{
  "mcpServers": {
    "politiciangpt-kelly": {
      "command": "python3",
      "args": [
        "/Users/YOUR_USERNAME/Desktop/PoliticianGPT/mcp_server.py",
        "--db", "/Users/YOUR_USERNAME/Desktop/PoliticianGPT/kelly.db",
        "--name", "Senator Mark Kelly"
      ]
    }
  }
}
```

Replace `YOUR_USERNAME` with your Mac username (the name that appears in Terminal before the `$`), and adjust the `--name` value to match your politician.

To add a second politician later, add another entry under `mcpServers` with a different key (e.g. `"politiciangpt-warren"`).

---

## Step 7 — Set up the Claude skill

Copy the skill template and customize it for your politician:

```bash
mkdir -p ~/.claude/skills/politiciangpt
cp skill_template/SKILL.md ~/.claude/skills/politiciangpt/SKILL.md
```

Then open `~/.claude/skills/politiciangpt/SKILL.md` in a text editor and replace all instances of `{{POLITICIAN_NAME}}` with the politician's name (e.g. `Senator Mark Kelly`) and `{{SKILL_NAME}}` with `politiciangpt`.

---

## Step 8 — Restart Claude Code and start asking questions

Quit Claude Code completely (Cmd+Q), then reopen it in Terminal by typing `claude`.

Now just ask naturally:

- *"What has Senator Kelly said about immigration?"*
- *"What's Senator Kelly's position on gun legislation since 2023?"*
- *"Find Senator Kelly's statements on the filibuster"*

Claude will search the local database and give you a cited, sourced summary.

---

## Keeping the database up to date

Re-run the scrapers periodically to pull in new press releases and tweets:

```bash
cd ~/Desktop/PoliticianGPT
python3 scrape_press_releases.py --url https://www.kelly.senate.gov --db kelly.db
python3 scrape_tweets.py --handles SenMarkKelly CaptMarkKelly --db kelly.db
python3 scrape_op_eds.py --url https://www.kelly.senate.gov --db kelly.db --medium SenMarkKelly
```

Both scripts are incremental — they skip anything already in the database, so subsequent runs are fast.

---

## Adding a second politician

Just repeat Steps 3–7 with a new `--db` file and a new MCP server entry. Each politician gets their own database file; the scripts and MCP server are shared.

---

## Troubleshooting

**"Could not find press releases"** — The website may use a non-standard post type. Visit `https://[their-website]/wp-json/wp/v2/types` in your browser and look for something like `press_releases`, `news`, or `posts`. Then add `--slug [that-name]` to your scrape command.

**Twitter setup fails with a Cloudflare error** — Make sure you grab fresh cookies immediately before running `--setup`, and don't let time pass between copying and pasting them.

**"No active accounts" when scraping tweets** — Your cookies have expired. Re-run `python3 scrape_tweets.py --setup --db [your.db]` with fresh cookies from your browser.

**MCP server not loading in Claude Code** — Make sure you fully quit and restarted Claude Code after editing `settings.json`. Also double-check that the file paths in `settings.json` are correct and use your actual username.
