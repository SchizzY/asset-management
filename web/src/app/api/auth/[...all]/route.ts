// Better Auth's endpoints (sign-up, sign-in, session, token, JWKS, delete-user).
import { toNextJsHandler } from "better-auth/next-js";
import { auth } from "@/lib/auth";
import { withClientIp } from "@/lib/server/client-ip";
import { jsonError } from "@/lib/server/request";

const handler = toNextJsHandler(auth);

const tooLarge = () => jsonError(413, "Request body too large.");

export const GET = async (request: Request) => {
  const req = await withClientIp(request);
  return req ? handler.GET(req) : tooLarge();
};
export const POST = async (request: Request) => {
  const req = await withClientIp(request);
  return req ? handler.POST(req) : tooLarge();
};
