#!/usr/bin/env python3
"""Enrich already scraped top Reels with covers, cover text and opening audio."""
import base64
import concurrent.futures
import datetime as dt
import gzip
import json
from pathlib import Path
import statistics
import subprocess
import tempfile
import threading
import time

import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "config" / "top_enrichment.json"
KEY_FILE = Path("/Users/ann/viral-tiktok-skills/.env")
LOCK = threading.Lock()
OCR_BINARY = ROOT / "work" / "ocr_cover"


def keys():
    values = {}
    for line in KEY_FILE.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            name, value = line.split("=", 1)
            values[name.strip()] = value.strip().strip("\"'")
    return values


def top_targets():
    targets = []
    files = sorted((ROOT / "data").glob("*.json"))
    if files:
        accounts = [json.loads(path.read_text()) for path in files]
    else:
        parts = sorted((ROOT / "data").glob("seed.part*.b64"))
        accounts = (json.loads(gzip.decompress(base64.b64decode(
            "".join(path.read_text() for path in parts)))) if parts else [])
    other_files = sorted((ROOT / "data" / "other").glob("*.json"))
    if other_files:
        accounts += [json.loads(path.read_text()) for path in other_files]
    else:
        other_parts = sorted((ROOT / "data").glob("other.part*.b64"))
        if other_parts:
            accounts += json.loads(gzip.decompress(base64.b64decode(
                "".join(path.read_text() for path in other_parts))))
    for data in accounts:
        if not isinstance(data, dict) or "reels" not in data:
            continue
        rows = sorted(data["reels"], key=lambda x: x["date"])
        for i, row in enumerate(rows):
            if row["date"] < "2026-01-01" or i < 10 or i + 10 >= len(rows) or row.get("views") is None:
                continue
            peers = [x.get("views") for x in rows[i - 10:i] + rows[i + 1:i + 11]]
            if any(x is None for x in peers):
                continue
            median = statistics.median(peers)
            if median > 0 and row["views"] >= 2 * median:
                targets.append({"id": row["id"], "url": row["url"], "account": row["account"]})
    return targets


def get_json(url, params, key):
    for attempt in range(4):
        try:
            response = requests.get(url, params=params, headers={"x-api-key": key}, timeout=45)
            if (response.status_code == 400 and "media/transcript" in url and
                    "too long for AI transcription" in response.text):
                long_params = dict(params)
                long_params["allow_long_transcription"] = "true"
                response = requests.get(url, params=long_params,
                                        headers={"x-api-key": key}, timeout=90)
            if response.status_code in (429, 500, 502, 503, 504):
                raise RuntimeError(f"HTTP {response.status_code}")
            response.raise_for_status()
            payload = response.json()
            if not payload.get("success"):
                raise RuntimeError(str(payload.get("message") or payload.get("error")))
            return payload
        except Exception:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)


def cover_text(cover_url):
    if not cover_url:
        return None
    image = requests.get(cover_url, timeout=30)
    image.raise_for_status()
    if len(image.content) > 5_000_000:
        raise RuntimeError("Cover image too large")
    with tempfile.NamedTemporaryFile(suffix=".jpg") as file:
        file.write(image.content)
        file.flush()
        result = subprocess.run([str(OCR_BINARY), file.name], capture_output=True, text=True,
                                check=True, timeout=30)
    return json.loads(result.stdout).get("text", "").strip()[:500] or None


def opening_phrase(payload):
    for transcript in payload.get("transcripts") or []:
        segments = transcript.get("transcript_with_timestamp") or []
        if segments:
            early = [x.get("text", "").strip() for x in segments if x.get("start", 999) < 7]
            phrase = " ".join(x for x in early[:3] if x).strip()
            if phrase:
                return phrase[:400]
        text = (transcript.get("text") or "").strip()
        if text:
            return text[:180]
    return None


def enrich(target, sc_key):
    result = {"url": target["url"], "checked_at": dt.datetime.now(dt.timezone.utc).isoformat(),
              "cover_url": None, "cover_text": None, "first_phrase": None}
    errors = []
    try:
        post = get_json("https://api.scrapecreators.com/v1/instagram/post",
                        {"url": target["url"], "cache_max_age": "7d"}, sc_key)
        media = (post.get("data") or {}).get("xdt_shortcode_media") or {}
        result["cover_url"] = media.get("display_url") or media.get("thumbnail_src")
    except Exception as exc:
        errors.append("cover: " + str(exc)[:120])
    try:
        transcript = get_json("https://api.scrapecreators.com/v2/instagram/media/transcript",
                              {"url": target["url"], "cache_max_age": "7d"}, sc_key)
        result["first_phrase"] = opening_phrase(transcript)
    except Exception as exc:
        errors.append("audio: " + str(exc)[:120])
    if result["cover_url"]:
        try:
            result["cover_text"] = cover_text(result["cover_url"])
        except Exception as exc:
            errors.append("ocr: " + str(exc)[:120])
    result["hook"] = result["cover_text"] or result["first_phrase"]
    result["hook_source"] = "cover" if result["cover_text"] else "audio" if result["first_phrase"] else None
    if errors:
        result["error"] = "; ".join(errors)
    return target["id"], result


def main():
    targets = top_targets()
    print(f"Top Reels: {len(targets)}", flush=True)
    if OUT.exists():
        old = json.loads(OUT.read_text())
    else:
        parts = sorted(OUT.parent.glob("top_enrichment.part*.b64"))
        old = (json.loads(gzip.decompress(base64.b64decode(
            "".join(path.read_text() for path in parts)))) if parts else {})
    pending = [x for x in targets if x["id"] not in old or old[x["id"]].get("error")]
    print(f"Pending: {len(pending)}", flush=True)
    credentials = keys()
    OCR_BINARY.parent.mkdir(exist_ok=True)
    if not OCR_BINARY.exists():
        subprocess.run(["swiftc", str(ROOT / "scripts" / "ocr_cover.swift"),
                        "-o", str(OCR_BINARY)], check=True)
    completed = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        jobs = {pool.submit(enrich, target, credentials["SCRAPE_CREATORS_API_KEY"]): target
                for target in pending}
        for job in concurrent.futures.as_completed(jobs):
            target = jobs[job]
            try:
                reel_id, item = job.result()
            except Exception as exc:
                reel_id, item = target["id"], {"url": target["url"], "error": str(exc)[:180]}
            with LOCK:
                old[reel_id] = item
                temporary = OUT.with_suffix(".tmp")
                temporary.write_text(json.dumps(old, ensure_ascii=False, separators=(",", ":")))
                temporary.replace(OUT)
                completed += 1
                if completed % 25 == 0 or completed == len(pending):
                    print(f"Completed {completed}/{len(pending)}; covers {sum(bool(x.get('cover_url')) for x in old.values())}; hooks {sum(bool(x.get('hook')) for x in old.values())}; phrases {sum(bool(x.get('first_phrase')) for x in old.values())}", flush=True)


if __name__ == "__main__":
    main()
