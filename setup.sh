#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if ! command -v docker >/dev/null || ! docker compose version >/dev/null 2>&1; then
  apt-get update && apt-get install -y docker.io docker-compose-v2
fi
if [ ! -f .env ]; then
  cp .env.example .env
  PASS=$(openssl rand -base64 18)
  sed -i "s|^GRAFANA_ADMIN_PASSWORD=.*|GRAFANA_ADMIN_PASSWORD=$PASS|" .env
  chmod 600 .env
  echo "Grafana password written to .env"
fi
REGION=$(grep ^AWS_REGION= .env | cut -d= -f2)
sed -i "s/region: .*/region: $REGION/" prometheus/prometheus.yml
docker compose up -d --build
sleep 20
docker compose ps
docker compose logs --tail=5 log-collector
