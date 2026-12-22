#!/usr/bin/env bash
# First start of a demo or staging Postgres: the app's own role (not a superuser) and its database.
set -euo pipefail
psql -v ON_ERROR_STOP=1 -U postgres -v db="$APP_DB" -v pw="$APP_DB_PASSWORD" <<'SQL'
CREATE ROLE :"db" LOGIN PASSWORD :'pw' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
CREATE DATABASE :"db" OWNER :"db";
REVOKE CONNECT ON DATABASE :"db" FROM PUBLIC;
REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;
REVOKE CONNECT ON DATABASE template1 FROM PUBLIC;
SQL
