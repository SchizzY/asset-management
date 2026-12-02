import os

# Settings are read at import time, so set them before importing the app.
API_KEY = "test-key-" + "x" * 32
ORIGIN = "http://localhost:3000"
os.environ["API_KEY"] = API_KEY
os.environ["CORS_ORIGINS"] = ORIGIN
# Unit tests never connect; the engine is lazy. Real-DB tests live in test_db.py.
os.environ["DATABASE_URL"] = "postgresql+asyncpg://unit:unit@127.0.0.1:1/unit"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import uuid  # noqa: E402

from db import get_session  # noqa: E402
from main import app  # noqa: E402


class FakeSession:
    """Stands in for AsyncSession in unit tests; records what would be inserted."""

    def __init__(self) -> None:
        self.added: list = []
        self.committed = False

    def add(self, obj) -> None:
        obj.id = obj.id or uuid.uuid4()
        self.added.append(obj)

    async def commit(self) -> None:
        self.committed = True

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
