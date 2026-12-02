"""Async SQLAlchemy engine and per-request sessions."""

import asyncio
from collections.abc import AsyncIterator

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

import config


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
    return engine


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


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session per request, rolled back on error."""
    async with SessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
