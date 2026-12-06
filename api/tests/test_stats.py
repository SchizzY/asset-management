"""GET /stats: the token guard and the arithmetic. The SQL itself runs against the
real database in test_db.py."""

from datetime import datetime

import pytest

from app.core import config
from app.services import stats

TOKEN = "stats-token-" + "y" * 32


@pytest.fixture
def stats_on(monkeypatch):
    monkeypatch.setattr(config, "STATS_TOKEN", TOKEN)
    seen = {}

    async def fake_compute(session, since):
        seen["since"] = since
        return {
            "funnel": stats.funnel({}),
            "submissions": 0,
            "profiles": [],
            "binding_limits": [],
            "summaries": {
                "total": 0, "shown": 0, "rejected": 0, "unavailable": 0,
                "shown_pct": None, "rejected_pct": None, "unavailable_pct": None,
            },
            "summary_rejections": [],
            "market_data": [],
            "submit_failures": [],
        }

    monkeypatch.setattr(stats, "compute", fake_compute)
    return seen


# ---------- the guard ----------


def test_off_without_a_token(client, monkeypatch) -> None:
    monkeypatch.setattr(config, "STATS_TOKEN", "")
    assert client.get("/stats", headers={"X-Stats-Token": ""}).status_code == 404
    assert client.get("/stats", headers={"X-Stats-Token": "anything"}).status_code == 404


@pytest.mark.parametrize("headers", [{}, {"X-Stats-Token": ""}, {"X-Stats-Token": TOKEN + "x"}])
def test_wrong_or_missing_token_is_refused(client, stats_on, headers) -> None:
    assert client.get("/stats", headers=headers).status_code == 403
    assert "since" not in stats_on  # nothing was queried


def test_right_token_without_the_api_key_is_refused(anon, stats_on) -> None:
    assert anon.get("/stats", headers={"X-Stats-Token": TOKEN}).status_code == 401


def test_right_token_gets_the_stats(client, stats_on) -> None:
    res = client.get("/stats", headers={"X-Stats-Token": TOKEN})
    assert res.status_code == 200
    body = res.json()
    assert body["days"] is None and stats_on["since"] is None  # all time
    assert [s["step"] for s in body["funnel"]] == [
        "started", "part_a", "part_b", "part_c", "review", "submitted",
    ]
    assert body["summaries"]["shownPct"] is None


def test_period_in_days(client, stats_on) -> None:
    res = client.get("/stats?days=7", headers={"X-Stats-Token": TOKEN})
    assert res.json()["days"] == 7
    since = stats_on["since"]
    assert 6.99 < (datetime.fromisoformat(res.json()["generatedAt"]) - since).total_seconds() / 86400 < 7.01


@pytest.mark.parametrize("days", ["0", "-1", "abc", "99999"])
def test_bad_period_is_refused(client, stats_on, days) -> None:
    assert client.get(f"/stats?days={days}", headers={"X-Stats-Token": TOKEN}).status_code == 422


@pytest.mark.parametrize("blank", ["", "   ", "\t\n"])
def test_blank_token_means_off(monkeypatch, client, blank) -> None:
    """docker-compose passes STATS_TOKEN="" by default: that is "off", not an error."""
    import importlib

    monkeypatch.setenv("STATS_TOKEN", blank)
    importlib.reload(config)  # must not refuse to start
    try:
        assert config.STATS_TOKEN == ""
        assert client.get("/stats", headers={"X-Stats-Token": blank}).status_code == 404
    finally:
        monkeypatch.delenv("STATS_TOKEN")
        importlib.reload(config)


def test_short_token_refuses_to_start(monkeypatch) -> None:
    import importlib

    monkeypatch.setenv("STATS_TOKEN", "short")
    with pytest.raises(RuntimeError, match="STATS_TOKEN"):
        importlib.reload(config)
    monkeypatch.delenv("STATS_TOKEN")
    importlib.reload(config)


# ---------- the arithmetic ----------


def test_funnel_drop_off() -> None:
    counts = {
        ("questionnaire_started", None): 10,
        ("step_completed", "A"): 8,
        ("step_completed", "B"): 6,
        ("step_completed", "C"): 6,
        ("review_opened", None): 5,
        ("submitted", None): 4,
    }
    assert [(s["visits"], s["drop_off_pct"]) for s in stats.funnel(counts)] == [
        (10, None), (8, 20.0), (6, 25.0), (6, 0.0), (5, 16.7), (4, 20.0),
    ]


def test_funnel_with_nothing_or_gaps() -> None:
    assert [s["drop_off_pct"] for s in stats.funnel({})] == [None] * 6
    # A visit that started before the log existed can reach a later step without
    # an earlier one: never a negative drop-off.
    gappy = stats.funnel({("step_completed", "A"): 1, ("step_completed", "B"): 3})
    assert [s["drop_off_pct"] for s in gappy][1:3] == [None, 0.0]


def test_breakdown_percentages() -> None:
    assert stats.breakdown([("balanced", 3), (None, 1)]) == [
        {"value": "balanced", "count": 3, "pct": 75.0},
        {"value": None, "count": 1, "pct": 25.0},
    ]
    assert stats.breakdown([]) == []
