#!/usr/bin/env bash
# Pull the latest code on the EC2 instance and restart everything.
set -euo pipefail
APP_DIR="/home/ubuntu/careflow"
UV="$HOME/.local/bin/uv"
cd "$APP_DIR" && git pull --ff-only
(cd backend && "$UV" sync --locked --no-dev)
(cd voice-agent && "$UV" sync --locked)
(cd doctor-prescription && "$UV" sync --locked)
sudo systemctl restart careflow-api careflow-voice-agent careflow-scribe-agent
sudo systemctl --no-pager --lines=5 status careflow-api
