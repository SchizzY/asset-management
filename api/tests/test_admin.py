"""Admin access (CAP-30): the admin token, GET /admin/status, and admins on /stats.

Tokens are signed with test_auth's local key and served from its fake JWKS."""

import asyncio
import json

import httpx
import jwt
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.core import auth
from app.core import config
from app.controllers import health
from app.services import market_data
from app.services import summary
from conftest import API_KEY
from test_auth import OTHER_KEY, fake_jwks, token  # noqa: F401 (fixture)
from test_stats import TOKEN as STATS_TOKEN
from test_stats import stats_on  # noqa: F401 (fixture)

ADMIN = "AdminAdminAdminAdminAdminAdmin12"
OPENROUTER_KEY = "sk-or-test-" + "s" * 40


def admin_token(**kw) -> str:
    return token(sub=ADMIN, aud="asset-management-admin", **kw)


def bearer(t: str) -> dict:
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    health.reset()
    market_data.reset()
    monkeypatch.setattr(summary, "_failed_at", None)
    monkeypatch.setattr(summary, "_last_success_at", None)
    monkeypatch.setattr(summary, "_last_failure", None)

    async def db_ok():
        return "ok"

    monkeypatch.setattr(health, "_ping_database", db_ok)
    yield
    health.reset()
    market_data.reset()


# ---------- the admin token ----------

probe = FastAPI()


@probe.get("/customer")
async def customer(user: str = Depends(auth.current_user)) -> dict:
    return {"user": user}


@probe.get("/admin")
async def admin(user: str = Depends(auth.current_admin)) -> dict:
    return {"user": user}


def test_an_admin_token_is_not_a_customer_token_and_back() -> None:
    c = TestClient(probe)
    assert c.get("/admin", headers=bearer(admin_token())).json() == {"user": ADMIN}
    assert c.get("/customer", headers=bearer(admin_token())).status_code == 401
    assert c.get("/admin", headers=bearer(token())).status_code == 403


@pytest.mark.parametrize(
    "bad",
    [
        lambda: admin_token(key=OTHER_KEY),
        lambda: admin_token(exp_in=-60),
        lambda: admin_token(iss="http://evil.example"),
        lambda: admin_token(drop=("sub",)),
        lambda: "not-a-token",
    ],
)
def test_a_bad_admin_token_is_403(bad) -> None:
    assert TestClient(probe).get("/admin", headers=bearer(bad())).status_code == 403


def test_no_admin_token_is_403() -> None:
    c = TestClient(probe)
    assert c.get("/admin").status_code == 403
    assert c.get("/admin", headers={"Authorization": "Basic eDp5"}).status_code == 403


# ---------- GET /admin/status ----------


def test_status_needs_the_api_key(anon) -> None:
    assert anon.get("/admin/status", headers=bearer(admin_token())).status_code == 401


def test_status_needs_an_admin_token(client) -> None:
    assert client.get("/admin/status").status_code == 403
    assert client.get("/admin/status", headers=bearer(token())).status_code == 403


def test_status_for_an_admin(client, monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", OPENROUTER_KEY)
    monkeypatch.setattr(config, "STATS_TOKEN", STATS_TOKEN)
    res = client.get("/admin/status", headers=bearer(admin_token()))
    assert res.status_code == 200
    assert res.headers["cache-control"] == "no-store"
    body = res.json()
    assert body["checks"] == {"database": "ok", "market_data": "unknown", "ai_summary": "ready"}
    assert body["versions"] == {
        "scorer": "scoring_v2",
        "recommender": "recommendation_v1",
        "summaryPrompt": summary.PROMPT_VERSION,
        "input": 1,
    }
    assert body["aiSummary"]["keySet"] is True
    assert body["aiSummary"]["lastSuccessAt"] is None
    assert body["settings"]["statsTokenSet"] is True
    assert body["settings"]["authIssuer"] == config.AUTH_ISSUER
    # Yes/no only: no secret's value anywhere in the answer.
    text = json.dumps(body)
    for secret in (OPENROUTER_KEY, STATS_TOKEN, API_KEY, config.DATABASE_URL):
        assert secret not in text


def test_status_without_keys(client, monkeypatch) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(config, "STATS_TOKEN", "")
    body = client.get("/admin/status", headers=bearer(admin_token())).json()
    assert body["aiSummary"]["keySet"] is False
    assert body["checks"]["ai_summary"] == "not_configured"
    assert body["settings"]["statsTokenSet"] is False


def test_ai_outcomes_are_recorded(monkeypatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", OPENROUTER_KEY)

    async def fails(*_a, **_k):
        raise httpx.ConnectTimeout("secret detail")

    monkeypatch.setattr(httpx.AsyncClient, "post", fails)
    assert asyncio.run(summary.generate({})) is None
    out = summary.last_outcomes()
    assert out["last_failure_kind"] == "ConnectTimeout"
    assert out["last_failure_at"] and out["last_success_at"] is None

    monkeypatch.setattr(summary, "_failed_at", None)

    async def answers(*_a, **_k):
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Fine."}}]},
            request=httpx.Request("POST", summary.OPENROUTER_URL),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", answers)
    assert asyncio.run(summary.generate({})) == "Fine."
    assert summary.last_outcomes()["last_success_at"]


# ---------- /stats for admins ----------


def test_an_admin_gets_stats_without_the_token(client, stats_on, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(config, "STATS_TOKEN", "")
    assert client.get("/stats", headers=bearer(admin_token())).status_code == 200


def test_a_customer_token_does_not_open_stats(client, stats_on) -> None:  # noqa: F811
    assert client.get("/stats", headers=bearer(token())).status_code == 403
    # A bad bearer isn't rescued by a right stats token.
    headers = {**bearer(token()), "X-Stats-Token": STATS_TOKEN}
    assert client.get("/stats", headers=headers).status_code == 403


def test_the_stats_token_still_works(client, stats_on) -> None:  # noqa: F811
    assert client.get("/stats", headers={"X-Stats-Token": STATS_TOKEN}).status_code == 200


def test_admin_token_is_never_logged(client, caplog) -> None:
    bad = admin_token(key=OTHER_KEY)
    client.get("/admin/status", headers=bearer(bad))
    assert bad not in caplog.text
    assert jwt.get_unverified_header(bad)  # sanity: it is a token
