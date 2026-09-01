#!/bin/sh
set -eu

if [ -z "${HINDSIGHT_DB_USER:-}" ] || [ -z "${HINDSIGHT_DB_PASSWORD:-}" ]; then
  echo "Hindsight database initialization skipped: credentials are not configured"
  exit 0
fi

psql --username "$POSTGRES_USER" --dbname postgres \
  --set=hs_user="$HINDSIGHT_DB_USER" \
  --set=hs_password="$HINDSIGHT_DB_PASSWORD" <<'SQL'
SELECT format('CREATE ROLE %I LOGIN PASSWORD %L', :'hs_user', :'hs_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'hs_user') \gexec
SELECT format('CREATE DATABASE hindsight OWNER %I', :'hs_user')
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'hindsight') \gexec
REVOKE ALL ON DATABASE hindsight FROM PUBLIC;
SELECT format('GRANT CONNECT, TEMPORARY ON DATABASE hindsight TO %I', :'hs_user') \gexec
SQL

# The administrator installs the server extension; Hindsight still owns its schema and migrations.
psql --username "$POSTGRES_USER" --dbname hindsight <<'SQL'
CREATE EXTENSION IF NOT EXISTS vector;
SQL
