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

/**
 * Better Auth limits sign-in and sign-up per client address (3 tries per 10 s). It
 * reads the address from this header, which only our auth route sets (and strips
 * from the browser's request): the address from TRUST_PROXY's rule in
 * rate-limit.ts, or nothing when it can't be trusted. Then everyone shares one
 * allowance, like the other limits: each window's limit times
 * RATE_LIMIT_SHARED_MULTIPLIER. Reading X-Forwarded-For itself, as by default,
 * would let a client pick a fresh address for every guess.
 */
export const CLIENT_IP_HEADER = "x-asset-management-client-ip";

const positiveInt = (value: string | undefined, fallback: number) => {
  const n = Number(value);
  return Number.isInteger(n) && n > 0 ? n : fallback;
};
const sharedMultiplier = positiveInt(process.env.RATE_LIMIT_SHARED_MULTIPLIER, 10);
/**
 * Test-only: multiplies every Better Auth limit. CI's full-stack browser run signs up
 * a dozen accounts in seconds, all from one address, and 3 per 10 s fails it. Unset
 * (1) everywhere else; docker-compose.yml passes it through and only CI sets it.
 */
const testMultiplier = positiveInt(process.env.AUTH_RATE_LIMIT_TEST_MULTIPLIER, 1);
if (testMultiplier > 1) {
  console.warn(`AUTH_RATE_LIMIT_TEST_MULTIPLIER=${testMultiplier}: sign-in limits raised. Test use only.`);
}

/** The limit for one Better Auth request, given Better Auth's own for its path. */
export const authRateLimit = (request: Request, current: { window: number; max: number }) => ({
  window: current.window,
  max: current.max * testMultiplier * (request.headers.has(CLIENT_IP_HEADER) ? 1 : sharedMultiplier),
});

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
  // The API token is only ever minted in-process (auth.api.getToken, which skips the
  // HTTP router), so the browser can't fetch one from /api/auth/token.
  disabledPaths: ["/token"],
  advanced: { ipAddress: { ipAddressHeaders: [CLIENT_IP_HEADER] } },
  rateLimit: {
    customRules: { "/**": authRateLimit },
  },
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

