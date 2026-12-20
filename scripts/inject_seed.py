#!/usr/bin/env python3
import json
from pathlib import Path
import sys

source, data_dir, target = map(Path, sys.argv[1:])
accounts = []
for path in sorted(data_dir.glob("*.json")):
    data = json.loads(path.read_text())
    rows = []
    for row in data.get("reels", []):
        rows.append({key: row.get(key) for key in
                     ("id", "account", "date", "url", "views", "likes", "comments", "caption")})
    accounts.append({"handle": data["handle"], "reels": rows})
body = source.read_text()
assert body.count("__SEED_DATA__") == 1
body = body.replace("__SEED_DATA__", json.dumps(accounts, ensure_ascii=False, separators=(",", ":")))
target.write_text(body)
print(f"Embedded {len(accounts)} accounts and {sum(len(x['reels']) for x in accounts)} reels")
