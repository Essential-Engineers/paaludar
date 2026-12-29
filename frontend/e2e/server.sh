#!/usr/bin/env bash
# Playwright starts this from the repository root. The seed script drops tables,
# so always give it a fresh container and override any database in .env.
set -euo pipefail

db=$(docker run --rm -d -p 127.0.0.1::5432 -e POSTGRES_PASSWORD=test postgres:17-alpine)
cleanup() {
    if [[ -n ${server:-} ]]; then
        kill "$server" 2>/dev/null || true
        wait "$server" || true
    fi
    docker rm -f "$db" >/dev/null
}
trap cleanup EXIT
trap 'exit 0' TERM INT

address=$(docker port "$db" 5432/tcp)
export DATABASE_URL="postgresql+psycopg://postgres:test@${address:?}/postgres"
export TZ=Asia/Kolkata PAALUDAR_DEMO=0 COOKIE_SECURE=0 PAYMENTS=manual  # as on the main site: the federation pays by hand
export SARVAM_API_KEY= EXOTEL_API_KEY= LYZR_API_KEY= PUBLIC_BASE_URL=

until docker exec "$db" pg_isready -h 127.0.0.1 -U postgres >/dev/null; do
    if (( SECONDS > 60 )); then
        docker logs "$db" >&2
        exit 1
    fi
    sleep 1
done
uv run --frozen python scripts/demo_setup.py --buyers
uv run --frozen uvicorn paaludar.api.main:app --host 127.0.0.1 --port "$1" --log-level warning &
server=$!
wait "$server"
