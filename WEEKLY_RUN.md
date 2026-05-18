# Weekly Scout Run — Playbook

This file is the canonical instruction set for the YouTube Research Scout.
A scheduled trigger fires a Claude Code session with the prompt:

> Read WEEKLY_RUN.md and execute it end to end. Commit and push when done.

Follow these steps exactly. Do not skip steps. Do not ask the user
questions — this runs unattended.

---

## 1. Pull fresh and check state

```
git pull --rebase
ls reports/
```

If a `reports/<today>/` directory already exists with `brief.md` and
`brief.json`, the run already completed today — stop and report.

## 2. Fetch videos and transcripts

```
pip install -q -r requirements.txt
python scripts/fetch_videos.py
```

This writes `reports/<today>/pending_brief.json` and updates
`history.json`. If it fails, the most common cause is `YOUTUBE_API_KEY`
missing or quota exhausted — surface the error and stop.

## 3. Read context

In order:

1. `config/feedback.md` — both the "Standing instructions" and "This week's notes" sections.
2. `reports/<today>/pending_brief.json` — the videos to evaluate.
3. The previous run's `brief.md` (most recent `reports/*/brief.md` before today) for continuity — note what was covered so you can flag "what changed".

## 4. Score and summarize

For each video in `pending_brief.json`:

- Skip the video entirely if `transcript_status != "ok"` AND title +
  description alone don't give you enough to write a real takeaway —
  do NOT invent content. Move it to `skipped` with a one-line reason.
- Otherwise score it 1–10 on signal for an AI product engineer
  trending toward Chief AI Officer (see standing instructions in
  feedback.md). Apply the user's feedback faithfully.
- Drop anything scoring ≤4 from the final brief.
- Rank the survivors by signal_score descending.

## 5. Write the brief

Write two files in `reports/<today>/`:

### `brief.json` (machine-readable)

```json
{
  "run_date": "YYYY-MM-DD",
  "videos": [
    {
      "rank": 1,
      "title": "...",
      "channel": "...",
      "url": "https://www.youtube.com/watch?v=...",
      "source_keyword": "...",
      "signal_score": 9,
      "what_changed": "One sentence: what's new since the last brief.",
      "key_takeaways": ["...", "...", "..."],
      "why_it_matters": "Two or three sentences tying it to the user's CAIO trajectory.",
      "follow_ups": ["Concrete next action or thing to investigate."]
    }
  ],
  "skipped": [
    {"title": "...", "url": "...", "reason": "no transcript, title generic"}
  ],
  "total_evaluated": 18,
  "feedback_applied": "Brief summary of how this week's notes shaped scoring."
}
```

### `brief.md` (human-readable)

Use this structure:

```markdown
# YouTube Scout Brief — <run_date>

**Evaluated:** N videos | **Surfaced:** M | **Skipped:** K

## What changed this week
2–4 sentence overall trend across the videos.

## Top picks

### 1. <Title> — <Channel> · score N/10
[link](url) · source: `<keyword>`

**What changed:** ...

**Key takeaways**
- ...
- ...

**Why it matters:** ...

**Follow-ups**
- ...

### 2. ...

## Skipped (for transparency)
- Title — reason
```

## 6. Apply and archive feedback

Read `config/feedback.md`. If the "This week's notes" section has any
content beyond `(empty)`:

1. Note what you applied in `brief.json` under `feedback_applied`.
2. Edit `config/feedback.md`: move the notes from "This week's notes"
   into "History" under a `### <run_date>` subheading. Reset
   "This week's notes" back to `(empty)`.

## 7. Publish

```
python scripts/publish_brief.py
```

This renders HTML, updates `briefs_index.xlsx`, appends to Google
Sheets, and emails the brief. Sheets/email steps skip silently if
credentials aren't configured — that's fine for a dry first run.

## 8. Commit and push

```
git add -A
git commit -m "weekly scout brief — <run_date>"
git push -u origin <current-branch>
```

Use the actual branch name from `git branch --show-current`.

## 9. Final report

Reply with:
- Number of videos evaluated / surfaced / skipped.
- Top 3 titles and scores.
- Anything anomalous (API errors, low transcript yield, feedback applied).
- Link to the committed `brief.md` path.

Done.
