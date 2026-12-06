"""Who a request is for: the signed-in user, from a 15-minute signed token.

The Next server asks Better Auth for a token per call and sends it as
``Authorization: Bearer <token>``, next to the X-API-Key. The key proves the call
came from our Next server; the token says on whose behalf. A leaked key alone can't
impersonate anyone: forging a token needs Better Auth's private key.

Checked here: the EdDSA signature against Better Auth's published keys (JWKS), the
issuer, the audience and the expiry. The algorithm list is fixed, so a token can't
pick ``none`` or HS256. The token carries no email or name, only the user id
(``sub``).

The keys are fetched on first use and cached; an unknown key id triggers one
refetch (PyJWKClient does this), which also picks up a newly created key.

Admins (CAP-30): for /admin/status and /stats the Next server sends a different
token, with audience ``asset-management-admin``, which it mints only after finding the user
in its admins table (web/src/lib/admin.ts). The audiences keep the two apart: a
customer's token is refused where an admin's is needed, and the reverse. Nothing a
browser can reach mints either kind.
"""

import asyncio
import logging
import re

import jwt
from fastapi import Header, HTTPException, status

from app.core import config

log = logging.getLogger("asset-management.auth")

ALGORITHMS = ["EdDSA"]
# Better Auth's ids are 32 random letters and digits; allow a little more, nothing odd.
USER_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
LEEWAY_S = 10  # clock difference between the Next server and us
ADMIN_AUDIENCE = "asset-management-admin"  # fixed by the web app (ADMIN_TOKEN_AUDIENCE)

jwks = jwt.PyJWKClient(config.AUTH_JWKS_URL, cache_keys=True, timeout=3)

UNAUTHORIZED = HTTPException(
    status.HTTP_401_UNAUTHORIZED, "Sign-in required.", headers={"WWW-Authenticate": "Bearer"}
)
KEYS_UNAVAILABLE = HTTPException(
    status.HTTP_503_SERVICE_UNAVAILABLE, "Service temporarily unavailable.",
    headers={"Retry-After": "5"},
)


ADMINS_ONLY = HTTPException(status.HTTP_403_FORBIDDEN, "Admins only.")


def verify(token: str, key: jwt.PyJWK, audience: str | None = None) -> str:
    """The user id in a token signed with `key` for `audience` (by default a
    customer's). Raises jwt.InvalidTokenError."""
    claims = jwt.decode(
        token,
        key,
        algorithms=ALGORITHMS,
        audience=audience or config.AUTH_AUDIENCE,
        issuer=config.AUTH_ISSUER,
        leeway=LEEWAY_S,
        options={"require": ["sub", "iss", "aud", "iat", "exp"]},
    )
    sub = claims["sub"]
    if not isinstance(sub, str) or not USER_ID.match(sub):
        raise jwt.InvalidTokenError("unexpected subject")
    return sub


async def _user_from(authorization: str, audience: str | None, refused: HTTPException) -> str:
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise refused
    try:
        # Synchronous (urllib) on a cache miss, so off the event loop.
        key = await asyncio.to_thread(jwks.get_signing_key_from_jwt, token.strip())
        return verify(token.strip(), key, audience)
    except jwt.PyJWKClientConnectionError as e:
        log.error("token keys unreachable (%s)", type(e).__name__)
        raise KEYS_UNAVAILABLE from None
    except (jwt.PyJWKClientError, jwt.InvalidTokenError) as e:
        # The reason class only; never the token.
        log.warning("token rejected (%s)", type(e).__name__)
        raise refused from None


async def current_user(authorization: str = Header("")) -> str:
    """FastAPI dependency: the signed-in user's id, or 401 before any database work."""
    return await _user_from(authorization, None, UNAUTHORIZED)


async def current_admin(authorization: str = Header("")) -> str:
    """FastAPI dependency: the admin's user id from an admin token, or 403."""
    return await _user_from(authorization, ADMIN_AUDIENCE, ADMINS_ONLY)
