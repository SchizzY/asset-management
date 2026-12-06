"""Async SQLAlchemy engine and per-request sessions."""

import asyncio
import logging
from collections.abc import AsyncGenerator

from fastapi import Depends
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core import config
from app.core.auth import current_user

log = logging.getLogger("asset-management.db")


def make_engine(
    url: str,
    *,
    connect_timeout: float = config.DB_CONNECT_TIMEOUT,
    command_timeout: float = config.DB_COMMAND_TIMEOUT,
    pool_timeout: float = config.DB_POOL_TIMEOUT,
) -> AsyncEngine:
    engine = create_async_engine(
        url,
        pool_size=5,
        max_overflow=5,
        pool_timeout=pool_timeout,
        pool_pre_ping=True,  # drop dead connections (e.g. after the DB VM restarts)
        pool_recycle=1800,
        connect_args={
            "timeout": connect_timeout,  # asyncpg: connecting, including the handshake
            "command_timeout": command_timeout,  # asyncpg: each query, including pre-ping
            # Postgres-side limit too, so a stuck query is cancelled on the server
            # rather than left running after we give up on it.
            "server_settings": {"statement_timeout": str(int(command_timeout * 1000))},
        },
    )
    event.listen(engine.sync_engine, "invalidate", _abort_connection)
    event.listen(engine.sync_engine, "connect", _refuse_privileged_login)
    return engine


class PrivilegedLogin(RuntimeError):
    """The API is logged in as a role that row-level security doesn't apply to."""


# True if this login would bypass row-level security: a superuser, a BYPASSRLS role,
# or the owner of the tables (or a member of the owner's role, who can become it).
_BYPASSES_RLS = """
SELECT r.rolsuper OR r.rolbypassrls OR pg_has_role(current_user, c.relowner, 'MEMBER')
FROM pg_roles r LEFT JOIN pg_class c ON c.oid = to_regclass('public.assessments')
WHERE r.rolname = current_user
"""


def _refuse_privileged_login(dbapi_connection, _record) -> None:
    """Checked on every new connection: refuse one that would see every user's rows.

    The README once suggested pointing DATABASE_URL at the owner for a quick try.
    That would silently switch row-level security off, so it's refused instead.
    """
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute(_BYPASSES_RLS)
        row = cursor.fetchone()
    finally:
        cursor.close()
    if row and row[0]:
        raise PrivilegedLogin(
            "DATABASE_URL logs in as the table owner, a superuser or a BYPASSRLS role, which "
            "row-level security doesn't apply to. Use the asset_management_app login "
            "(scripts/create_app_role.sql); the owner belongs in MIGRATIONS_DATABASE_URL."
        )


async def check_login(engine: AsyncEngine) -> None:
    """At startup: open one connection, which runs the check above.

    Raises PrivilegedLogin, so the API refuses to start. If the database can't be
    reached yet, the API still starts (health says so) and every connection made
    later is checked the same way.
    """
    try:
        async with asyncio.timeout(config.DB_CONNECT_TIMEOUT + config.DB_COMMAND_TIMEOUT):
            async with engine.connect():
                pass
    except PrivilegedLogin:
        raise
    except Exception as e:  # noqa: BLE001 - unreachable now; checked again on each connect
        log.warning("database login not checked at startup: unreachable (%s)", type(e).__name__)


def _abort_connection(dbapi_connection, _record, _exc) -> None:
    """Close a broken connection immediately instead of politely.

    When a query times out (or the request deadline cancels it), asyncpg cancels
    it on the server by opening a second connection, with no timeout. If the
    server has gone silent (not refusing, just not answering), that never
    finishes, and asyncpg's close() waits for it, so cleaning up the connection
    would hang for minutes. SQLAlchemy fires this event before closing an
    invalidated connection; terminate() drops the socket without waiting.
    """
    dbapi_connection.driver_connection.terminate()


def deadline() -> asyncio.Timeout:
    """Upper bound on one request's database work. Raises TimeoutError (-> 503)."""
    return asyncio.timeout(config.DB_REQUEST_TIMEOUT)


engine = make_engine(config.DATABASE_URL)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


def scope_to_user(session: AsyncSession, user_id: str) -> None:
    """Make every transaction on `session` run as `user_id` for row-level security.

    set_config(..., true) lasts only until the end of the current transaction, and a
    request can run several (get_summary commits, may roll back, then reads again),
    so it's set at the start of each one. Local to the transaction, it's dropped at
    COMMIT/ROLLBACK: a pooled connection never carries one user's id into the next
    request. The id is a bound parameter, never part of the SQL text.
    """

    @event.listens_for(session.sync_session, "after_begin")
    def _set_user(_session, _transaction, connection) -> None:
        connection.exec_driver_sql("SELECT set_config('app.user_id', $1, true)", (user_id,))


async def get_session(user_id: str = Depends(current_user)) -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency: one session per request, scoped to the signed-in user and
    rolled back on error. A request without a valid token gets 401 before any
    database work."""
    async with SessionLocal() as session:
        scope_to_user(session, user_id)
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def get_unscoped_session() -> AsyncGenerator[AsyncSession, None]:
    """A session with no user set, for /stats (it reads only the events table).
    Row-level security shows it no assessments at all."""
    async with SessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
