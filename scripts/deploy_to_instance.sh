#!/usr/bin/env bash
# Copy this checkout into the running app on the instance and rebuild.
#
#   scripts/deploy_to_instance.sh                 # APP_DIR defaults to ~/turbofan-app
#   APP_DIR=/srv/turbofan-app scripts/deploy_to_instance.sh
#
# Layout on the instance (docker compose services: cycle, analysis, api,
# and pycycle once it is added to the compose file, see docs/pycycle.md):
#   $APP_DIR/services/Engine_Sizing_Agent    <- Engine_Sizing_Agent/
#   $APP_DIR/services/Engine_Analysis_Agent  <- Engine_Analysis_Agent/
#   $APP_DIR/services/Engine_PyCycle_Agent   <- Engine_PyCycle_Agent/
#   $APP_DIR/api                             <- web_app/api/   (no target/, no *.db)
#   $APP_DIR/prompts                         <- web_app/prompts/
# Never touches .env, nginx config, certificates or .htpasswd, and never deletes
# files on the instance (Dockerfiles kept there stay).
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
APP_DIR="${APP_DIR:-$HOME/turbofan-app}"
API_URL="${API_URL:-http://127.0.0.1:8081}"
[ -f "$APP_DIR/docker-compose.yml" ] || [ -f "$APP_DIR/compose.yml" ] || [ -f "$APP_DIR/compose.yaml" ] || [ -f "$APP_DIR/docker-compose.yaml" ] \
  || { echo "no compose file in $APP_DIR"; exit 1; }

sync() {  # sync SRC DST, keeping secrets and build output out
  mkdir -p "$2"
  if command -v rsync >/dev/null; then
    rsync -a --exclude target --exclude '*.db' --exclude '.env' --exclude '__pycache__' \
      --exclude '.venv' --exclude '.pytest_cache' "$1/" "$2/"
  else
    (cd "$1" && tar --exclude=target --exclude='*.db' --exclude=.env --exclude=__pycache__ --exclude=.venv -cf - .) \
      | (cd "$2" && tar -xf -)
  fi
}

echo "deploying $(git -C "$REPO" rev-parse --short HEAD) to $APP_DIR"
sync "$REPO/Engine_Sizing_Agent" "$APP_DIR/services/Engine_Sizing_Agent"
sync "$REPO/Engine_Analysis_Agent" "$APP_DIR/services/Engine_Analysis_Agent"
sync "$REPO/Engine_PyCycle_Agent" "$APP_DIR/services/Engine_PyCycle_Agent"
sync "$REPO/web_app/api" "$APP_DIR/api"
sync "$REPO/web_app/prompts" "$APP_DIR/prompts"

cd "$APP_DIR"
SERVICES="cycle analysis api"
if docker compose config --services | grep -qx pycycle; then
  SERVICES="cycle analysis pycycle api"
else
  echo "note: no 'pycycle' service in the compose file yet; see docs/pycycle.md"
fi
docker compose build $SERVICES
docker compose up -d $SERVICES

echo -n "waiting for $API_URL/api/health"
for i in $(seq 1 90); do
  if curl -fsS "$API_URL/api/health" >/dev/null 2>&1; then echo " ok"; exit 0; fi
  echo -n "."; sleep 2
done
echo " timed out"; docker compose logs --tail 50 api; exit 1
