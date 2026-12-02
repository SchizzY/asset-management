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
"""

import hmac
import logging

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

BODY_METHODS = {"POST", "PUT", "PATCH"}

log = logging.getLogger("asset-management.security")


class _TooLarge(Exception):
    pass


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

        # Content-Length can lie; count the bytes actually received too.
        received = 0
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_body_bytes:
                    raise _TooLarge
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _TooLarge:
            log.warning("rejected %s %s -> 413 body exceeded %d bytes",
                        scope["method"], scope["path"], self.max_body_bytes)
            if not response_started:
                await JSONResponse({"detail": "Request body too large."}, status_code=413)(
                    scope, receive, send
                )

    def _check(self, scope: Scope) -> tuple[int, str] | None:
        headers = Headers(scope=scope)
        method = scope["method"]

        if "content-length" in headers and "transfer-encoding" in headers:
            return 400, "Conflicting Content-Length and Transfer-Encoding headers."

        origin = headers.get("origin")
        if origin is not None and origin not in self.allowed_origins:
            return 403, "Origin not allowed."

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
