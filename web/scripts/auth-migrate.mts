// Creates or updates Better Auth's tables in the `auth` schema. Run as asset_management_auth:
//   AUTH_DATABASE_URL=postgres://asset_management_auth:…@host:5432/asset-management pnpm auth:migrate
import { getMigrations } from "better-auth/db/migration";
import { authOptions } from "../src/lib/auth-options.ts";

const { toBeCreated, toBeAdded, runMigrations } = await getMigrations(authOptions);
console.log(`auth: ${toBeCreated.length} table(s) to create, ${toBeAdded.length} to change`);
await runMigrations();
await authOptions.database.end();
