#!/usr/bin/env bash
# Release one image on the server: back up, migrate, restart, check, roll back the code if a check fails.
# Usage (from the pipeline, or by hand on the server):  ./deploy.sh ghcr.io/essential-engineers/paaludar@sha256:...
# FORCE=1 skips the call-window guard. A failed check restores the previous image, not the database:
# restore the backup by hand only if a migration changed data (docs/deployment.md).
set -euo pipefail
cd "$(dirname "$0")"

IMAGE=${1:?usage: deploy.sh <image>}
export PAALUDAR_IMAGE=$IMAGE
export ENV_FILE=${ENV_FILE:-/etc/paaludar/paaludar.env}
BACKUP_DIR=${BACKUP_DIR:-/var/backups/paaludar}
compose() { docker compose -p paaludar -f compose.yml "$@"; }

# Calls go out 6:30 to 9:30 pm and in the 8:30 am round (IST). Do not restart under them.
now=$((10#$(TZ=Asia/Kolkata date +%H%M)))
if [[ ${FORCE:-0} != 1 ]] && { (( now >= 1815 && now <= 2145 )) || (( now >= 815 && now <= 915 )); }; then
  echo "refusing to deploy during a call window (IST $now). Re-run with FORCE=1 if this is an emergency." >&2
  exit 1
fi
[[ -r $ENV_FILE ]] || { echo "missing $ENV_FILE" >&2; exit 1; }

echo "== pull $IMAGE"
docker pull --quiet "$IMAGE"

previous=$(docker inspect --format '{{.Config.Image}}' paaludar-app-1 2>/dev/null || true)
echo "== previous image: ${previous:-none}"

echo "== back up the database"
mkdir -p "$BACKUP_DIR"
dump="$BACKUP_DIR/paaludar-$(date -u +%Y%m%dT%H%M%SZ).dump"
docker run --rm --network host --env-file "$ENV_FILE" -v "$BACKUP_DIR:/backup" postgres:17-alpine \
  sh -c 'pg_dump --format=custom --file="/backup/$(basename "$0")" "$(printf %s "$DATABASE_URL" | sed "s/+psycopg//")"' "$dump"
echo "   $dump"

echo "== migrate"
compose run --rm --no-deps app alembic upgrade head

echo "== restart"
compose up -d --remove-orphans

healthy() {
  for _ in $(seq 1 30); do
    if curl -fsS -o /dev/null http://127.0.0.1:8000/healthz \
       && [[ $(curl -s -o /dev/null -w '%{http_code}' -X POST http://127.0.0.1:8001/exotel/status) == 200 ]] \
       && [[ $(docker inspect --format '{{.State.Running}}' paaludar-scheduler-1) == true ]]; then
      return 0
    fi
    sleep 2
  done
  return 1
}

if healthy; then
  echo "== released $IMAGE"
  echo "   next: sign in and open Check the record (GET /ledger/verify) to confirm the chain is intact"
  exit 0
fi

echo "== checks failed; rolling back the code" >&2
compose logs --tail 50 >&2 || true
if [[ -n $previous ]]; then
  PAALUDAR_IMAGE=$previous compose up -d --remove-orphans
  echo "   restored $previous. The database stays migrated; the backup is $dump" >&2
fi
exit 1
