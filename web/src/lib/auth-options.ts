// Better Auth's settings. It runs inside this Next server (sign-up, sign-in,
// sessions, and the short tokens FastAPI checks). See docs/accounts-design.md.
//
// - Its tables live in the `auth` schema, under their own login (asset_management_auth,
//   api/scripts/create_auth_role.sql), apart from the assessment tables.
// - Session cookies are HttpOnly; the cookie cache stays off, so signing out takes
//   effect at once.
// - The jwt plugin signs a 15-minute EdDSA token carrying only sub/iss/aud/iat/exp:
//   no email or name ever reaches the API. Tokens never go to the browser
//   (disableSettingJwtHeader); the Next server asks for one per API call.

import type { BetterAuthOptions } from "better-auth";
import { nextCookies } from "better-auth/next-js";
import { jwt } from "better-auth/plugins";
import { Pool } from "pg";

export const TOKEN_AUDIENCE = "asset-management-api";

const baseURL = process.env.BETTER_AUTH_URL;

/** Shared by the server (auth.ts) and the migrate script (scripts/auth-migrate.mts). */
export const authOptions = {
  baseURL,
  secret: process.env.BETTER_AUTH_SECRET,
  database: new Pool({
    connectionString: process.env.AUTH_DATABASE_URL,
    options: "-c search_path=auth",
    max: 5,
  }),
  emailAndPassword: {
    enabled: true,
    minPasswordLength: 8,
    maxPasswordLength: 128,
    autoSignIn: true,
  },
  plugins: [
    jwt({
      disableSettingJwtHeader: true,
      jwt: {
        definePayload: () => ({}),
        issuer: baseURL ? new URL(baseURL).origin : undefined,
        audience: TOKEN_AUDIENCE,
        expirationTime: "15m",
      },
    }),
    nextCookies(), // last, so server actions can set cookies
  ],
} satisfies BetterAuthOptions;

