import os

# Settings are read at import time, so set them before importing the app.
API_KEY = "test-key-" + "x" * 32
ORIGIN = "http://localhost:3000"
os.environ["API_KEY"] = API_KEY
os.environ["CORS_ORIGINS"] = ORIGIN
# Unit tests never connect; the engine is lazy. Real-DB tests live in test_db.py.
os.environ["DATABASE_URL"] = "postgresql+asyncpg://unit:unit@127.0.0.1:1/unit"
# Token checks: test_auth.py serves its own keys instead of fetching these.
ISSUER = "http://localhost:3000"
os.environ["AUTH_JWKS_URL"] = "http://127.0.0.1:1/api/auth/jwks"
os.environ["AUTH_ISSUER"] = ISSUER
os.environ["AUTH_AUDIENCE"] = "asset-management-api"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import uuid  # noqa: E402

import events  # noqa: E402
from auth import current_user  # noqa: E402
from db import get_session  # noqa: E402
from main import app  # noqa: E402

# The real event writer, kept before the recorded_events fixture swaps it out.
REAL_INSERT = events._insert


class FakeSession:
    """Stands in for AsyncSession in unit tests; records what would be inserted."""

    def __init__(self) -> None:
        self.added: list = []
        self.committed = False

    def add(self, obj) -> None:
        if hasattr(type(obj), "id"):
            obj.id = obj.id or uuid.uuid4()
        self.added.append(obj)

    async def commit(self) -> None:
        self.committed = True

    async def get(self, model, key):
        def pk(o):
            return getattr(o, "id", None) or getattr(o, "assessment_id", None)

        return next((o for o in self.added if isinstance(o, model) and pk(o) == key), None)

    async def rollback(self) -> None:
        pass


@pytest.fixture(autouse=True)
def fake_session():
    session = FakeSession()

    async def override():
        yield session

    app.dependency_overrides[get_session] = override
    yield session
    app.dependency_overrides.pop(get_session, None)


# The signed-in user in unit tests; test_auth.py checks real tokens.
TEST_USER = "unitTestUser0000000000000000000a"


@pytest.fixture(autouse=True)
def signed_in(request):
    """Every unit test runs as TEST_USER, unless the module tests the token itself."""
    if request.module.__name__.endswith("test_auth"):
        yield
        return
    app.dependency_overrides[current_user] = lambda: TEST_USER
    yield
    app.dependency_overrides.pop(current_user, None)


@pytest.fixture(autouse=True)
def no_network_prices(request, monkeypatch):
    """API tests never call Yahoo: prices come from snapshot.json, as when it's down.
    test_market_data.py tests get_metrics itself, with its own fakes."""
    import market_data

    if request.module.__name__.endswith("test_market_data"):
        return

    async def snapshot_only(tickers):
        md = market_data
        by_ticker = {t: md.from_snapshot(t, "provider_cooldown") for t in dict.fromkeys(tickers)}
        return md.MarketData(md._overall(by_ticker), md._now(), md._snapshot()[0], by_ticker)

    monkeypatch.setattr(market_data, "get_metrics", snapshot_only)


@pytest.fixture(autouse=True)
def recorded_events(monkeypatch) -> list:
    """Events are captured here instead of written (the unit tests have no database).
    Tests of the real writer put REAL_INSERT back."""
    rows: list = []

    async def capture(row) -> None:
        rows.append(row)

    monkeypatch.setattr(events, "_insert", capture)
    return rows


@pytest.fixture
def client() -> TestClient:
    return TestClient(app, base_url="http://localhost", headers={"X-API-Key": API_KEY})


@pytest.fixture
def anon() -> TestClient:
    """A caller without the key: curl, a script, or a browser."""
    return TestClient(app, base_url="http://localhost")


@pytest.fixture
def payload() -> dict:
    return {
        "yearOfBirth": 1985,
        "horizon": "10y_plus",
        "initialAmount": 25000,
        "monthlyContribution": 500.5,
        "emergencyFund": "6m_plus",
        "incomeStability": "salaried",
        "liquidNetWorthShare": "25_50",
        "withdrawalExpected": "no",
        "primaryGoal": "balanced_growth",
        "drawdownReaction": "hold",
        "maxLoss": "-15",
        "portfolioPreference": "B",
        "experience": "funds_only",
        "baseCurrency": "AED",
        "exclusions": ["no_crypto", "esg_preference"],
        "notes": None,
    }
