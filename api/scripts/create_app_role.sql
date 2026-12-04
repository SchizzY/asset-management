-- The API's own login: it can read and add assessments, nothing else.
--
-- The owner role (asset-management) runs migrations and owns the table. An owner can disable
-- the immutability triggers or drop the table, so the running API should not log in
-- as it. Run once as a superuser, after `alembic upgrade head`:
--
--   psql -d asset-management -v app_password="$APP_PASSWORD" -f scripts/create_app_role.sql
--
-- Then point DATABASE_URL at asset_management_app and MIGRATIONS_DATABASE_URL at asset-management.
--
-- Row-level security (migration 0006) also limits asset_management_app to the signed-in
-- user's assessments, per transaction. It doesn't apply to the owner, a superuser
-- or a BYPASSRLS role, so the API refuses to start as any of those.
-- No rights on the `auth` schema (Better Auth's, scripts/create_auth_role.sql).

CREATE ROLE asset_management_app LOGIN PASSWORD :'app_password';
GRANT CONNECT ON DATABASE asset-management TO asset_management_app;
GRANT USAGE ON SCHEMA public TO asset_management_app;
GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA public TO asset_management_app;
REVOKE ALL ON alembic_version FROM asset_management_app;  -- migration bookkeeping, not app data
-- Erasing a customer deletes their data key (migration 0007); nothing else is deletable.
GRANT DELETE ON user_keys TO asset_management_app;
-- Tables added by later migrations get the same two rights.
ALTER DEFAULT PRIVILEGES FOR ROLE asset-management IN SCHEMA public
  GRANT SELECT, INSERT ON TABLES TO asset_management_app;
