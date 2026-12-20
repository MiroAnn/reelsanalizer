#!/usr/bin/env python3
"""Incrementally refresh the separate cross-niche inspiration accounts."""
import base64
import concurrent.futures
import gzip
import json
from pathlib import Path

import fetch_all

ROOT = Path(__file__).resolve().parents[1]
fetch_all.OUT = ROOT / "data" / "other"
fetch_all.OUT.mkdir(exist_ok=True)
parts = sorted((ROOT / "data").glob("other.part*.b64"))
fetch_all.PACKED_ARCHIVE = (
    {row["handle"]: row for row in json.loads(gzip.decompress(base64.b64decode(
        "".join(path.read_text() for path in parts))))} if parts else {})
handles = [row["handle"] for row in json.loads((ROOT / "config" / "other_accounts.json").read_text())["accounts"]]


def main():
    key = fetch_all.api_key()
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {pool.submit(fetch_all.fetch, handle, key): handle for handle in handles}
        for job in concurrent.futures.as_completed(jobs):
            result = job.result()
            print(result["handle"], "reels", len(result["reels"]),
                  "complete", result["complete"], "error", result["error"], flush=True)


if __name__ == "__main__":
    main()
