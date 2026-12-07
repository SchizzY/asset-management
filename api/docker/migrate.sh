#!/bin/sh
# Database setup for docker compose (the `migrate` service). Runs on every `up`;
# each step is a no-op when already done. CI runs it too, with PGHOST=localhost.
set -eu

# As the postgres superuser: the owner role, and the database handed to it.
export PGHOST="${PGHOST:-db}" PGUSER=postgres PGPASSWORD="$POSTGRES_PASSWORD" PGDATABASE=asset_management
psql -q -v ON_ERROR_STOP=1 -v owner_password="$DB_OWNER_PASSWORD" <<'SQL'
SELECT format('CREATE ROLE asset_management LOGIN PASSWORD %L', :'owner_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'asset_management') \gexec
ALTER DATABASE asset_management OWNER TO asset_management;
SQL

# As the owner (MIGRATIONS_DATABASE_URL).
alembic upgrade head

role_exists() {
  [ -n "$(psql -tAc "SELECT 1 FROM pg_roles WHERE rolname = '$1'")" ]
}

# The API's login, once. Tables from later migrations reach it through the
# default privileges that script sets.
if ! role_exists asset_management_app; then
  psql -q -v ON_ERROR_STOP=1 -v app_password="$DB_APP_PASSWORD" -f scripts/create_app_role.sql
  echo "Created the asset_management_app login."
fi

# Better Auth's login and its `auth` schema, once. Its tables come next, from the
# auth-migrate service.
if ! role_exists asset_management_auth; then
  psql -q -v ON_ERROR_STOP=1 -v auth_password="$DB_AUTH_PASSWORD" -f scripts/create_auth_role.sql
  echo "Created the asset_management_auth login."
fi
