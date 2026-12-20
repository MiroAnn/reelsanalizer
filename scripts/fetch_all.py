#!/usr/bin/env python3
"""Export public Instagram Reels for the competitor radar."""
import concurrent.futures
import datetime as dt
import base64
import gzip
import json
import os
from pathlib import Path
import statistics
import time

import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data"
OUT.mkdir(exist_ok=True)
PACKED_ARCHIVE = {}
parts = sorted(OUT.glob("seed.part*.b64"))
if parts:
    packed = "".join(path.read_text() for path in parts)
    PACKED_ARCHIVE = {row["handle"]: row for row in
                      json.loads(gzip.decompress(base64.b64decode(packed)))}
SINCE = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
HANDLES = [
    "dr_ales", "pavel_chetvertakov", "dr_hrabrova", "gj.pilates", "shumilova.fit",
    "aidarbabaev", "cvforma", "dr.kirillplatonov", "rehabcentr.medsi",
    "vash_semeyniy_vrach_gomel", "yanascolio", "instories.app", "dr.abdullaev.a",
    "sergeyletunow", "vi.makarin", "dr__taanya", "drshrutik", "masha.blinova",
    "artem_botanov",
]
SHEET = ROOT / "config" / "sheet_competitors.json"
if SHEET.exists():
    sheet_handles = [row["handle"] for row in json.loads(SHEET.read_text())["accounts"]]
    HANDLES = list(dict.fromkeys(HANDLES + sheet_handles))
EXCLUDED = ROOT / "config" / "excluded_competitors.json"
if EXCLUDED.exists():
    excluded_handles = {row["handle"] for row in json.loads(EXCLUDED.read_text())["accounts"]}
    HANDLES = [handle for handle in HANDLES if handle not in excluded_handles]
KEY_FILE = Path("/Users/ann/viral-tiktok-skills/.env")


def api_key():
    if os.getenv("SCRAPE_CREATORS_API_KEY"):
        return os.environ["SCRAPE_CREATORS_API_KEY"]
    for line in KEY_FILE.read_text().splitlines():
        if line.split("=", 1)[0].strip() == "SCRAPE_CREATORS_API_KEY":
            return line.split("=", 1)[1].strip().strip("\"'")
    raise RuntimeError("Missing ScrapeCreators key")


def clean(item, handle):
    media = item.get("media") or item
    stamp = media.get("taken_at")
    if not stamp:
        return None
    caption = media.get("caption") or {}
    if isinstance(caption, dict):
        caption = caption.get("text") or ""
    versions = media.get("video_versions") or []
    return {
        "id": str(media.get("pk") or media.get("id") or ""),
        "account": handle,
        "date": dt.datetime.fromtimestamp(int(stamp), dt.timezone.utc).isoformat(),
        "url": media.get("url") or "",
        "views": media.get("play_count"),
        "likes": media.get("like_count"),
        "comments": media.get("comment_count"),
        "caption": caption,
        "duration": media.get("video_duration"),
        "video_url": versions[0].get("url") if versions else None,
    }


def fetch(handle, key):
    path = OUT / f"{handle}.json"
    if path.exists():
        previous = json.loads(path.read_text())
    else:
        archived = PACKED_ARCHIVE.get(handle)
        previous = ({"handle": handle, "complete": True, "reels": archived["reels"]}
                    if archived else {})
    refresh = bool(previous.get("complete"))
    known_ids = {x["id"] for x in previous.get("reels", [])}
    all_rows = {x["id"]: x for x in previous.get("reels", [])}
    cursor = None if refresh else previous.get("cursor")
    pages = 0 if refresh else previous.get("pages", 0)
    old_count = 0
    overlap_count = 0
    seen = set()
    error = None
    for _ in range(150):
        params = {"handle": handle}
        if cursor:
            params["max_id"] = cursor
        try:
            for attempt in range(4):
                try:
                    resp = requests.get(
                        "https://api.scrapecreators.com/v1/instagram/user/reels",
                        params=params, headers={"x-api-key": key}, timeout=90,
                    )
                    resp.raise_for_status()
                    payload = resp.json()
                    if not payload.get("success"):
                        raise RuntimeError(str(payload.get("message") or payload.get("error")))
                    break
                except Exception:
                    if attempt == 3:
                        raise
                    time.sleep(2 ** attempt)
        except Exception as exc:
            error = f"{type(exc).__name__}: {str(exc)[:180]}"
            break
        batch = [clean(item, handle) for item in payload.get("items") or []]
        batch = [row for row in batch if row and row["id"]]
        overlap_count += sum(row["id"] in known_ids for row in batch)
        for row in batch:
            all_rows[row["id"]] = row
        pages += 1
        cursor = (payload.get("paging_info") or {}).get("max_id")
        ordered = sorted(all_rows.values(), key=lambda row: row["date"], reverse=True)
        old_count = sum(row["date"] < SINCE.isoformat() for row in ordered)
        complete = bool((refresh and overlap_count >= 10) or
                        (not refresh and old_count >= 10) or
                        not (payload.get("paging_info") or {}).get("more_available") or not cursor or not batch)
        result = {"handle": handle, "complete": complete, "pages": pages,
                  "cursor": cursor, "reels": ordered, "error": None,
                  "last_checked_at": dt.datetime.now(dt.timezone.utc).isoformat()}
        path.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        if complete:
            return result
        if cursor in seen:
            error = "Repeated cursor"
            break
        seen.add(cursor)
    result = {"handle": handle, "complete": False, "pages": pages,
              "cursor": cursor, "reels": sorted(all_rows.values(), key=lambda x: x["date"], reverse=True), "error": error,
              "last_checked_at": dt.datetime.now(dt.timezone.utc).isoformat()}
    path.write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    return result


def main():
    key = api_key()
    with concurrent.futures.ThreadPoolExecutor(max_workers=7) as pool:
        jobs = {pool.submit(fetch, h, key): h for h in HANDLES}
        for job in concurrent.futures.as_completed(jobs):
            result = job.result()
            print(result["handle"], "pages", result["pages"], "reels", len(result["reels"]),
                  "2026", sum(row["date"] >= SINCE.isoformat() for row in result["reels"]),
                  "complete", result["complete"], "error", result["error"], flush=True)


if __name__ == "__main__":
    main()
