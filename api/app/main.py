"""API entry point. Run with: poetry run uvicorn app.main:app --reload --env-file .env"""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import exc as sa_exc
from starlette.background import BackgroundTask
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.core import config
from app.core.security import HeaderGuardMiddleware
from app.db import session as db
from app.routers import assessments, health, stats
from app.schemas import AssessmentRequest
from app.services import events

# App loggers (asset-management.*) print alongside uvicorn's own log lines.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("asset-management.api")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
    await db.check_login(db.engine)  # refuses to start as the owner: RLS would be off
    yield
    await db.engine.dispose()


app = FastAPI(title="Asset Management API", lifespan=lifespan)
app.include_router(assessments.router)
app.include_router(stats.router)
app.include_router(health.router)


# Field names (camelCase aliases) the API knows. Anything else in an error location
# came from the client, e.g. an unknown key, so it is never echoed or logged.
KNOWN_FIELDS = {f.alias or name for name, f in AssessmentRequest.model_fields.items()}
UNKNOWN = "<unknown field>"


def _submit_failed(request: Request, status: int) -> BackgroundTask | None:
    """A submit_failed event, written after the response is sent, for failed submissions only."""
    if request.method != "POST" or request.url.path != "/assessments":
        return None
    visit = events.parse_visit_id(request.headers.get("x-visit-id"))
    return BackgroundTask(events.record, "submit_failed", visit_id=visit, status=status)


def _safe_loc(loc: tuple) -> list[str | int]:
    head, *rest = loc or ("body",)
    return [head if head in ("body", "query", "path", "header") else UNKNOWN] + [
        p if isinstance(p, int) or p in KNOWN_FIELDS else UNKNOWN for p in rest
    ]


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    # FastAPI's default 422 echoes the submitted values back; return only where and why.
    errors = [
        {"loc": _safe_loc(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()
    ]
    # Known field names only; submitted values and unknown keys stay out of the log.
    fields = sorted({".".join(str(p) for p in e["loc"][1:]) or "body" for e in errors})
    log.warning("rejected %s %s -> 422 invalid fields: %s",
                request.method, request.url.path, ", ".join(fields))
    return JSONResponse(
        {"detail": errors}, status_code=422, background=_submit_failed(request, 422)
    )


# Errors that mean "the database can't be reached or isn't answering" (asyncpg
# raises OSError/TimeoutError while connecting; SQLAlchemy wraps the rest).
DB_UNAVAILABLE = (
    sa_exc.OperationalError,
    sa_exc.InterfaceError,
    sa_exc.TimeoutError,  # no free pooled connection within DB_POOL_TIMEOUT
    TimeoutError,
    OSError,
)


async def database_unavailable(request: Request, exc: Exception) -> JSONResponse:
    # The exception text can include the host or connection details; log the type only.
    log.error("database unavailable on %s %s -> 503 (%s)",
              request.method, request.url.path, type(exc).__name__)
    return JSONResponse(
        {"detail": "Service temporarily unavailable."},
        status_code=503,
        headers={"Retry-After": "5"},
        # Tried after the response; with the database down it will usually be dropped.
        background=_submit_failed(request, 503),
    )


for _exc in DB_UNAVAILABLE:
    app.add_exception_handler(_exc, database_unavailable)


# Middleware added last runs first: TrustedHost -> CORS -> HeaderGuard -> routes.
# HeaderGuard sits inside CORS so its rejections still carry CORS headers and the
# browser can read them; CORS answers preflight (OPTIONS) before HeaderGuard.
app.add_middleware(
    HeaderGuardMiddleware,
    api_key=config.API_KEY,
    allowed_origins=config.CORS_ORIGINS,
    max_body_bytes=config.MAX_BODY_BYTES,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
    allow_credentials=False,
    max_age=600,
)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=config.ALLOWED_HOSTS)
