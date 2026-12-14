#!/bin/bash
# Bharat Market Lab — set up a permanent Cloudflare named tunnel.
#
# Prerequisites (you do these once):
#   1. Register your domain (e.g. indianmarketlive.com) at any registrar.
#   2. Add the domain as a zone in Cloudflare (free plan).
#   3. Run: cloudflared tunnel login   (approve in browser → creates ~/.cloudflared/cert.pem)
#
# This script then:
#   a. Creates a named tunnel "bharat-market-lab"
#   b. Routes DNS: <domain> -> tunnel
#   c. Writes the domain to data/tunnel-domain.txt
#   d. Prints the LaunchAgent switch commands
#
# Usage: bash ops/setup_named_tunnel.sh indianmarketlive.com
set -euo pipefail

REPO="/Users/lakshyalikhar/Downloads/bharat-market-lab-repo"
DOMAIN="${1:-}"
if [ -z "$DOMAIN" ]; then
  echo "Usage: $0 <your-domain.com>"
  echo "Example: $0 indianmarketlive.com"
  exit 1
fi

if [ ! -f ~/.cloudflared/cert.pem ]; then
  echo "ERROR: ~/.cloudflared/cert.pem not found."
  echo "Run 'cloudflared tunnel login' first and approve in your browser."
  exit 1
fi

CERT_EXISTS=1
if ! /opt/homebrew/bin/cloudflared tunnel list 2>/dev/null | grep -q bharat-market-lab; then
  echo "Creating named tunnel 'bharat-market-lab'..."
  /opt/homebrew/bin/cloudflared tunnel create bharat-market-lab
else
  echo "Tunnel 'bharat-market-lab' already exists."
fi

echo "Routing DNS $DOMAIN -> tunnel bharat-market-lab..."
/opt/homebrew/bin/cloudflared tunnel route dns bharat-market-lab "$DOMAIN"

echo "$DOMAIN" > "$REPO/data/tunnel-domain.txt"
echo ""
echo "============================================================"
echo "NAMED TUNNEL READY — switch the LaunchAgent now:"
echo ""
echo "  launchctl bootout gui/\$(id -u)/com.bharatmarketlab.tunnel"
echo "  cp ~/Library/LaunchAgents/com.bharatmarketlab.tunnel.plist \\"
echo "     ~/Library/LaunchAgents/com.bharatmarketlab.tunnel.plist.quick.bak"
echo "  cp $REPO/ops/com.bharatmarketlab.tunnel.named.plist \\"
echo "     ~/Library/LaunchAgents/com.bharatmarketlab.tunnel.plist"
echo "  launchctl bootstrap gui/\$(id -u) ~/Library/LaunchAgents/com.bharatmarketlab.tunnel.plist"
echo ""
echo "Then the watchdog will health-check https://$DOMAIN/ every 60s."
echo "============================================================"
