#!/usr/bin/env python3
"""Fetch public follower counts for the current seed competitors."""
import concurrent.futures
import datetime as dt
import base64
import gzip
import json
import os
from pathlib import Path
import time

import requests

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "config" / "followers.json"
KEY_FILE = Path("/Users/ann/viral-tiktok-skills/.env")
EXCLUDED = {row["handle"] for row in json.loads((ROOT / "config" / "excluded_competitors.json").read_text())["accounts"]}
core_handles = {path.stem for path in (ROOT / "data").glob("*.json") if path.stem not in EXCLUDED}
if not core_handles:
    parts = sorted((ROOT / "data").glob("seed.part*.b64"))
    if parts:
        core_handles = {row["handle"] for row in json.loads(gzip.decompress(base64.b64decode(
            "".join(path.read_text() for path in parts))))}
HANDLES = sorted(core_handles | {row["handle"] for row in
                                 json.loads((ROOT / "config" / "other_accounts.json").read_text())["accounts"]})


def api_key():
    if os.getenv("SCRAPE_CREATORS_API_KEY"):
        return os.environ["SCRAPE_CREATORS_API_KEY"]
    for line in KEY_FILE.read_text().splitlines():
        if line.split("=", 1)[0].strip() == "SCRAPE_CREATORS_API_KEY":
            return line.split("=", 1)[1].strip().strip("\"'")
    raise RuntimeError("Missing ScrapeCreators key")


def fetch(handle, key):
    for attempt in range(3):
        try:
            response = requests.get(
                "https://api.scrapecreators.com/v1/instagram/profile",
                params={"handle": handle, "trim": "true", "cache_max_age": "1d"},
                headers={"x-api-key": key}, timeout=60,
            )
            response.raise_for_status()
            payload = response.json()
            if not payload.get("success"):
                raise RuntimeError(str(payload.get("message") or payload.get("error")))
            count = ((payload.get("data") or {}).get("user") or {}).get("edge_followed_by", {}).get("count")
            if type(count) is not int or count < 0:
                raise RuntimeError("Follower count missing")
            return handle, {"count": count, "updated_at": dt.datetime.now(dt.timezone.utc).isoformat()}
        except Exception as exc:
            if attempt == 2:
                return handle, {"count": None, "error": f"{type(exc).__name__}: {str(exc)[:150]}"}
            time.sleep(2 ** attempt)


def main():
    previous = json.loads(OUTPUT.read_text()) if OUTPUT.exists() else {}
    result = {handle: previous.get(handle, {}) for handle in HANDLES}
    key = api_key()
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        for handle, data in pool.map(lambda h: fetch(h, key), HANDLES):
            result[handle] = data
            OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
            print(handle, data.get("count"), data.get("error", ""), flush=True)


if __name__ == "__main__":
    main()
