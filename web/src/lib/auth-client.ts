// The browser half of Better Auth: same-origin calls to /api/auth/*, so the CSP's
// connect-src 'self' covers it.
import { createAuthClient } from "better-auth/react";

export const authClient = createAuthClient();
