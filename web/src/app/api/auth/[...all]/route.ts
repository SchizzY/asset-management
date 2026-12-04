// Better Auth's endpoints (sign-up, sign-in, session, token, JWKS, delete-user).
import { toNextJsHandler } from "better-auth/next-js";
import { auth } from "@/lib/auth";
import { withClientIp } from "@/lib/server/client-ip";

const handler = toNextJsHandler(auth);

export const GET = async (request: Request) => handler.GET(await withClientIp(request));
export const POST = async (request: Request) => handler.POST(await withClientIp(request));
