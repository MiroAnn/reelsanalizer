#!/usr/bin/env python3
import json
import base64
import gzip
from pathlib import Path
import sys

source, data_dir, target = map(Path, sys.argv[1:])
exclusions = data_dir.parent / "config" / "excluded_competitors.json"
excluded_handles = ({row["handle"] for row in json.loads(exclusions.read_text())["accounts"]}
                    if exclusions.exists() else set())
sources = {path.name[:-5]: path for path in data_dir.glob("*.json")}
for path in data_dir.glob("*.json.gz.b64"):
    sources.setdefault(path.name[:-12], path)
if sources:
    accounts = []
    for path in sorted(sources.values()):
        if path.name.split(".json", 1)[0] in excluded_handles:
            continue
        if path.name.endswith(".json.gz.b64"):
            data = json.loads(gzip.decompress(base64.b64decode(path.read_text())))
        else:
            data = json.loads(path.read_text())
        rows = []
        for row in data.get("reels", []):
            rows.append({key: row.get(key) for key in
                         ("id", "account", "date", "url", "views", "likes", "comments", "caption")})
        accounts.append({"handle": data["handle"], "reels": rows})
    payload = json.dumps(accounts, ensure_ascii=False, separators=(",", ":")).encode()
    packed = base64.b64encode(gzip.compress(payload, compresslevel=9)).decode()
else:
    parts = sorted(data_dir.glob("seed.part*.b64"))
    if not parts:
        raise RuntimeError("No data files found")
    packed = "".join(path.read_text() for path in parts)
    payload = gzip.decompress(base64.b64decode(packed))
    accounts = json.loads(payload)
    accounts = [account for account in accounts if account["handle"] not in excluded_handles]
    if excluded_handles:
        payload = json.dumps(accounts, ensure_ascii=False, separators=(",", ":")).encode()
        packed = base64.b64encode(gzip.compress(payload, compresslevel=9)).decode()
body = source.read_text()
assert body.count("__SEED_DATA__") == 1
body = body.replace("__SEED_DATA__", json.dumps(packed))
target.write_text(body)
print(f"Embedded {len(accounts)} accounts and {sum(len(x['reels']) for x in accounts)} reels ({len(payload)} -> {len(packed)} bytes)")
