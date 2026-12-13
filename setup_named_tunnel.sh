#!/bin/bash
# Point a permanent domain at Bharat Market Lab via a Cloudflare named tunnel.
# Prereqs: you own the domain AND it is added to your Cloudflare account (free plan).
# Usage: ./setup_named_tunnel.sh indianmarketlive.com
set -e
DOMAIN="${1:-indianmarketlive.com}"
REPO="/Users/lakshyalikhar/Downloads/bharat-market-lab-repo"
LA="$HOME/Library/LaunchAgents"
TUNNEL="bharat-market-lab"

command -v cloudflared >/dev/null || { echo "cloudflared not installed"; exit 1; }

echo "== 1. login (approve in the browser) =="
[ -f "$HOME/.cloudflared/cert.pem" ] || cloudflared tunnel login

echo "== 2. create tunnel ($TUNNEL) =="
if ! cloudflared tunnel list 2>/dev/null | grep -q " $TUNNEL "; then
  cloudflared tunnel create "$TUNNEL"
fi
TUNNEL_ID=$(cloudflared tunnel list | awk -v n="$TUNNEL" '$2==n{print $1}')
echo "tunnel id: $TUNNEL_ID"

echo "== 3. route DNS $DOMAIN -> tunnel =="
cloudflared tunnel route dns "$TUNNEL" "$DOMAIN" || echo "(DNS record may already exist)"

echo "== 4. config =="
mkdir -p "$HOME/.cloudflared"
cat > "$HOME/.cloudflared/config.yml" <<EOF
tunnel: $TUNNEL_ID
credentials-file: $HOME/.cloudflared/$TUNNEL_ID.json
ingress:
  - hostname: $DOMAIN
    service: http://localhost:8810
  - service: http_status:404
EOF

echo "== 5. switch the tunnel LaunchAgent to the named tunnel =="
PLIST="$LA/com.bharatmarketlab.tunnel.plist"
launchctl unload "$PLIST" 2>/dev/null || true
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.bharatmarketlab.tunnel</string>
  <key>ProgramArguments</key><array>
    <string>/opt/homebrew/bin/cloudflared</string>
    <string>tunnel</string>
    <string>--config</string>
    <string>$HOME/.cloudflared/config.yml</string>
    <string>run</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$REPO/data/tunnel.out.log</string>
  <key>StandardErrorPath</key><string>$REPO/data/tunnel.err.log</string>
</dict></plist>
EOF
launchctl load "$PLIST"

sleep 10
echo "== 6. verify =="
curl -s -m 20 -o /dev/null -w "https://$DOMAIN  HTTP %{http_code}\n" "https://$DOMAIN/" || echo "DNS may still be propagating - check again in a minute"
