#!/bin/bash
# One-shot deployment of Bharat Market Lab onto a fresh Ubuntu ARM VM (Oracle Always Free).
# Run ON the VM as a sudo-capable user:  bash deploy_vm.sh
# Idempotent: safe to re-run.
set -euo pipefail

REPO_URL="${REPO_URL:-}"          # optional git remote; otherwise expects the project copied to ~/bharat-market-lab-repo
APP_DIR="$HOME/bharat-market-lab-repo"
PORT=8810

echo "== 1. system packages =="
sudo apt-get update -y
sudo apt-get install -y python3 python3-venv python3-pip git curl unzip

echo "== 2. app code =="
if [ ! -d "$APP_DIR" ]; then
  if [ -n "$REPO_URL" ]; then
    git clone "$REPO_URL" "$APP_DIR"
  else
    echo "Project folder not found at $APP_DIR and no REPO_URL set."
    echo "Copy the project there first (rsync/scp) or export REPO_URL, then re-run."
    exit 1
  fi
fi

echo "== 3. python env =="
cd "$APP_DIR"
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

echo "== 4. env file (secrets) =="
if [ ! -f "$APP_DIR/.env" ]; then
  cat > "$APP_DIR/.env" <<'EOF'
# Fill these in (never commit):
DHAN_CLIENT_ID=
DHAN_ACCESS_TOKEN=
SMTP_HOST=
SMTP_USER=
SMTP_PASS=
SMTP_PORT=587
SMTP_FROM=
ALERT_EMAIL_TO=
EOF
  echo "Created $APP_DIR/.env - fill in your credentials."
fi

echo "== 5. systemd service =="
sudo tee /etc/systemd/system/bharat-market-lab.service >/dev/null <<EOF
[Unit]
Description=Bharat Market Lab
After=network-online.target
Wants=network-online.target

[Service]
User=$USER
WorkingDirectory=$APP_DIR
Environment=HOST=127.0.0.1
Environment=PORT=$PORT
ExecStart=$APP_DIR/.venv/bin/python -u app.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now bharat-market-lab

echo "== 6. cloudflare tunnel (optional, needs token) =="
if [ -n "${CF_TUNNEL_TOKEN:-}" ]; then
  curl -L -o /tmp/cloudflared.deb https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-arm64.deb
  sudo dpkg -i /tmp/cloudflared.deb || sudo apt-get install -f -y
  sudo cloudflared service install "$CF_TUNNEL_TOKEN"
  echo "Tunnel installed - public URL is the hostname configured in Cloudflare."
else
  echo "CF_TUNNEL_TOKEN not set - skipping tunnel. Run again with it to expose publicly."
fi

echo "== 7. verify =="
sleep 8
curl -s -m 10 "http://localhost:$PORT/api/status" || { echo "not up yet - check: journalctl -u bharat-market-lab -n 50"; exit 1; }
echo
echo "DONE. Local: http://localhost:$PORT"
