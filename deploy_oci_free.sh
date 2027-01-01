#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="/opt/astrion/app"
DATA_DIR="/opt/astrion/data"
ENV_FILE="/opt/astrion/.env"

if [[ $EUID -eq 0 ]]; then SUDO=""; else SUDO="sudo"; fi

if ! command -v docker >/dev/null 2>&1; then
  echo "Installing Docker and Compose..."
  $SUDO apt-get update
  $SUDO apt-get install -y docker.io docker-compose-v2 curl ca-certificates
  $SUDO systemctl enable --now docker
fi
if ! command -v tailscale >/dev/null 2>&1; then
  echo "Installing Tailscale..."
  curl -fsSL https://tailscale.com/install.sh | $SUDO sh
  $SUDO systemctl enable --now tailscaled
fi

$SUDO mkdir -p "$APP_DIR" "$DATA_DIR"
$SUDO cp -a "$ROOT/app.py" "$ROOT/requirements.txt" "$ROOT/Dockerfile" "$ROOT/static" "$ROOT/docker-compose.yml" "$APP_DIR/"
$SUDO chown -R 10001:10001 "$DATA_DIR"

if [[ ! -f "$ENV_FILE" ]]; then
  echo
  echo "Set up private ASTRION access and Gemini. Input is hidden for secrets."
  read -rp "ASTRION login username: " ASTRION_USERNAME
  read -rsp "ASTRION login password (min 16 chars): " ASTRION_PASSWORD; echo
  if [[ ${#ASTRION_PASSWORD} -lt 16 ]]; then echo "Password must be at least 16 characters."; exit 2; fi
  read -rsp "New Gemini API key (leave blank to configure later): " GEMINI_API_KEY; echo
  read -rsp "Optional Tavily API key (leave blank to skip): " TAVILY_API_KEY; echo
  MIGRATION_TOKEN="$(openssl rand -hex 32)"
  $SUDO install -m 600 /dev/null "$ENV_FILE"
  $SUDO tee "$ENV_FILE" >/dev/null <<EOF
ASTRION_USERNAME=${ASTRION_USERNAME}
ASTRION_PASSWORD=${ASTRION_PASSWORD}
GEMINI_API_KEY=${GEMINI_API_KEY}
GEMINI_MODEL=gemini-3.5-flash-lite
TAVILY_API_KEY=${TAVILY_API_KEY}
ASTRION_DB_PATH=/var/data/astrion.db
ASTRION_MIGRATION_TOKEN=${MIGRATION_TOKEN}
EOF
  echo "Temporary migration token (save it privately until database import): $MIGRATION_TOKEN"
else
  echo "Existing /opt/astrion/.env preserved. No secrets overwritten."
fi

cd "$APP_DIR"
$SUDO docker compose up -d --build
$SUDO docker compose ps

echo
echo "ASTRION container is running on localhost:8000."
echo "Now sign this VM into your Tailscale account:"
echo "  sudo tailscale up"
echo "Then enable private HTTPS access:"
echo "  sudo tailscale serve --bg 8000"
echo "Show your private HTTPS URL with:"
echo "  tailscale serve status"
echo
echo "Do NOT open port 8000 to the public internet. Use the Tailscale HTTPS URL on your laptop and phone."
