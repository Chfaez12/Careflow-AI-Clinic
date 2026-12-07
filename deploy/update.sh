#!/usr/bin/env bash
# Pull the latest code on the server and rebuild/restart the containers.
set -euo pipefail
cd "$(dirname "$0")/.."
git pull --ff-only
sudo docker compose up -d --build
sudo docker compose ps
