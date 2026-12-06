"""The health checks behind GET /health and GET /admin/status (routers/health.py
explains both): the cached database ping, provider states and the admin view."""

import asyncio
import logging
import os
import time
from datetime import UTC, datetime
from typing import Literal

from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core import config
from app.db import session as db
from app.schemas import INPUT_VERSION
from app.services import market_data, recommendation, scoring, summary

log = logging.getLogger("asset-management.health")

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


async def health() -> JSONResponse:
    checks = await _checks()
    if checks["database"] == "down":
        status, code = "down", 503
    elif checks["market_data"] in ("mixed", "snapshot") or checks["ai_summary"] == "cooling_down":
        status, code = "degraded", 200
    else:
        status, code = "ok", 200
    return JSONResponse(
        {"status": status, "checks": checks},
        status_code=code,
        headers={"Cache-Control": "no-store"},
    )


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
