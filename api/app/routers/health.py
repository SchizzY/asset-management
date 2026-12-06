"""GET /health: is the API up, can it reach its database, and how are its providers?

Open without the API key (for Docker and monitoring); see security.PUBLIC_PATHS.
Cheap enough to poll every few seconds:

- database: one ``SELECT 1``, bounded by DB_CONNECT_TIMEOUT. The result is reused
  for HEALTH_CACHE_SECONDS and only one check runs at a time, so a flood of polls
  can't tie up the connection pool that submissions need.
- market_data, ai_summary: read from in-process state. Never calls Yahoo or OpenRouter.

The response holds short codes only: no hosts, URLs, versions or error text.

    {"status": "ok" | "degraded" | "down",
     "checks": {"database": "ok" | "down",
                "market_data": "live" | "snapshot" | "unknown",
                "ai_summary": "ready" | "cooling_down" | "not_configured"}}

status is "down" (HTTP 503) only when the database is; "degraded" (200) when
figures are coming from the snapshot or the AI summary is cooling down after a
failure; otherwise "ok" (200). A missing AI key is a choice, not a fault.

GET /admin/status is the admin page's richer view: the same checks plus versions,
when Yahoo and the AI model last answered or failed, and non-secret settings
(whether a key is set, never its value). It needs the API key and an admin token
(auth.current_admin), and like /health it never calls Yahoo or OpenRouter.
"""

import asyncio
import logging
import os
import time
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core import config
from app.db import session as db
from app.services import market_data
from app.services import recommendation
from app.services import scoring
from app.services import summary
from app.core.auth import current_admin
from app.schemas import INPUT_VERSION

log = logging.getLogger("asset-management.health")

router = APIRouter()

HEALTH_CACHE_SECONDS = 2.0

STARTED_AT = time.time()

_lock = asyncio.Lock()
_last_check: tuple[float, Literal["ok", "down"]] | None = None


async def _ping_database() -> Literal["ok", "down"]:
    try:
        async with asyncio.timeout(config.DB_CONNECT_TIMEOUT):
            async with db.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        return "ok"
    except Exception as e:  # any failure means "down"; the text may hold the host
        log.warning("health: database down (%s)", type(e).__name__)
        return "down"


async def database_status() -> Literal["ok", "down"]:
    global _last_check
    async with _lock:
        if _last_check and time.monotonic() - _last_check[0] < HEALTH_CACHE_SECONDS:
            return _last_check[1]
        result = await _ping_database()
        _last_check = (time.monotonic(), result)
        return result


def reset() -> None:
    """Forget the cached database result (tests; each test may run its own event loop)."""
    global _last_check, _lock
    _last_check = None
    _lock = asyncio.Lock()


async def _checks() -> dict[str, str]:
    return {
        "database": await database_status(),
        "market_data": market_data.last_source(),
        "ai_summary": summary.status(),
    }


@router.get("/health", include_in_schema=False)
async def health() -> JSONResponse:
    checks = await _checks()
    if checks["database"] == "down":
        status, code = "down", 503
    elif checks["market_data"] == "snapshot" or checks["ai_summary"] == "cooling_down":
        status, code = "degraded", 200
    else:
        status, code = "ok", 200
    return JSONResponse(
        {"status": status, "checks": checks},
        status_code=code,
        headers={"Cache-Control": "no-store"},
    )


@router.get("/admin/status", include_in_schema=False, dependencies=[Depends(current_admin)])
async def admin_status() -> JSONResponse:
    """For the admin page. Times are since this API process started (in memory)."""
    times = market_data.last_times()
    ai = summary.last_outcomes()
    body = {
        "startedAt": datetime.fromtimestamp(STARTED_AT, UTC).isoformat(timespec="seconds"),
        "checks": await _checks(),
        "versions": {
            "scorer": scoring.VERSION,
            "recommender": recommendation.VERSION,
            "summaryPrompt": summary.PROMPT_VERSION,
            "input": INPUT_VERSION,
        },
        "marketData": {"lastLiveAt": times["last_live_at"], "lastFallbackAt": times["last_fallback_at"]},
        "aiSummary": {
            "keySet": bool(os.environ.get("OPENROUTER_API_KEY")),
            "model": summary.MODEL,
            "lastSuccessAt": ai["last_success_at"],
            "lastFailureAt": ai["last_failure_at"],
            "lastFailureKind": ai["last_failure_kind"],
        },
        # Yes/no for secrets; the rest are plain settings.
        "settings": {
            "statsTokenSet": bool(config.STATS_TOKEN),
            "authIssuer": config.AUTH_ISSUER,
            "allowedHosts": config.ALLOWED_HOSTS,
            "corsOrigins": config.CORS_ORIGINS,
        },
    }
    return JSONResponse(body, headers={"Cache-Control": "no-store"})
