"""Request header checks, run before any route sees the request.

Rejects (status):
- Content-Length and Transfer-Encoding together (request smuggling) -> 400
- Origin header from a site not on the CORS allowlist -> 403
- Missing or wrong X-API-Key -> 401
- Body-carrying methods without Content-Length -> 411
- Declared or actual body over MAX_BODY_BYTES -> 413
- Body-carrying methods that aren't application/json -> 415

Every request needs the shared X-API-Key, which only the Next.js server holds,
so plain calls from curl, scripts or a browser are refused before any route runs.
The one exception is GET /health (PUBLIC_PATHS), for Docker and monitoring: it
skips only the key check, and returns short status codes, never data.
"""

import hmac
import logging

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

BODY_METHODS = {"POST", "PUT", "PATCH"}
# Exact paths readable without the key, by GET only. Keep this to endpoints that
# return nothing but status codes.
PUBLIC_PATHS = {"/health"}

log = logging.getLogger("asset-management.security")


class HeaderGuardMiddleware:
    def __init__(
        self, app: ASGIApp, *, api_key: str, allowed_origins: list[str], max_body_bytes: int
    ) -> None:
        self.app = app
        self.api_key = api_key.encode()
        self.allowed_origins = set(allowed_origins)
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        rejection = self._check(scope)
        if rejection:
            status, detail = rejection
            # Log the reason only; never header values (they may hold the key).
            log.warning("rejected %s %s -> %d %s", scope["method"], scope["path"], status, detail)
            await JSONResponse({"detail": detail}, status_code=status)(scope, receive, send)
            return

        if scope["method"] not in BODY_METHODS:
            await self.app(scope, receive, send)
            return

        # Content-Length can lie, so read the (small) body here and count the bytes
        # actually received. Rejecting inside the app instead would surface as a 400:
        # FastAPI turns any error while reading the body into "error parsing the body".
        chunks: list[bytes] = []
        received = 0
        more = True
        while more:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            received += len(chunk)
            if received > self.max_body_bytes:
                log.warning("rejected %s %s -> 413 body exceeded %d bytes",
                            scope["method"], scope["path"], self.max_body_bytes)
                await JSONResponse({"detail": "Request body too large."}, status_code=413)(
                    scope, receive, send
                )
                return
            chunks.append(chunk)
            more = message.get("more_body", False)

        body = b"".join(chunks)
        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)

    def _check(self, scope: Scope) -> tuple[int, str] | None:
        headers = Headers(scope=scope)
        method = scope["method"]

        if "content-length" in headers and "transfer-encoding" in headers:
            return 400, "Conflicting Content-Length and Transfer-Encoding headers."

        origin = headers.get("origin")
        if origin is not None and origin not in self.allowed_origins:
            return 403, "Origin not allowed."

        if method == "GET" and scope["path"] in PUBLIC_PATHS:
            return None

        # Constant-time compare so the key can't be guessed byte by byte from timing.
        supplied = headers.get("x-api-key", "").encode()
        if not hmac.compare_digest(supplied, self.api_key):
            return 401, "Missing or invalid API key."

        if method not in BODY_METHODS:
            return None

        length = headers.get("content-length")
        if length is None:
            return 411, "Content-Length header required."
        if not length.isdigit():
            return 400, "Invalid Content-Length header."
        if int(length) > self.max_body_bytes:
            return 413, "Request body too large."

        media_type = headers.get("content-type", "").split(";")[0].strip().lower()
        if media_type != "application/json":
            return 415, "Content-Type must be application/json."

        return None
