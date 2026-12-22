#!/usr/bin/env bash
# Back up one database and prove the backup restores: it is loaded into a throwaway Postgres with no
# network, and every table's row count must match. The source is only read.
#   ./backup-check.sh <postgres container> <database> <superuser> <output folder>
set -euo pipefail
[[ $# == 4 ]] || { sed -n 2,4p "$0" >&2; exit 2; }
C=$1 DB=$2 ROLE=$3 OUT=$4
umask 077; mkdir -p "$OUT"
dump=$OUT/$DB-$(date -u +%Y%m%dT%H%M%SZ).dump
counts="SELECT format('SELECT %L, count(*) FROM %I.%I', tablename, schemaname, tablename) FROM pg_tables WHERE schemaname = 'public' ORDER BY 1 \gexec"
# The dump and the counts are taken from one snapshot, so writes in between can't make them differ.
coproc SNAP { docker exec -i "$C" psql -U "$ROLE" -d "$DB" -qAt -v ON_ERROR_STOP=1; }
echo "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY; SELECT pg_export_snapshot();" >&"${SNAP[1]}"
read -r -t 30 snapshot <&"${SNAP[0]}"
docker exec "$C" pg_dump -U "$ROLE" -Fc --snapshot="$snapshot" "$DB" > "$dump"
printf '%s\n' "$counts" 'COMMIT;' '\q' >&"${SNAP[1]}"
want=$(cat <&"${SNAP[0]}")
[[ -n $want ]] || { echo "no tables found in $DB" >&2; exit 1; }

scratch=$(docker run --rm -d --network none -e POSTGRES_PASSWORD=scratch postgres:17-alpine)
trap 'docker rm -f "$scratch" >/dev/null' EXIT
for _ in $(seq 1 60); do docker exec "$scratch" pg_isready -q -h 127.0.0.1 -U postgres && break; sleep 0.5; done
docker exec "$scratch" createdb -U postgres restored
docker exec -i "$scratch" pg_restore -U postgres -d restored --no-owner --no-acl --exit-on-error < "$dump"
got=$(docker exec -i "$scratch" psql -U postgres -d restored -qAt -v ON_ERROR_STOP=1 <<< "$counts")
[[ $want == "$got" ]] || { echo "NOT PROVEN: row counts differ" >&2; diff <(echo "$want") <(echo "$got") >&2; exit 1; }
sha256sum "$dump" | tee "$dump.sha256"
echo "restored and matched $(wc -l <<< "$got") tables, $(awk -F'|' '{n+=$2} END {print n}' <<< "$got") rows"
