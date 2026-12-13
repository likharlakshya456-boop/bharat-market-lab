#!/bin/bash
# Make Bharat Market Lab stay live on this Mac: server + Cloudflare tunnel + no sleep,
# all as LaunchAgents (start at login, restart on crash).
set -e
REPO="/Users/lakshyalikhar/Downloads/bharat-market-lab-repo"
PY="/Users/lakshyalikhar/Downloads/bharat-market-lab-main/.venv/bin/python"
LA="$HOME/Library/LaunchAgents"
mkdir -p "$LA" "$REPO/data"

plist() { # label, args...
  local label="$1"; shift
  local out="$LA/$label.plist"
  {
    echo '<?xml version="1.0" encoding="UTF-8"?>'
    echo '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">'
    echo '<plist version="1.0"><dict>'
    echo "<key>Label</key><string>$label</string>"
    echo '<key>ProgramArguments</key><array>'
    for a in "$@"; do echo "<string>$a</string>"; done
    echo '</array>'
    echo "<key>WorkingDirectory</key><string>$REPO</string>"
    echo '<key>RunAtLoad</key><true/>'
    echo '<key>KeepAlive</key><true/>'
    echo "<key>StandardOutPath</key><string>$REPO/data/${label##*.}.out.log</string>"
    echo "<key>StandardErrorPath</key><string>$REPO/data/${label##*.}.err.log</string>"
    echo '</dict></plist>'
  } > "$out"
  launchctl unload "$out" 2>/dev/null || true
  launchctl load "$out"
  echo "loaded $label"
}

# 1) app server
plist com.bharatmarketlab.server "$PY" "$REPO/app.py"
# 2) public tunnel
plist com.bharatmarketlab.tunnel /opt/homebrew/bin/cloudflared tunnel --url http://localhost:8810 --no-autoupdate
# 3) keep the Mac awake while plugged in
plist com.bharatmarketlab.awake /usr/bin/caffeinate -s

sleep 10
echo "--- tunnel URL ---"
grep -h -o "https://[a-z0-9-]*\.trycloudflare\.com" "$REPO/data/tunnel.out.log" "$REPO/data/tunnel.err.log" 2>/dev/null | tail -1
echo "--- server ---"
curl -s -m 5 -o /dev/null -w "local HTTP %{http_code}\n" http://localhost:8810/api/status || echo "server warming up"
