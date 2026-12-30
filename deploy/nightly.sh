#!/usr/bin/env bash
# Every night: back up production, prove the backup restores, and copy it off this server.
#   nightly.sh install <postgres container> <database> <superuser> <app container> <container URL>
#   nightly.sh run          what the timer does; safe to run by hand
# <container URL> is a private Azure Blob container, https://<account>.blob.core.windows.net/<container>. The
# server signs in to it as itself (managed identity), so no key is stored here. docs/deployment.md has the setup.
# Only a copy that reached it counts: then /healthz says how old it is, and the watch in GitHub raises the alarm.
set -euo pipefail
HOME_DIR=${NIGHTLY_HOME:-/opt/paaludar-nightly}
SETTINGS=$HOME_DIR/settings
umask 077

install_timer() {
  [[ $# == 5 && $5 =~ ^https://[a-z0-9]+\.blob\.core\.windows\.net/[a-z0-9-]+$ ]] || { sed -n 2,7p "$0" >&2; exit 2; }
  docker inspect "$1" "$4" >/dev/null
  mkdir -p "$HOME_DIR"
  install -m 700 "$0" "$HOME_DIR/nightly.sh"
  install -m 700 "$(dirname "$0")/backup-check.sh" "$HOME_DIR/backup-check.sh"
  printf 'DB_CONTAINER=%q\nDATABASE=%q\nROLE=%q\nAPP_CONTAINER=%q\nBLOBS=%q\n' "$@" > "$SETTINGS"
  printf '%s\n' '[Unit]' 'Description=Back up Paaludar and copy it off this server' '[Service]' 'Type=oneshot' \
    "ExecStart=$HOME_DIR/nightly.sh run" > /etc/systemd/system/paaludar-nightly.service
  printf '%s\n' '[Timer]' 'OnCalendar=*-*-* 02:30:00 Asia/Kolkata' 'Persistent=true' '[Install]' 'WantedBy=timers.target' \
    > /etc/systemd/system/paaludar-nightly.timer
  systemctl daemon-reload
  systemctl enable --now paaludar-nightly.timer
  echo "== installed; next: $(systemctl show -p NextElapseUSecRealtime --value paaludar-nightly.timer)"
}

token() {   # from this server's own identity; lasts hours, never written down
  curl -fsS --noproxy '*' --retry 5 -m 20 -H 'Metadata: true' \
    "${IDENTITY_URL:-http://169.254.169.254/metadata/identity/oauth2/token}?api-version=2018-02-01&resource=https%3A%2F%2Fstorage.azure.com%2F" \
    | sed -n 's/.*"access_token" *: *"\([^"]*\)".*/\1/p'
}

copy_off() {   # the store checks the MD5, and refuses to replace a copy that is already there
  local file=$1
  curl -fsS --retry 3 -m 1800 -o /dev/null -X PUT -T "$file" -H @<(printf 'Authorization: Bearer %s\n' "$TOKEN") \
    -H "x-ms-date: $(LC_ALL=C date -u '+%a, %d %b %Y %H:%M:%S GMT')" -H 'x-ms-version: 2026-04-06' -H 'x-ms-blob-type: BlockBlob' \
    -H "Content-MD5: $(openssl md5 -binary "$file" | base64)" -H 'If-None-Match: *' "$BLOBS/${file##*/}"
  echo "== copied ${file##*/}"
}

run() {
  # shellcheck disable=SC1090
  source "$SETTINGS"
  local out=${BACKUP_DIR:-/var/backups/paaludar/nightly} dump files
  mkdir -p "$out"
  exec 9> "$out/.lock"; flock -n 9 || { echo "another backup is running" >&2; exit 1; }
  "$HOME_DIR/backup-check.sh" "$DB_CONTAINER" "$DATABASE" "$ROLE" "$out"
  dump=$(ls -t "$out/$DATABASE"-*.dump | head -1)
  files=${dump%.dump}-files.tar.gz
  docker exec "$APP_CONTAINER" sh -c 'mkdir -p /app/data/uploads && tar -C /app/data -czf - uploads' > "$files"
  tar -tzf "$files" >/dev/null   # readable, or stop here
  TOKEN=$(token); [[ -n $TOKEN ]] || { echo "this server has no identity to sign in with" >&2; exit 1; }
  copy_off "$dump"; copy_off "$files"
  docker exec "$APP_CONTAINER" sh -c 'date +%s > /app/data/last-backup'
  find "$out" -maxdepth 1 -type f -name "$DATABASE-*" -mtime +"${KEEP_DAYS:-7}" -delete   # the off-server copies stay longer
  echo "== done"
}

case ${1:-} in
  install) shift; install_timer "$@" ;;
  run) run ;;
  *) sed -n 2,7p "$0" >&2; exit 2 ;;
esac
