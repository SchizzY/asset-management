"""GET /health: open without the key, short codes only, never calls Yahoo or OpenRouter."""

import asyncio
import time

import httpx
import pandas as pd
import pytest

from app.db import session as db
from app.controllers import health
from app.services import market_data
from app.services import summary
from conftest import ORIGIN
from app.db.session import make_engine
from test_db_outage import PASSWORD, closed_port, silent_server  # noqa: F401
from test_market_data import frame, old_fund

CODES = {
    "status": {"ok", "degraded", "down"},
    "database": {"ok", "down"},
    "market_data": {"live", "mixed", "snapshot", "unknown"},
    "ai_summary": {"ready", "cooling_down", "not_configured"},
}


class FakeConnection:
    def __init__(self, engine: "FakeEngine") -> None:
        self.engine = engine

    async def __aenter__(self):
        if self.engine.fail:
            raise OSError("could not connect to db.internal:5432 as asset_management")
        return self

    async def __aexit__(self, *exc) -> None:
        pass

    async def execute(self, statement) -> None:
        self.engine.queries.append(str(statement))


class FakeEngine:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.queries: list[str] = []

    def connect(self) -> FakeConnection:
        return FakeConnection(self)


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    health.reset()
    market_data.reset()
    monkeypatch.setattr(summary, "model_health", summary.ModelHealth())
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)

    # /health must never reach out to either provider.
    def no_yahoo(*_a, **_k):
        raise AssertionError("/health called Yahoo")

    async def no_openrouter(*_a, **_k):
        raise AssertionError("/health called OpenRouter")

    monkeypatch.setattr(market_data, "_download", no_yahoo)
    monkeypatch.setattr(httpx.AsyncClient, "post", no_openrouter)
    yield
    health.reset()
    market_data.reset()


@pytest.fixture
def database(monkeypatch) -> FakeEngine:
    engine = FakeEngine()
    monkeypatch.setattr(db, "engine", engine)
    return engine


def assert_only_codes(body: dict) -> None:
    assert set(body) == {"status", "checks"}
    assert set(body["checks"]) == {"database", "market_data", "ai_summary"}
    assert body["status"] in CODES["status"]
    for name, value in body["checks"].items():
        assert value in CODES[name], (name, value)


def test_healthy(anon, database) -> None:
    res = anon.get("/health")
    assert res.status_code == 200
    assert res.json() == {
        "status": "ok",
        "checks": {"database": "ok", "market_data": "unknown", "ai_summary": "not_configured"},
    }
    assert res.headers["cache-control"] == "no-store"
    assert database.queries == ["SELECT 1"]


def test_database_down_gives_503(anon, monkeypatch) -> None:
    monkeypatch.setattr(db, "engine", FakeEngine(fail=True))
    res = anon.get("/health")
    assert res.status_code == 503
    assert res.json()["status"] == "down"
    assert res.json()["checks"]["database"] == "down"
    assert_only_codes(res.json())


@pytest.mark.parametrize("server", ["silent_server", "closed_port"])
def test_real_engine_against_dead_database(server, request, anon, monkeypatch, caplog) -> None:
    """Refused or silent, the real engine reports down within the connect timeout,
    and nothing about the connection reaches the response or the log."""
    port = request.getfixturevalue(server)
    monkeypatch.setattr(
        db, "engine",
        make_engine(f"postgresql+asyncpg://asset_management:{PASSWORD}@127.0.0.1:{port}/asset_management",
                    connect_timeout=0.5, command_timeout=0.5, pool_timeout=0.5),
    )
    from app.core import config

    monkeypatch.setattr(config, "DB_CONNECT_TIMEOUT", 1)
    started = time.monotonic()
    res = anon.get("/health")
    assert time.monotonic() - started < 2.5
    assert res.status_code == 503
    assert_only_codes(res.json())
    for leak in (PASSWORD, "postgresql", "127.0.0.1", f":{port}", "asset_management:", "Error", "refused"):
        assert leak not in res.text
    for leak in (PASSWORD, "postgresql", "127.0.0.1", f":{port}", "asset_management:"):
        assert leak not in caplog.text  # the log names the exception type only


def test_no_leaks_in_response(anon, monkeypatch) -> None:
    monkeypatch.setattr(db, "engine", FakeEngine(fail=True))
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-secret-value")
    res = anon.get("/health")
    assert_only_codes(res.json())
    for leak in ("db.internal", "5432", "asset_management", "could not connect", "OSError",
                 "sk-or-secret-value", "http", "openrouter", "yahoo", "version"):
        assert leak not in res.text.lower()


def test_result_is_reused_briefly(anon, database) -> None:
    for _ in range(5):
        assert anon.get("/health").status_code == 200
    assert len(database.queries) == 1


def test_concurrent_checks_share_one_query(database) -> None:
    async def many() -> list[str]:
        return await asyncio.gather(*(health.database_status() for _ in range(20)))

    assert asyncio.run(many()) == ["ok"] * 20
    assert len(database.queries) == 1


# ---- market data: the last attempt's outcome, never a new call ----


REAL_GET_METRICS = market_data.get_metrics  # conftest's no_network_prices replaces it


def fetch_with(monkeypatch, download, tickers=("VTI",)) -> None:
    monkeypatch.setattr(market_data, "_download", download)
    asyncio.run(REAL_GET_METRICS(list(tickers)))


def closes(*tickers: str) -> pd.DataFrame:
    """_download's shape: daily closes, one column per ticker."""
    return frame({t: old_fund() for t in tickers})["Close"]


def test_market_data_live_after_a_good_fetch(anon, database, monkeypatch) -> None:
    fetch_with(monkeypatch, lambda tickers: closes("VTI", "BND"), ("VTI", "BND"))
    res = anon.get("/health").json()
    assert res == {"status": "ok", "checks": {
        "database": "ok", "market_data": "live", "ai_summary": "not_configured"}}


def test_market_data_mixed_after_a_partial_answer_is_degraded(anon, database, monkeypatch) -> None:
    fetch_with(monkeypatch, lambda tickers: closes("VTI"), ("VTI", "BND"))
    res = anon.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "degraded"
    assert res.json()["checks"]["market_data"] == "mixed"


def test_market_data_snapshot_after_an_empty_answer_is_degraded(anon, database, monkeypatch) -> None:
    fetch_with(monkeypatch, lambda tickers: pd.DataFrame())
    res = anon.get("/health").json()
    assert res["status"] == "degraded"
    assert res["checks"]["market_data"] == "snapshot"


def test_market_data_snapshot_after_a_failure_is_degraded(anon, database, monkeypatch) -> None:
    def down(tickers):
        raise ConnectionError("query1.finance.yahoo.com unreachable")

    fetch_with(monkeypatch, down)
    res = anon.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "degraded"
    assert res.json()["checks"]["market_data"] == "snapshot"
    assert "yahoo" not in res.text


def test_market_data_snapshot_during_cooldown(anon, database, monkeypatch) -> None:
    fetch_with(monkeypatch, lambda tickers: closes("VTI"))
    assert anon.get("/health").json()["checks"]["market_data"] == "live"
    monkeypatch.setattr(market_data, "_cooldown_until", time.monotonic() + 60)
    asyncio.run(REAL_GET_METRICS(["VTI", "BND"]))  # BND skipped: provider_cooldown
    assert anon.get("/health").json()["checks"]["market_data"] == "snapshot"


# ---- AI summary: key present, cooldown, never a call ----


def test_ai_ready_with_key(anon, database, monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    assert anon.get("/health").json() == {"status": "ok", "checks": {
        "database": "ok", "market_data": "unknown", "ai_summary": "ready"}}


def test_ai_cooling_down_after_a_failure_is_degraded(anon, database, monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")

    async def refused(*_a, **_k):
        raise httpx.ConnectError("openrouter.ai refused")

    monkeypatch.setattr(httpx.AsyncClient, "post", refused)
    assert asyncio.run(summary.generate({})) is None  # a real failure starts the cooldown
    monkeypatch.setattr(httpx.AsyncClient, "post", lambda *a, **k: pytest.fail("called"))

    res = anon.get("/health")
    assert res.json()["status"] == "degraded"
    assert res.json()["checks"]["ai_summary"] == "cooling_down"


def test_ai_ready_again_after_cooldown(anon, database, monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setattr(summary.model_health, "failed_at", time.monotonic() - summary.COOLDOWN_S - 1)
    assert anon.get("/health").json()["checks"]["ai_summary"] == "ready"


def test_ai_not_configured_is_not_degraded(anon, database) -> None:
    body = anon.get("/health").json()
    assert body["checks"]["ai_summary"] == "not_configured"
    assert body["status"] == "ok"


# ---- access: only GET /health skips the key ----


def test_health_needs_no_key_but_other_routes_do(anon, database) -> None:
    assert anon.get("/health").status_code == 200
    assert anon.get("/").status_code == 401
    assert anon.get(f"/assessments/{'0' * 8}-0000-0000-0000-{'0' * 12}").status_code == 401


@pytest.mark.parametrize("path", ["/health/", "/HEALTH", "/health/x", "/health?x=1"])
def test_only_the_exact_path_is_open(anon, database, path) -> None:
    status = anon.get(path).status_code
    assert status == (200 if path == "/health?x=1" else 401)


def test_only_get_is_open(anon, database) -> None:
    assert anon.post("/health", json={}).status_code == 401


def test_other_checks_still_apply(anon, database) -> None:
    assert anon.get("/health", headers={"Origin": "https://evil.example"}).status_code == 403
    assert anon.get("/health", headers={"Origin": ORIGIN}).status_code == 200
    assert anon.get("/health", headers={"Host": "evil.example"}).status_code == 400
