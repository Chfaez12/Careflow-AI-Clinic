#!/usr/bin/env bash
# Set up CareFlow on ONE Ubuntu 24.04 EC2 instance with ONE free host name
# (for example careflow.duckdns.org): web app at /, API at /backend.
# Usage, from ~/careflow on the instance:
#   bash deploy/setup-single-host.sh careflow.duckdns.org you@example.com
set -euo pipefail

HOST="${1:?Give the host name, e.g. careflow.duckdns.org}"
EMAIL="${2:?Give an email for Let's Encrypt notices}"
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$APP_DIR"

for env_file in backend/.env voice-agent/.env.local doctor-prescription/.env.local; do
  [ -f "$env_file" ] || { echo "Missing $env_file -- create it first (see deploy/README.md)."; exit 1; }
done

sudo apt-get update
sudo apt-get install -y docker.io docker-compose-v2 nginx certbot python3-certbot-nginx
sudo systemctl enable --now docker

# Nginx + free HTTPS certificate
sudo sed "s/careflow.duckdns.org/$HOST/" deploy/nginx/careflow-single-host.conf | sudo tee /etc/nginx/sites-available/careflow >/dev/null
sudo ln -sf /etc/nginx/sites-available/careflow /etc/nginx/sites-enabled/careflow
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx
sudo certbot --nginx -d "$HOST" -m "$EMAIL" --agree-tos --non-interactive --redirect

# Build and start everything (restarts automatically after a reboot)
echo "API_PUBLIC_URL=https://$HOST/backend" > .env
echo "API_ROOT_PATH=/backend" >> .env
sudo docker compose up -d --build

echo
echo "Done. Open https://$HOST  (health check: https://$HOST/backend/health)"
echo "Status: sudo docker compose ps     Logs: sudo docker compose logs -f backend"
