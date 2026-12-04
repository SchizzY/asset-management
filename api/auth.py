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
"""

import asyncio
import logging
import re

import jwt
from fastapi import Header, HTTPException, status

import config

log = logging.getLogger("asset-management.auth")

ALGORITHMS = ["EdDSA"]
# Better Auth's ids are 32 random letters and digits; allow a little more, nothing odd.
USER_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
LEEWAY_S = 10  # clock difference between the Next server and us

jwks = jwt.PyJWKClient(config.AUTH_JWKS_URL, cache_keys=True, timeout=3)

UNAUTHORIZED = HTTPException(
    status.HTTP_401_UNAUTHORIZED, "Sign-in required.", headers={"WWW-Authenticate": "Bearer"}
)
KEYS_UNAVAILABLE = HTTPException(
    status.HTTP_503_SERVICE_UNAVAILABLE, "Service temporarily unavailable.",
    headers={"Retry-After": "5"},
)


def verify(token: str, key: jwt.PyJWK) -> str:
    """The user id in a token signed with `key`. Raises jwt.InvalidTokenError."""
    claims = jwt.decode(
        token,
        key,
        algorithms=ALGORITHMS,
        audience=config.AUTH_AUDIENCE,
        issuer=config.AUTH_ISSUER,
        leeway=LEEWAY_S,
        options={"require": ["sub", "iss", "aud", "iat", "exp"]},
    )
    sub = claims["sub"]
    if not isinstance(sub, str) or not USER_ID.match(sub):
        raise jwt.InvalidTokenError("unexpected subject")
    return sub


async def current_user(authorization: str = Header("")) -> str:
    """FastAPI dependency: the signed-in user's id, or 401 before any database work."""
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise UNAUTHORIZED
    try:
        # Synchronous (urllib) on a cache miss, so off the event loop.
        key = await asyncio.to_thread(jwks.get_signing_key_from_jwt, token.strip())
        return verify(token.strip(), key)
    except jwt.PyJWKClientConnectionError as e:
        log.error("token keys unreachable (%s)", type(e).__name__)
        raise KEYS_UNAVAILABLE from None
    except (jwt.PyJWKClientError, jwt.InvalidTokenError) as e:
        # The reason class only; never the token.
        log.warning("token rejected (%s)", type(e).__name__)
        raise UNAUTHORIZED from None
