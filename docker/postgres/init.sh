#!/bin/sh
# Runs once, when the data volume is first created (not on later starts).
# - enables pgvector
# - creates the role the app connects as. It is NOT the table owner and cannot bypass
#   row-level security, so tenant isolation policies apply to it (P0.5 adds the grants).
set -e
psql -v ON_ERROR_STOP=1 -v app_pw="$APP_DB_PASSWORD" \
  --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
CREATE EXTENSION IF NOT EXISTS vector;
CREATE ROLE ldip_app LOGIN PASSWORD :'app_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
SQL
