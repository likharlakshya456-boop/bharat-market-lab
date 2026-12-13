#!/bin/bash
# Stop and remove the auto-trader LaunchAgent.
set -e
PLIST="$HOME/Library/LaunchAgents/com.bharatmarketlab.autotrader.plist"
launchctl unload "$PLIST" 2>/dev/null || true
rm -f "$PLIST"
echo "Auto-trader stopped and removed."
