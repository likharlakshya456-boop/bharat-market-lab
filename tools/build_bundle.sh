#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

echo "Syncing web/ -> publish_bundle/ ..."
rsync -av --delete \
  --exclude='_worker.js' \
  --exclude='_headers' \
  --exclude='sitemap.xml' \
  --exclude='robots.txt' \
  --exclude='paper-book.json' \
  "$ROOT/web/" "$ROOT/publish_bundle/"

echo "Refreshing publish_bundle/paper-book.json ..."
python3 - <<'PY'
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

root = Path(".")
pf = root / "data" / "paper_portfolio.json"
out = root / "publish_bundle" / "paper-book.json"
data = json.loads(pf.read_text()) if pf.exists() else {
    "initial_capital": 1000000.0,
    "cash": 1000000.0,
    "positions": [],
    "closed_trades": [],
    "agent_log": [],
}
payload = {
    "generated_at": datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%Y-%m-%d %H:%M:%S"),
    "portfolio": data,
}
out.write_text(json.dumps(payload, indent=2))
print("Wrote", out, "at", payload["generated_at"])
PY

echo "Rebuilding publish_bundle.zip ..."
rm -f "$ROOT/publish_bundle.zip"
(cd "$ROOT/publish_bundle" && zip -rq "$ROOT/publish_bundle.zip" .)
echo "Done: $ROOT/publish_bundle.zip"
