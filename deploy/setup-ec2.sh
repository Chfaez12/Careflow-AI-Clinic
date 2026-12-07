#!/usr/bin/env bash
# One-time setup of an Ubuntu 24.04 EC2 instance for the CareFlow API and agents.
# Usage (on the instance):  bash deploy/setup-ec2.sh api.example.com you@example.com
set -euo pipefail

DOMAIN="${1:?Give the API domain, e.g. api.example.com}"
EMAIL="${2:?Give an email for Let's Encrypt notices}"
APP_DIR="/home/ubuntu/careflow"

sudo apt-get update
sudo apt-get install -y nginx certbot python3-certbot-nginx git build-essential

# uv (Python and dependency manager)
if ! command -v uv >/dev/null 2>&1 && [ ! -x "$HOME/.local/bin/uv" ]; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
UV="$HOME/.local/bin/uv"

# Dependencies
(cd "$APP_DIR/backend" && "$UV" sync --locked --no-dev)
(cd "$APP_DIR/voice-agent" && "$UV" sync --locked && "$UV" run src/agent.py download-files)
(cd "$APP_DIR/doctor-prescription" && "$UV" sync --locked && "$UV" run src/agent.py download-files)

for env_file in backend/.env voice-agent/.env doctor-prescription/.env; do
  [ -f "$APP_DIR/$env_file" ] || { echo "Missing $APP_DIR/$env_file -- create it first (see deploy/README.md)."; exit 1; }
done

# Nginx + HTTPS
sudo sed "s/api.example.com/$DOMAIN/" "$APP_DIR/deploy/nginx/careflow-api.conf" | sudo tee /etc/nginx/sites-available/careflow-api >/dev/null
sudo ln -sf /etc/nginx/sites-available/careflow-api /etc/nginx/sites-enabled/careflow-api
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d "$DOMAIN" -m "$EMAIL" --agree-tos --non-interactive --redirect

# Services
sudo cp "$APP_DIR"/deploy/systemd/careflow-*.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now careflow-api careflow-voice-agent careflow-scribe-agent

echo "Done. Check: curl -I https://$DOMAIN/health   and   sudo systemctl status careflow-api"
