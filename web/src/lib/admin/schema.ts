// The admin role (CAP-30): one row per admin, in the `auth` schema next to Better
// Auth's tables but unknown to Better Auth, so none of its endpoints can read or
// write it. Only `pnpm admin:grant` / `admin:revoke` (scripts/admin.mts) change
// it. Deleting the account deletes the row.
export const ADMINS_TABLE_SQL = `
CREATE TABLE IF NOT EXISTS admins (
  user_id text PRIMARY KEY REFERENCES "user"(id) ON DELETE CASCADE,
  granted_at timestamptz NOT NULL DEFAULT now()
)`;
