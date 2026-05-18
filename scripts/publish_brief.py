"""Publish a finished brief: render HTML, update Excel index, append to
Google Sheets, send Gmail.

Inputs (under reports/YYYY-MM-DD/):
  - brief.md     (human-readable markdown, written by Claude)
  - brief.json   (structured rows, written by Claude — schema below)

brief.json schema:
{
  "run_date": "YYYY-MM-DD",
  "videos": [
    {
      "rank": 1,
      "title": "...",
      "channel": "...",
      "url": "...",
      "source_keyword": "...",
      "signal_score": 1-10,
      "what_changed": "one sentence",
      "key_takeaways": ["...", "..."],
      "why_it_matters": "...",
      "follow_ups": ["..."]
    }
  ],
  "skipped_count": 0,
  "total_evaluated": 0
}
"""

from __future__ import annotations

import argparse
import json
import os
import smtplib
import sys
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

import markdown
from dotenv import load_dotenv
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font


ROOT = Path(__file__).resolve().parent.parent
REPORTS_DIR = ROOT / "reports"
EXCEL_INDEX = ROOT / "briefs_index.xlsx"


HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>YouTube Scout Brief — {run_date}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
         max-width: 820px; margin: 2rem auto; padding: 0 1.5rem; color: #1a1a1a;
         line-height: 1.55; }}
  h1 {{ border-bottom: 2px solid #e5e5e5; padding-bottom: 0.5rem; }}
  h2 {{ margin-top: 2.2rem; color: #0a4d9e; }}
  h3 {{ margin-top: 1.4rem; }}
  a {{ color: #0a4d9e; }}
  code {{ background: #f4f4f4; padding: 1px 5px; border-radius: 3px; }}
  blockquote {{ border-left: 3px solid #d0d0d0; margin-left: 0; padding-left: 1rem;
                color: #555; }}
  .meta {{ color: #666; font-size: 0.9rem; }}
  .score {{ display: inline-block; background: #0a4d9e; color: white;
            padding: 2px 8px; border-radius: 10px; font-size: 0.85rem; }}
</style>
</head>
<body>
{body}
<hr>
<p class="meta">Generated {run_date} by YouTube Research Scout.</p>
</body>
</html>
"""


def render_html(md_path: Path, run_date: str) -> str:
    text = md_path.read_text()
    body = markdown.markdown(text, extensions=["extra", "sane_lists", "toc"])
    return HTML_TEMPLATE.format(run_date=run_date, body=body)


def update_excel_index(brief: dict, html_path: Path, md_path: Path) -> None:
    headers = [
        "run_date", "rank", "title", "channel", "url",
        "source_keyword", "signal_score", "what_changed",
        "html_path", "md_path",
    ]
    if EXCEL_INDEX.exists():
        wb = load_workbook(EXCEL_INDEX)
        ws = wb.active
    else:
        wb = Workbook()
        ws = wb.active
        ws.title = "Research Briefs"
        ws.append(headers)
        for cell in ws[1]:
            cell.font = Font(bold=True)

    run_date = brief["run_date"]
    for v in brief.get("videos", []):
        ws.append([
            run_date,
            v.get("rank"),
            v.get("title"),
            v.get("channel"),
            v.get("url"),
            v.get("source_keyword"),
            v.get("signal_score"),
            v.get("what_changed"),
            str(html_path),
            str(md_path),
        ])
    wb.save(EXCEL_INDEX)
    print(f"[done] updated {EXCEL_INDEX} (+{len(brief.get('videos', []))} rows)")


def get_sheets_service():
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    json_blob = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    sa_file = ROOT / "service-account.json"
    if json_blob:
        info = json.loads(json_blob)
        creds = service_account.Credentials.from_service_account_info(
            info, scopes=["https://www.googleapis.com/auth/spreadsheets"],
        )
    elif sa_file.exists():
        creds = service_account.Credentials.from_service_account_file(
            str(sa_file), scopes=["https://www.googleapis.com/auth/spreadsheets"],
        )
    else:
        return None
    return build("sheets", "v4", credentials=creds, cache_discovery=False)


def append_to_sheets(brief: dict) -> bool:
    sheet_id = os.environ.get("GOOGLE_SHEETS_SPREADSHEET_ID", "").strip()
    if not sheet_id:
        print("[skip] GOOGLE_SHEETS_SPREADSHEET_ID not set — skipping Sheets")
        return False
    service = get_sheets_service()
    if service is None:
        print("[skip] no service account credentials — skipping Sheets")
        return False

    run_date = brief["run_date"]
    rows = [
        [
            run_date,
            v.get("rank"),
            v.get("title"),
            v.get("channel"),
            v.get("url"),
            v.get("source_keyword"),
            v.get("signal_score"),
            v.get("what_changed"),
            " | ".join(v.get("key_takeaways", [])),
            v.get("why_it_matters", ""),
            " | ".join(v.get("follow_ups", [])),
        ]
        for v in brief.get("videos", [])
    ]
    if not rows:
        return True

    # Ensure header exists on the "Research Briefs" tab.
    header = [
        "run_date", "rank", "title", "channel", "url", "source_keyword",
        "signal_score", "what_changed", "key_takeaways", "why_it_matters",
        "follow_ups",
    ]
    try:
        existing = service.spreadsheets().values().get(
            spreadsheetId=sheet_id, range="Research Briefs!A1:K1",
        ).execute()
        if not existing.get("values"):
            service.spreadsheets().values().update(
                spreadsheetId=sheet_id,
                range="Research Briefs!A1",
                valueInputOption="RAW",
                body={"values": [header]},
            ).execute()
    except Exception as e:
        print(f"[warn] header check failed (tab may not exist): {e}", file=sys.stderr)
        # Try to create the tab.
        try:
            service.spreadsheets().batchUpdate(
                spreadsheetId=sheet_id,
                body={"requests": [{"addSheet": {"properties": {"title": "Research Briefs"}}}]},
            ).execute()
            service.spreadsheets().values().update(
                spreadsheetId=sheet_id,
                range="Research Briefs!A1",
                valueInputOption="RAW",
                body={"values": [header]},
            ).execute()
        except Exception as e2:
            print(f"[warn] could not create tab: {e2}", file=sys.stderr)

    service.spreadsheets().values().append(
        spreadsheetId=sheet_id,
        range="Research Briefs!A1",
        valueInputOption="USER_ENTERED",
        insertDataOption="INSERT_ROWS",
        body={"values": rows},
    ).execute()
    print(f"[done] appended {len(rows)} rows to Google Sheets")
    return True


def send_email(html: str, brief: dict, html_path: Path) -> bool:
    user = os.environ.get("GMAIL_USER", "").strip()
    pw = os.environ.get("GMAIL_APP_PASSWORD", "").strip()
    to = os.environ.get("EMAIL_RECIPIENT", "").strip() or user
    if not (user and pw and to):
        print("[skip] Gmail creds not set — skipping email")
        return False

    n = len(brief.get("videos", []))
    top = brief.get("videos", [{}])[0] if brief.get("videos") else {}
    subject = (
        f"YouTube Scout — {brief['run_date']} — "
        f"{n} videos, top: {top.get('title', 'n/a')[:60]}"
    )

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = user
    msg["To"] = to
    plain = (
        f"Weekly scout brief: {n} videos. Top pick: {top.get('title', 'n/a')}.\n"
        f"Local HTML: {html_path}\n"
    )
    msg.attach(MIMEText(plain, "plain"))
    msg.attach(MIMEText(html, "html"))

    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
        s.login(user, pw)
        s.sendmail(user, [to], msg.as_string())
    print(f"[done] emailed brief to {to}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-date", help="YYYY-MM-DD folder under reports/. "
                        "Defaults to the most recent dated folder.")
    parser.add_argument("--skip-email", action="store_true")
    parser.add_argument("--skip-sheets", action="store_true")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")

    if args.run_date:
        run_dir = REPORTS_DIR / args.run_date
    else:
        dirs = sorted([p for p in REPORTS_DIR.glob("*") if p.is_dir()])
        if not dirs:
            print("error: no run directories under reports/", file=sys.stderr)
            return 1
        run_dir = dirs[-1]

    md_path = run_dir / "brief.md"
    json_path = run_dir / "brief.json"
    if not (md_path.exists() and json_path.exists()):
        print(f"error: brief.md and brief.json must both exist in {run_dir}",
              file=sys.stderr)
        return 1

    brief = json.loads(json_path.read_text())
    html = render_html(md_path, brief["run_date"])
    html_path = run_dir / "brief.html"
    html_path.write_text(html)
    print(f"[done] wrote {html_path}")

    update_excel_index(brief, html_path, md_path)

    if not args.skip_sheets:
        try:
            append_to_sheets(brief)
        except Exception as e:
            print(f"[warn] Sheets append failed: {e}", file=sys.stderr)

    if not args.skip_email:
        try:
            send_email(html, brief, html_path)
        except Exception as e:
            print(f"[warn] email send failed: {e}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
