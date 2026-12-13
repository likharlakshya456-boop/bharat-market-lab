#!/bin/bash
# Install the Bharat Market Lab auto-trader as a macOS LaunchAgent.
# It starts at login, restarts if it dies, and trades paper only during NSE hours.
set -e
REPO="/Users/lakshyalikhar/Downloads/bharat-market-lab-repo"
PY="/Users/lakshyalikhar/Downloads/bharat-market-lab-main/.venv/bin/python"
PLIST="$HOME/Library/LaunchAgents/com.bharatmarketlab.autotrader.plist"
LOG="$REPO/data"

mkdir -p "$HOME/Library/LaunchAgents" "$LOG"

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.bharatmarketlab.autotrader</string>
  <key>ProgramArguments</key>
  <array>
    <string>$PY</string>
    <string>$REPO/auto_trader.py</string>
    <string>--loop</string>
    <string>--interval</string>
    <string>120</string>
  </array>
  <key>WorkingDirectory</key><string>$REPO</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$LOG/auto_trader_stdout.log</string>
  <key>StandardErrorPath</key><string>$LOG/auto_trader_stderr.log</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key><string>/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin</string>
  </dict>
</dict>
</plist>
EOF

launchctl unload "$PLIST" 2>/dev/null || true
launchctl load "$PLIST"
echo "Installed and started: $PLIST"
echo "Logs: $LOG/auto_trader.log"
