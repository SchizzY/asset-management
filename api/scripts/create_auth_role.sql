-- Better Auth's own login and schema (sign-in, sessions, signing keys).
--
-- asset_management_auth owns the `auth` schema and nothing else: it has no rights on the
-- assessment tables in `public`, and the API's login (asset_management_app) has none on
-- `auth`, so neither half can read the other's tables. Run once as a superuser:
--
--   psql -d asset_management -v auth_password="$AUTH_PASSWORD" -f scripts/create_auth_role.sql
--
-- Then point the web server's AUTH_DATABASE_URL at asset_management_auth and run Better
-- Auth's migrate step (`pnpm auth:migrate` in web/), which creates its tables here.

CREATE ROLE asset_management_auth LOGIN PASSWORD :'auth_password';
GRANT CONNECT ON DATABASE asset_management TO asset_management_auth;
CREATE SCHEMA auth AUTHORIZATION asset_management_auth;
-- Unqualified table names resolve to auth.* for this login, whatever the client sets.
ALTER ROLE asset_management_auth SET search_path = auth;
