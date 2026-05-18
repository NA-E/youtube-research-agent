"""Fetch fresh YouTube videos + transcripts for the weekly scout run.

Reads config/config.yaml + history.json, queries YouTube Data API v3,
fetches transcripts via youtube-transcript-api, writes pending_brief.json
into reports/YYYY-MM-DD/ for Claude to summarize next.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml
from dotenv import load_dotenv
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import (
    NoTranscriptFound,
    TranscriptsDisabled,
    VideoUnavailable,
)


ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "config.yaml"
HISTORY_PATH = ROOT / "history.json"
REPORTS_DIR = ROOT / "reports"


def load_config() -> dict:
    with CONFIG_PATH.open() as f:
        return yaml.safe_load(f)


def load_history() -> dict:
    if HISTORY_PATH.exists():
        return json.loads(HISTORY_PATH.read_text())
    return {"seen_video_ids": []}


def save_history(history: dict) -> None:
    HISTORY_PATH.write_text(json.dumps(history, indent=2) + "\n")


def iso_duration_to_seconds(iso: str) -> int:
    # PT#H#M#S
    m = re.fullmatch(
        r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or ""
    )
    if not m:
        return 0
    h, mn, s = (int(x) if x else 0 for x in m.groups())
    return h * 3600 + mn * 60 + s


def search_keyword(youtube, keyword: str, published_after: str, max_results: int) -> list[dict]:
    try:
        resp = youtube.search().list(
            q=keyword,
            part="snippet",
            type="video",
            order="date",
            publishedAfter=published_after,
            maxResults=max_results,
            relevanceLanguage="en",
        ).execute()
    except HttpError as e:
        print(f"[warn] search failed for '{keyword}': {e}", file=sys.stderr)
        return []

    return [
        {
            "video_id": item["id"]["videoId"],
            "title": item["snippet"]["title"],
            "channel": item["snippet"]["channelTitle"],
            "channel_id": item["snippet"]["channelId"],
            "published_at": item["snippet"]["publishedAt"],
            "description": item["snippet"].get("description", ""),
            "source_keyword": keyword,
        }
        for item in resp.get("items", [])
    ]


def fetch_channel_uploads(youtube, channel_id: str, published_after: str, max_results: int) -> list[dict]:
    try:
        resp = youtube.search().list(
            channelId=channel_id,
            part="snippet",
            type="video",
            order="date",
            publishedAfter=published_after,
            maxResults=max_results,
        ).execute()
    except HttpError as e:
        print(f"[warn] channel fetch failed for {channel_id}: {e}", file=sys.stderr)
        return []

    return [
        {
            "video_id": item["id"]["videoId"],
            "title": item["snippet"]["title"],
            "channel": item["snippet"]["channelTitle"],
            "channel_id": item["snippet"]["channelId"],
            "published_at": item["snippet"]["publishedAt"],
            "description": item["snippet"].get("description", ""),
            "source_keyword": f"channel:{item['snippet']['channelTitle']}",
        }
        for item in resp.get("items", [])
    ]


def enrich_with_stats(youtube, videos: list[dict]) -> list[dict]:
    if not videos:
        return videos
    ids = [v["video_id"] for v in videos]
    enriched: dict[str, dict] = {}
    # videos.list supports up to 50 IDs per request.
    for i in range(0, len(ids), 50):
        batch = ids[i : i + 50]
        try:
            resp = youtube.videos().list(
                id=",".join(batch),
                part="contentDetails,statistics",
            ).execute()
        except HttpError as e:
            print(f"[warn] videos.list failed: {e}", file=sys.stderr)
            continue
        for item in resp.get("items", []):
            enriched[item["id"]] = {
                "duration_seconds": iso_duration_to_seconds(
                    item.get("contentDetails", {}).get("duration", "")
                ),
                "views": int(item.get("statistics", {}).get("viewCount", 0)),
                "likes": int(item.get("statistics", {}).get("likeCount", 0)),
            }
    for v in videos:
        stats = enriched.get(v["video_id"], {})
        v.update(stats)
    return videos


def fetch_transcript(video_id: str, char_limit: int) -> tuple[str | None, str]:
    try:
        chunks = YouTubeTranscriptApi.get_transcript(video_id, languages=["en", "en-US", "en-GB"])
    except (TranscriptsDisabled, NoTranscriptFound):
        return None, "no_transcript"
    except VideoUnavailable:
        return None, "unavailable"
    except Exception as e:
        return None, f"error:{type(e).__name__}"

    text = " ".join(c["text"].replace("\n", " ") for c in chunks)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > char_limit:
        text = text[:char_limit] + " …[truncated]"
    return text, "ok"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true",
                        help="Print what would be fetched, do not write outputs.")
    parser.add_argument("--lookback-days", type=int,
                        help="Override config lookback_days.")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    api_key = os.environ.get("YOUTUBE_API_KEY")
    if not api_key:
        print("error: YOUTUBE_API_KEY not set", file=sys.stderr)
        return 1

    config = load_config()
    history = load_history()
    seen = set(history.get("seen_video_ids", []))

    lookback = args.lookback_days or config.get("lookback_days", 7)
    published_after = (
        datetime.now(timezone.utc) - timedelta(days=lookback)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")

    youtube = build("youtube", "v3", developerKey=api_key, cache_discovery=False)

    print(f"[info] searching since {published_after} ({lookback}d lookback)")
    print(f"[info] {len(config.get('keywords', []))} keywords, "
          f"{len(config.get('priority_channels', []))} priority channels")

    collected: dict[str, dict] = {}
    per_keyword = config.get("max_videos_per_keyword", 8)

    for kw in config.get("keywords", []):
        results = search_keyword(youtube, kw, published_after, per_keyword)
        print(f"  '{kw}': {len(results)} results")
        for v in results:
            collected.setdefault(v["video_id"], v)

    for ch_id in config.get("priority_channels", []) or []:
        results = fetch_channel_uploads(youtube, ch_id, published_after, per_keyword)
        print(f"  channel {ch_id}: {len(results)} results")
        for v in results:
            collected.setdefault(v["video_id"], v)

    candidates = [v for vid, v in collected.items() if vid not in seen]
    print(f"[info] {len(collected)} unique pre-dedupe, {len(candidates)} new after history filter")

    candidates = enrich_with_stats(youtube, candidates)

    min_dur = config.get("min_duration_seconds", 180)
    filtered = [v for v in candidates if v.get("duration_seconds", 0) >= min_dur]
    print(f"[info] {len(filtered)} after min-duration filter ({min_dur}s)")

    filtered.sort(key=lambda v: v.get("views", 0), reverse=True)
    cap = config.get("max_total_videos", 30)
    filtered = filtered[:cap]
    print(f"[info] capped to {len(filtered)} videos")

    char_limit = config.get("transcript_char_limit", 6000)
    for v in filtered:
        text, status = fetch_transcript(v["video_id"], char_limit)
        v["transcript"] = text
        v["transcript_status"] = status
        v["url"] = f"https://www.youtube.com/watch?v={v['video_id']}"

    with_transcript = sum(1 for v in filtered if v["transcript"])
    print(f"[info] transcripts: {with_transcript}/{len(filtered)} fetched")

    run_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    run_dir = REPORTS_DIR / run_date
    run_dir.mkdir(parents=True, exist_ok=True)

    payload = {
        "run_date": run_date,
        "lookback_days": lookback,
        "published_after": published_after,
        "videos": filtered,
        "stats": {
            "total_collected": len(collected),
            "after_history_filter": len(candidates),
            "after_duration_filter": len(filtered),
            "with_transcript": with_transcript,
        },
    }

    if args.dry_run:
        print(json.dumps(payload, indent=2)[:2000])
        return 0

    out_path = run_dir / "pending_brief.json"
    out_path.write_text(json.dumps(payload, indent=2) + "\n")
    print(f"[done] wrote {out_path}")

    history["seen_video_ids"] = sorted(seen | {v["video_id"] for v in filtered})
    history["last_run"] = run_date
    save_history(history)
    print(f"[done] history now tracks {len(history['seen_video_ids'])} videos")
    return 0


if __name__ == "__main__":
    sys.exit(main())
