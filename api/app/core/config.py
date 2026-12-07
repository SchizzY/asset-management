"""Runtime settings, read from environment variables (comma-separated lists).

Locally these come from api/.env via `uvicorn --env-file .env` (see .env.example).
"""

import os

from app.core import crypto


def _list(name: str, default: str) -> list[str]:
    return [v.strip() for v in os.environ.get(name, default).split(",") if v.strip()]


# Shared secret the Next.js server sends as X-API-Key. Required: the API refuses
# to start without one, so it can never run open by accident.
API_KEY = os.environ.get("API_KEY", "")
if len(API_KEY) < 32:
    raise RuntimeError(
        "API_KEY must be set to a random string of at least 32 characters "
        "(e.g. `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`)."
    )

# Postgres via SQLAlchemy's async engine, e.g.
# postgresql+asyncpg://asset_management:<password>@<host>:5432/asset_management
DATABASE_URL = os.environ.get("DATABASE_URL", "")
if not DATABASE_URL.startswith("postgresql+asyncpg://"):
    raise RuntimeError("DATABASE_URL must be set to a postgresql+asyncpg:// URL.")

# Browser origins allowed to call the API directly. Empty by default: browsers go
# through the Next.js server, which calls this API server-to-server.
CORS_ORIGINS = _list("CORS_ORIGINS", "")

# Host header values we answer to; anything else gets 400.
ALLOWED_HOSTS = _list("ALLOWED_HOSTS", "localhost,127.0.0.1")

# The questionnaire payload is ~1 KB; 16 KB leaves room without inviting abuse.
MAX_BODY_BYTES = int(os.environ.get("MAX_BODY_BYTES", 16 * 1024))

# Database timeouts, in seconds. Together they stay well under the Next.js proxy's
# 10 s limit, so an unreachable or stuck database becomes a quick 503 rather than
# a request that hangs until the proxy gives up.
DB_CONNECT_TIMEOUT = float(os.environ.get("DB_CONNECT_TIMEOUT", 2))  # opening a connection
DB_COMMAND_TIMEOUT = float(os.environ.get("DB_COMMAND_TIMEOUT", 3))  # any single query
DB_POOL_TIMEOUT = float(os.environ.get("DB_POOL_TIMEOUT", 2))  # waiting for a free connection
# Hard limit on a whole request's database work. Needed because the per-query
# timeout isn't always enough: after a timeout asyncpg sends a cancel request,
# and SQLAlchemy's connection check then waits for it, which never finishes if
# the server has gone silent. See _abort_connection in db/session.py.
DB_REQUEST_TIMEOUT = float(os.environ.get("DB_REQUEST_TIMEOUT", 6))

# The /stats page (usage and failure counts). Off unless set: GET /stats is a 404.
# The person viewing the page types this token; it is checked here, on the API.
# Interim until accounts exist, when it becomes an admin role. Blank (as docker-compose
# passes it by default) counts as unset.
STATS_TOKEN = os.environ.get("STATS_TOKEN", "").strip()
if STATS_TOKEN and len(STATS_TOKEN) < 32:
    raise RuntimeError("STATS_TOKEN, when set, must be a random string of at least 32 characters.")

# Signed-in users (see auth.py). The Next server sends a 15-minute token signed by
# Better Auth; we check it against Better Auth's public keys. Required: without them
# no request can say who it's for, so the API refuses to start.
# - AUTH_JWKS_URL: where to fetch the keys, e.g. http://web:3000/api/auth/jwks
#   (an internal address is fine).
# - AUTH_ISSUER: must equal the web app's BETTER_AUTH_URL (its public origin).
# - AUTH_AUDIENCE: fixed by the web app's token settings.
AUTH_JWKS_URL = os.environ.get("AUTH_JWKS_URL", "").strip()
AUTH_ISSUER = os.environ.get("AUTH_ISSUER", "").strip().rstrip("/")
AUTH_AUDIENCE = os.environ.get("AUTH_AUDIENCE", "asset-management-api").strip()
if not AUTH_JWKS_URL.startswith(("http://", "https://")) or not AUTH_ISSUER:
    raise RuntimeError(
        "AUTH_JWKS_URL (the web app's /api/auth/jwks) and AUTH_ISSUER (its BETTER_AUTH_URL) "
        "must be set."
    )

# Crypto-shredding (see crypto.py): DATA_MASTER_KEY locks every customer's data key.
# Required. If it's lost, every customer's answers become unreadable, so keep it
# outside the database and its backups. Rotation: DATA_MASTER_KEY_VERSION plus the
# old key as DATA_MASTER_KEY_V<n>, then scripts/rotate_master_key.py.
DATA_KEYS = crypto.keyring_from_env()
