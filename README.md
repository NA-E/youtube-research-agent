# YouTube Research Scout

A weekly research agent that scouts YouTube for videos on Claude, ChatGPT,
Codex, AI agents, and AI product/CAIO topics, then writes a ranked,
summarized brief to:

- **HTML file** in `reports/<date>/brief.html`
- **Local Excel index** in `briefs_index.xlsx`
- **Google Sheets** (`Research Briefs` tab)
- **Gmail** to your inbox

The agent is **Claude Code itself**, invoked weekly. No Anthropic API
billing — runs on your Claude Code subscription. Deterministic data
gathering (YouTube search + transcripts) is done by Python scripts; the
summarization, scoring, and feedback-application is done by Claude.

---

## Architecture

```
   ┌──────────────────────┐
   │ Scheduled trigger    │  (Claude Code on the Web, weekly)
   │ runs `/scout-run`    │
   └──────────┬───────────┘
              ▼
   ┌──────────────────────┐
   │ Claude Code session  │
   │ reads WEEKLY_RUN.md  │
   └──────────┬───────────┘
              ▼
   ┌──────────────────────┐
   │ fetch_videos.py      │  YouTube Data API + youtube-transcript-api
   │ → pending_brief.json │
   └──────────┬───────────┘
              ▼
   ┌──────────────────────┐
   │ Claude scores +      │  reads config/feedback.md
   │ summarizes →         │  writes brief.md + brief.json
   │ brief.md, brief.json │
   └──────────┬───────────┘
              ▼
   ┌──────────────────────┐
   │ publish_brief.py     │  HTML → Excel → Sheets → Gmail
   └──────────┬───────────┘
              ▼
   ┌──────────────────────┐
   │ git commit & push    │  brief committed back to repo
   └──────────────────────┘
```

---

## One-time setup

### 1. Get a YouTube Data API key (free)

1. Go to [Google Cloud Console](https://console.cloud.google.com/).
2. Create a project (or pick one).
3. APIs & Services → Library → enable **YouTube Data API v3**.
4. APIs & Services → Credentials → Create credentials → API key.
5. Copy the key.

Free tier is 10,000 units/day. A weekly run uses ~200 units. Plenty.

### 2. Set up Google Sheets (optional but recommended)

1. Create a new Google Sheet. Name it whatever — `YouTube Scout` works.
   You do **not** need to create the `Research Briefs` tab; the script
   will create it on first run.
2. Note the **Spreadsheet ID** from the URL (between `/d/` and `/edit`).
3. In Google Cloud Console → APIs & Services → Library → enable **Google Sheets API**.
4. APIs & Services → Credentials → Create credentials → **Service account**.
   Name it `youtube-scout`. Skip the optional steps.
5. Click the new service account → Keys → Add Key → JSON. A JSON file
   downloads.
6. Open the JSON, copy the `client_email` value (looks like
   `youtube-scout@your-project.iam.gserviceaccount.com`).
7. Open your Google Sheet → Share → paste that email, give **Editor**
   access, uncheck "Notify people", click Share.

### 3. Set up Gmail SMTP

1. Enable 2-step verification on your Google account (required).
2. Go to <https://myaccount.google.com/apppasswords>.
3. Create an app password named `youtube-scout`. Copy the 16-char code.

### 4. Configure secrets

Copy `.env.example` to `.env` and fill in your values. For Claude Code
on the Web, set these as environment variables in the environment
settings instead of using a local `.env`.

For `GOOGLE_SERVICE_ACCOUNT_JSON`: take the entire JSON file from step
2.5 above and paste it as a single-line string. Or put the JSON file at
`./service-account.json` (gitignored).

### 5. Tune the beat

Edit `config/config.yaml`:

- `keywords` — what the scout searches for. Default seed: Claude,
  Anthropic, ChatGPT, Codex, OpenAI agents, AI product engineering.
- `lookback_days` — `7` for weekly. Bump higher for the first run.
- `priority_channels` — channel IDs (start with `UC`) to always pull
  from regardless of keyword matches.

Edit `config/feedback.md` Standing Instructions if you want a different
default scoring lens.

### 6. First run (manual)

```bash
pip install -r requirements.txt
python scripts/fetch_videos.py
```

Inspect `reports/<today>/pending_brief.json`. Looks reasonable? Then in
Claude Code:

```
/scout-run
```

That triggers the full run end to end. Check the committed `brief.md`
and the Gmail you receive.

### 7. Schedule it

**Option A: Claude Code on the Web (recommended)**

1. Push this repo to GitHub.
2. Open Claude Code on the Web → connect the repo.
3. Set environment variables (the same ones from `.env.example`).
4. Create a scheduled trigger: **Weekly, Sunday 9 AM**, prompt:
   ```
   /scout-run
   ```
   Or the longer form:
   ```
   Read WEEKLY_RUN.md and execute it end to end. Commit and push when done.
   ```

Docs: <https://code.claude.com/docs/en/claude-code-on-the-web>

**Option B: Windows Task Scheduler (local fallback)**

If you also want a local trigger, create a scheduled task that runs:

```
claude -p "Read WEEKLY_RUN.md and execute it end to end. Commit and push when done."
```

from the repo directory. Requires Claude Code CLI installed and
authenticated on the Windows machine.

---

## The feedback loop

This is the part that makes the scout actually improve.

`config/feedback.md` has three sections:

- **Standing instructions** — persistent rules (e.g. "I'm aiming for a
  Chief AI Officer role, score higher: production patterns, agent eval,
  governance"). Claude applies these every run.
- **This week's notes** — drop quick reactions here between runs:
  > "video #3 was scored 8 but was a sales pitch, score things like that as 3"
  > "more videos from Anthropic's official channel, please"

  Claude reads them at the start of the next run, applies them, then
  automatically moves them into History.
- **History** — append-only log of applied feedback with run dates.

You can edit `feedback.md` in any editor — locally in your Windows repo
checkout, in the GitHub web UI, or from your phone via the GitHub app.

---

## Files in this repo

```
WEEKLY_RUN.md            playbook Claude executes every scheduled run
README.md                this file
requirements.txt         Python deps
.env.example             secret template
.claude/
  settings.json          permissions allowlist (no prompts during scheduled runs)
  commands/scout-run.md  the /scout-run slash command
config/
  config.yaml            keywords, lookback, limits
  feedback.md            your steering inputs to the scout
scripts/
  fetch_videos.py        YouTube search + transcripts (deterministic)
  publish_brief.py       HTML render + Excel + Sheets + Gmail
reports/<YYYY-MM-DD>/    one folder per run, committed back to repo
  pending_brief.json     raw input for Claude
  brief.json             structured output Claude writes
  brief.md               human-readable brief Claude writes
  brief.html             rendered for email + browser
briefs_index.xlsx        local Excel index of every brief
history.json             dedupe across runs (committed to repo)
```

---

## Cost

- YouTube Data API: free tier, ~200 units per weekly run vs 10,000/day quota.
- Google Sheets API: free.
- Gmail SMTP: free.
- Claude Code: your existing subscription.
- youtube-transcript-api: free.

Total: **$0/month** on top of your Claude subscription.

---

## Troubleshooting

**`YOUTUBE_API_KEY not set`** — set the env var or fill `.env`.

**Quota exceeded (403)** — wait a day, or request a quota bump in
Google Cloud Console.

**Transcript fetch returns mostly `no_transcript`** — the video doesn't
have captions enabled. Claude will fall back to title + description and
mark these clearly. If a channel is consistently transcript-less, drop
it from your beat.

**Sheets append fails** — confirm the service account email has Editor
access to your sheet. Check `GOOGLE_SHEETS_SPREADSHEET_ID` matches the
URL.

**Gmail SMTP auth fails** — you need an app password, not your normal
Google password. 2FA must be on first.

**Brief is shallow / generic** — tune `config/feedback.md`. The scout
gets better when you tell it what made the last brief useful or
useless.
