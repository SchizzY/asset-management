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
# A fixed test master key (32 bytes, base64). Never a real one.
os.environ["DATA_MASTER_KEY"] = "dGVzdC1tYXN0ZXIta2V5LW5vdC1mb3ItcmVhbC11c2U="

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import uuid  # noqa: E402

from app.services import events  # noqa: E402
from app.core.auth import current_user  # noqa: E402
from app.db.session import get_session  # noqa: E402
from app.main import app  # noqa: E402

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

    async def get(self, model, key, **_):
        def pk(o):
            return getattr(o, "id", None) or getattr(o, "assessment_id", None) or getattr(o, "user_id", None)

        return next((o for o in self.added if isinstance(o, model) and pk(o) == key), None)

    async def rollback(self) -> None:
        pass

    async def flush(self) -> None:
        pass

    async def execute(self, statement):
        """Without a database: the per-user lock does nothing; erasing marks the user
        (ErasedUser) and drops their key."""
        from sqlalchemy.sql import Delete, Insert

        from app.db.models import ErasedUser, UserKey

        if isinstance(statement, Insert) and statement.table.name == "erased_users":
            user = statement.compile().params["user_id"]
            if await self.get(ErasedUser, user) is None:
                self.added.append(ErasedUser(user_id=user))
        elif isinstance(statement, Delete):
            user = statement.whereclause.right.value
            self.added = [o for o in self.added if not (isinstance(o, UserKey) and o.user_id == user)]


def stored_assessment(session: FakeSession):
    """The one assessment a FakeSession holds, opened: its locked personal parts merged
    back with the user's key, as GET does. Columns plus full inputs/scoring/recommendation."""
    from types import SimpleNamespace

    from app.core import config
    from app.services import vault
    from app.db.models import Assessment, UserKey

    [row] = [o for o in session.added if isinstance(o, Assessment)]
    [key] = [o for o in session.added if isinstance(o, UserKey) and o.user_id == row.user_id]
    full = vault.open_row(row, config.DATA_KEYS.unwrap(key.user_id, key.wrapped_key, key.key_version))
    columns = ("id", "created_at", "input_version", "profile", "scoring_version",
               "recommendation_version", "user_id")
    return SimpleNamespace(**{c: getattr(row, c) for c in columns}, **full, row=row)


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
    from app.services import market_data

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
