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
"""

import asyncio
import logging
import time
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

import config
import db
import market_data
import summary

log = logging.getLogger("asset-management.health")

router = APIRouter()

HEALTH_CACHE_SECONDS = 2.0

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


@router.get("/health", include_in_schema=False)
async def health() -> JSONResponse:
    checks = {
        "database": await database_status(),
        "market_data": market_data.last_source(),
        "ai_summary": summary.status(),
    }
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
