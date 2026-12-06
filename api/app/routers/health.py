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
                "market_data": "live" | "mixed" | "snapshot" | "unknown",
                "ai_summary": "ready" | "cooling_down" | "not_configured"}}

market_data is what customers got on the last attempt to reach Yahoo: "live" if
every ticker asked for got live figures, "mixed" if only some did, "snapshot" if
none did (error, timeout, empty answer or cooldown), "unknown" before any attempt.

status is "down" (HTTP 503) only when the database is; "degraded" (200) when any
figures came from the snapshot ("mixed" or "snapshot") or the AI summary is cooling
down after a failure; otherwise "ok" (200). A missing AI key is a choice, not a fault.

GET / answers a fixed hello (a quick "is it up" by hand; it needs the API key).

GET /admin/status is the admin page's richer view: the same checks plus versions,
when Yahoo and the AI model last answered or failed, and non-secret settings
(whether a key is set, never its value). It needs the API key and an admin token
(auth.current_admin), and like /health it never calls Yahoo or OpenRouter.
"""

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.controllers import health as controller
from app.core.auth import current_admin

router = APIRouter()


@router.get("/")
def hello() -> dict[str, str]:
    return {"message": "Hello, world"}


@router.get("/health", include_in_schema=False)
async def health() -> JSONResponse:
    return await controller.health()


@router.get("/admin/status", include_in_schema=False, dependencies=[Depends(current_admin)])
async def admin_status() -> JSONResponse:
    """For the admin page. Times are since this API process started (in memory)."""
    return await controller.admin_status()
