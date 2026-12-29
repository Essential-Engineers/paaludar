#!/usr/bin/env bash
# Demo and staging on the shared server (docs/environments.md). Never touches production.
#   ./environment.sh demo|staging release <image>   back up, migrate, restart, check
#   ./environment.sh demo reset                     wipe the demo and seed it for today
#   ./environment.sh demo|staging status
# <image> is immutable: ghcr.io/...@sha256:<digest>, or sha256:<id> for an image built on this server.
set -euo pipefail
cd "$(dirname "$0")"

ENVIRONMENT=${1:-} ACTION=${2:-} IMAGE=${3:-}
case $ENVIRONMENT in
  demo) DEMO=1 PORT=8100 ;;
  staging) DEMO=0 PORT=8200 ;;
  *) echo "usage: environment.sh demo|staging release <image> | demo reset | demo|staging status" >&2; exit 2 ;;
esac
CONFIG_DIR=${CONFIG_DIR:-/etc/paaludar}
BACKUP_DIR=${BACKUP_DIR:-/var/backups/paaludar}/$ENVIRONMENT
SETTINGS=$CONFIG_DIR/$ENVIRONMENT.env
PROJECT=paaludar-$ENVIRONMENT
umask 077

settings() {   # each written once, with a fresh value; kept from then on
  if [[ ! -e $SETTINGS ]]; then
    mkdir -p "$CONFIG_DIR"
    cat > "$SETTINGS" <<END
POSTGRES_PASSWORD=$(openssl rand -hex 24)
APP_DB_PASSWORD=$(openssl rand -hex 24)
END
    echo "== wrote $SETTINGS"
  fi
  # Encrypts accounts. The demo has only made-up ones, and stays without.
  if [[ $ENVIRONMENT != demo ]] && ! grep -q '^ACCOUNT_KEY=.' "$SETTINGS"; then
    echo "ACCOUNT_KEY=$(openssl rand -base64 32 | tr '+/' '-_')" >> "$SETTINGS"
    echo "== added ACCOUNT_KEY to $SETTINGS"
  fi
}
compose() {   # what the environment is comes from its name here, never from the settings file
  PAALUDAR_ENV=$ENVIRONMENT PAALUDAR_DEMO=$DEMO APP_DB=paaludar_$ENVIRONMENT APP_PORT=${APP_PORT:-$PORT} \
    PAALUDAR_IMAGE=$IMAGE docker compose -p "$PROJECT" --env-file "$SETTINGS" -f environment.compose.yml "$@"
}
running_image() {
  local id; id=$(docker ps -aq --filter "label=com.docker.compose.project=$PROJECT" --filter "label=com.docker.compose.service=app" \
    --filter "label=com.docker.compose.oneoff=False" | head -1)
  [[ -z $id ]] || docker inspect --format '{{.Config.Image}}' "$id"
}
revision() { compose exec -T db psql -U postgres -d "paaludar_$ENVIRONMENT" -Atc "SELECT version_num FROM alembic_version" 2>/dev/null || true; }
healthy() {
  local url=http://127.0.0.1:${APP_PORT:-$PORT}
  for _ in $(seq 1 30); do
    if curl -fsS -m 5 -o /dev/null "$url/healthz" 2>/dev/null; then
      local code; code=$(curl -s -m 5 -o /dev/null -w '%{http_code}' "$url/auth/demo-users")
      [[ $code == $([[ $DEMO == 1 ]] && echo 200 || echo 404) ]] && return 0
      echo "   /auth/demo-users answered $code" >&2; return 1
    fi
    sleep 1
  done
  return 1
}
seed() { compose run --rm --no-deps -T app python scripts/demo_setup.py --stage showcase; }

exec 9> "${TMPDIR:-/tmp}/$PROJECT.lock"
flock -w 300 9 || { echo "another $ENVIRONMENT release or reset is running" >&2; exit 1; }

case $ACTION in
  status)
    [[ -r $SETTINGS ]] || { echo "$ENVIRONMENT is not set up"; exit 1; }
    IMAGE=$(running_image); IMAGE=${IMAGE:-none}
    compose ps; echo "image $IMAGE"; echo "schema $(revision)"; healthy && echo healthy ;;
  reset)
    [[ $ENVIRONMENT == demo ]] || { echo "only the demo can be reset" >&2; exit 2; }
    IMAGE=$(running_image)
    [[ -n $IMAGE ]] || { echo "the demo is not running; release it first" >&2; exit 1; }
    seed ;;   # src/paaludar/reset_guard.py checks the database, role and folder again
  release)
    [[ $IMAGE =~ (^|@)sha256:[0-9a-f]{64}$ ]] || { echo "give the image by digest (…@sha256:…) or ID (sha256:…), not by tag" >&2; exit 2; }
    settings
    docker image inspect "$IMAGE" >/dev/null 2>&1 || docker pull --quiet "$IMAGE"
    previous=$(running_image)
    compose up -d --wait db
    before=$(revision)
    if [[ -n $before ]]; then
      mkdir -p "$BACKUP_DIR"
      dump=$BACKUP_DIR/$(date -u +%Y%m%dT%H%M%SZ).dump
      compose exec -T db pg_dump -U postgres -Fc "paaludar_$ENVIRONMENT" > "$dump"
      compose exec -T db pg_restore --list < "$dump" >/dev/null   # readable, or stop here
      echo "== backup $dump"
    fi
    echo "== previous image ${previous:-none}, schema ${before:-empty}"
    if ! compose run --rm --no-deps -T app alembic upgrade head; then
      echo "== migration failed; the running app was not touched. Schema is $(revision)" >&2; exit 1
    fi
    after=$(revision)
    [[ $DEMO == 1 && -z $before ]] && seed
    compose up -d --no-deps app
    if healthy; then echo "== released $IMAGE to $ENVIRONMENT, schema $after"; exit 0; fi
    echo "== checks failed" >&2; compose logs --tail 40 app >&2 || true
    if [[ -z $previous ]]; then echo "   first release, nothing to go back to" >&2
    elif [[ $before == "$after" ]]; then
      IMAGE=$previous; compose up -d --no-deps app
      if healthy; then echo "   restored $previous" >&2; else echo "   $previous is not healthy either" >&2; fi
    else
      echo "   the schema moved from $before to $after, so the old image was NOT started. Data is untouched; backup: ${dump:-none}" >&2
    fi
    exit 1 ;;
  *) echo "unknown action '$ACTION'" >&2; exit 2 ;;
esac
