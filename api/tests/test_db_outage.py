"""When Postgres is down or stuck, the API answers 503 quickly instead of hanging.

These run the real session dependency and asyncpg against stand-in servers,
so no database is needed.
"""

import asyncio
import logging
import socket
import threading
import time
from collections.abc import Generator

import pytest
from sqlalchemy import exc as sa_exc
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db.session import deadline, get_session, make_engine
from app.main import app

PASSWORD = "s3cret-pw"


@pytest.fixture
def silent_server() -> Generator[int, None, None]:
    """Accepts TCP connections and never replies, like a hung or overloaded Postgres."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    held: list[socket.socket] = []
    stop = threading.Event()

    def accept() -> None:
        sock.settimeout(0.1)
        while not stop.is_set():
            try:
                held.append(sock.accept()[0])
            except TimeoutError:
                pass

    thread = threading.Thread(target=accept, daemon=True)
    thread.start()
    yield sock.getsockname()[1]
    stop.set()
    thread.join()
    for conn in held:
        conn.close()
    sock.close()


@pytest.fixture
def closed_port() -> int:
    """A local port with nothing listening (connection refused)."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def use_database(port: int) -> None:
    """Point the real session dependency at a database on this port, with short timeouts."""
    engine = make_engine(
        f"postgresql+asyncpg://asset-management:{PASSWORD}@127.0.0.1:{port}/asset-management",
        connect_timeout=0.5,
        command_timeout=0.5,
        pool_timeout=0.5,
    )
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def real_session():
        async with sessions() as session:
            yield session

    app.dependency_overrides[get_session] = real_session


@pytest.mark.parametrize("server", ["silent_server", "closed_port"])
def test_unavailable_database_gives_quick_503(server, request, client, payload, caplog) -> None:
    caplog.set_level(logging.INFO, logger="asset-management")
    use_database(request.getfixturevalue(server))

    started = time.monotonic()
    res = client.post("/assessments", json=payload)
    elapsed = time.monotonic() - started

    assert res.status_code == 503
    assert res.json() == {"detail": "Service temporarily unavailable."}
    assert res.headers["retry-after"] == "5"
    assert elapsed < 3, f"took {elapsed:.1f}s; the timeouts aren't being applied"
    assert "database unavailable on POST /assessments -> 503" in caplog.text
    # Connection details stay out of the response and the log.
    for leak in (PASSWORD, "postgresql", "asset-management:"):
        assert leak not in res.text
        assert leak not in caplog.text


def test_default_timeouts_fit_inside_the_proxy_timeout() -> None:
    from app.core import config

    next_proxy_timeout = 10  # AbortSignal.timeout in web/src/app/api/assessments/route.ts
    # The request deadline must end things before the proxy gives up, and must
    # leave room for a normal reconnect plus one slow query.
    assert config.DB_REQUEST_TIMEOUT < next_proxy_timeout
    assert config.DB_CONNECT_TIMEOUT + config.DB_COMMAND_TIMEOUT <= config.DB_REQUEST_TIMEOUT


# ---- Against the real dev database (skipped when it isn't reachable) ----

from pathlib import Path  # noqa: E402

from dotenv import dotenv_values  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

REAL_URL = dotenv_values(Path(__file__).parent.parent / ".env").get("DATABASE_URL")


class FreezableProxy:
    """TCP proxy in front of Postgres that can go silent, like a network blackhole.

    Frozen: bytes stop flowing on open connections and new ones are accepted but
    never answered. Nothing is refused or closed, so only timeouts can notice.
    """

    def __init__(self, host: str, port: int) -> None:
        self.upstream = (host, port)
        self.frozen = threading.Event()
        self.stop = threading.Event()
        self.sockets: list[socket.socket] = []
        self.server = socket.create_server(("127.0.0.1", 0))
        self.server.settimeout(0.1)
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while not self.stop.is_set():
            try:
                client, _ = self.server.accept()
            except TimeoutError:
                continue
            self.sockets.append(client)
            if self.frozen.is_set():
                continue  # hold it open, say nothing
            upstream = socket.create_connection(self.upstream, timeout=3)
            self.sockets.append(upstream)
            for a, b in ((client, upstream), (upstream, client)):
                threading.Thread(target=self._pump, args=(a, b), daemon=True).start()

    def _pump(self, src: socket.socket, dst: socket.socket) -> None:
        src.settimeout(0.1)
        while not self.stop.is_set():
            if self.frozen.is_set():
                time.sleep(0.05)
                continue
            try:
                data = src.recv(65536)
            except TimeoutError:
                continue
            except OSError:
                return
            if not data:
                return
            try:
                dst.sendall(data)
            except OSError:
                return

    def close(self) -> None:
        self.stop.set()
        for s in [self.server, *self.sockets]:
            s.close()


def _reachable(url: str | None) -> bool:
    if not url:
        return False
    u = make_url(url)
    try:
        socket.create_connection((u.host, u.port or 5432), timeout=2).close()
        return True
    except OSError:
        return False


@pytest.mark.skipif(not _reachable(REAL_URL), reason="dev database not reachable")
def test_database_going_silent_mid_connection_fails_fast_then_recovers() -> None:
    """The case a connect timeout misses: a pooled connection whose server goes quiet.

    Per-query timeouts alone don't end this (asyncpg's cancel request never
    completes and the pool's connection check waits on it), so the request
    deadline has to, and the abort hook has to drop the connection without
    waiting. If either is missing, the 15 s guard fails the test.
    """
    from app.core import config

    real = make_url(REAL_URL)
    proxy = FreezableProxy(real.host, real.port or 5432)
    engine = make_engine(
        real.set(host="127.0.0.1", port=proxy.port).render_as_string(hide_password=False),
        connect_timeout=1,
        command_timeout=1,
        pool_timeout=1,
    )

    async def select_one() -> None:
        async with engine.connect() as conn:  # read-only: nothing is written
            await conn.execute(text("select 1"))

    async def scenario() -> float:
        await select_one()  # leaves a warm connection in the pool
        proxy.frozen.set()
        started = time.monotonic()
        with pytest.raises((TimeoutError, OSError, sa_exc.DBAPIError)):
            async with asyncio.timeout(15):  # guard: fail rather than hang the suite
                async with deadline():
                    await select_one()
        stuck = time.monotonic() - started
        proxy.frozen.clear()
        await select_one()  # the pool recovers on its own
        await engine.dispose()
        return stuck

    config_timeout = config.DB_REQUEST_TIMEOUT
    config.DB_REQUEST_TIMEOUT = 2
    try:
        stuck = asyncio.run(scenario())
    finally:
        config.DB_REQUEST_TIMEOUT = config_timeout
        proxy.close()
    assert stuck < 3, f"took {stuck:.1f}s to fail"


def test_request_deadline_gives_503(client, payload, fake_session, monkeypatch) -> None:
    """Backstop: if database work outlasts DB_REQUEST_TIMEOUT for any reason, answer 503."""
    from app.core import config

    monkeypatch.setattr(config, "DB_REQUEST_TIMEOUT", 0.2)

    async def stuck_commit() -> None:
        await asyncio.sleep(30)

    fake_session.commit = stuck_commit
    started = time.monotonic()
    res = client.post("/assessments", json=payload)
    assert res.status_code == 503
    assert time.monotonic() - started < 2
