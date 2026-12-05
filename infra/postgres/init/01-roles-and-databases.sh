#!/bin/sh
# First-run initialisation for the Poly ERP PostgreSQL container.
# Runs once, when the data volume is empty (postgres image convention).
# Creates separate owner (migrations) and runtime (API) roles plus the
# primary and the isolated test database. Idempotent per volume.
set -eu

: "${PP_OWNER_USER:?}" "${PP_OWNER_PASSWORD:?}" "${PP_APP_USER:?}" "${PP_APP_PASSWORD:?}"
: "${PP_DB_NAME:?}" "${PP_TEST_DB_NAME:?}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v owner="$PP_OWNER_USER" -v owner_pw="$PP_OWNER_PASSWORD" \
  -v app="$PP_APP_USER" -v app_pw="$PP_APP_PASSWORD" <<'SQL'
CREATE ROLE :"owner" LOGIN PASSWORD :'owner_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
CREATE ROLE :"app"   LOGIN PASSWORD :'app_pw'   NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
SQL

for db in "$PP_DB_NAME" "$PP_TEST_DB_NAME"; do
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
    -v db="$db" -v owner="$PP_OWNER_USER" <<'SQL'
CREATE DATABASE :"db" OWNER :"owner" ENCODING 'UTF8' TEMPLATE template0;
SQL
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$db" \
    -v db="$db" -v owner="$PP_OWNER_USER" -v app="$PP_APP_USER" <<'SQL'
REVOKE ALL ON DATABASE :"db" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db" TO :"app";
ALTER SCHEMA public OWNER TO :"owner";
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO :"app";
CREATE EXTENSION IF NOT EXISTS pgcrypto;
SQL
done
echo "poly-erp init: roles and databases created"
