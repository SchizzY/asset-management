from datetime import UTC, datetime

import pytest

import recommendation
import scoring

def test_hello(client) -> None:
    res = client.get("/")
    assert res.status_code == 200
    assert res.json() == {"message": "Hello, world"}


def test_create_assessment(client, payload, fake_session) -> None:
    res = client.post("/assessments", json=payload)
    assert res.status_code == 201
    body = res.json()
    assert body["message"] == "assessments"
    [record] = fake_session.added
    assert body["id"] == str(record.id)
    assert fake_session.committed
    assert record.input_version == 1
    assert record.inputs == payload  # stored exactly as accepted, camelCase keys
    assert record.scoring_version == body["scoringVersion"] == scoring.VERSION == "scoring_v2"
    assert record.profile == body["profile"] == record.scoring["profile"]
    assert body["reasons"] == scoring.explain(record.scoring)


def test_score_is_stored_in_the_same_insert(client, payload, fake_session) -> None:
    client.post("/assessments", json=payload)
    [record] = fake_session.added
    expected = scoring.score(scoring.Answers.from_inputs(payload), record.created_at.date())
    assert record.scoring == expected.to_record()


def test_scored_on_server_date_not_client(client, payload, fake_session) -> None:
    before = datetime.now(UTC)
    client.post("/assessments", json=payload)
    [record] = fake_session.added
    assert before <= record.created_at <= datetime.now(UTC)
    assert record.scoring["as_of"] == record.created_at.date().isoformat()
    assert record.scoring["age"] == record.created_at.year - payload["yearOfBirth"]


def test_returns_binding_limit_and_reasons(client, payload) -> None:
    # A high scorer who would sell everything after a 20% fall.
    payload |= {"drawdownReaction": "sell_all", "maxLoss": "-30_plus", "portfolioPreference": "C",
                "primaryGoal": "aggressive_growth", "experience": "stocks_etfs"}
    body = client.post("/assessments", json=payload).json()
    assert body["profile"] == "moderately_conservative"
    assert body["bindingLimit"] == {
        "code": "sells_all",
        "maxProfile": "moderately_conservative",
        "reason": "Would sell everything after a 20% fall.",
    }
    assert body["reasons"][-1] == (
        "Capped at moderately conservative: Would sell everything after a 20% fall."
    )


def test_limit_that_fired_but_did_not_lower_is_not_a_reason(client, payload) -> None:
    # Portfolio B fires the cap at growth, but the score is already growth.
    payload |= {"maxLoss": "-30_plus", "primaryGoal": "capital_preservation"}
    body = client.post("/assessments", json=payload).json()
    assert body["profile"] == "growth"
    assert body["bindingLimit"] is None
    [reason] = body["reasons"]
    assert reason.startswith("Capacity ") and "in the growth band (57.27 to under 74.38)" in reason


def test_default_payload_is_capped_by_its_loss_answer(client, payload) -> None:
    # Scores growth, but accepting at most a 15% loss caps it at balanced.
    body = client.post("/assessments", json=payload).json()
    assert body["profile"] == "balanced"
    assert body["bindingLimit"]["code"] == "loss_up_to_15"


def test_invalid_payload_is_not_stored(client, payload, fake_session) -> None:
    res = client.post("/assessments", json={**payload, "horizon": "forever"})
    assert res.status_code == 422
    assert fake_session.added == []


# --- the portfolio, stored with the score ------------------------------------------------


def test_portfolio_is_stored_in_the_same_insert(client, payload, fake_session) -> None:
    client.post("/assessments", json=payload)
    [record] = fake_session.added
    expected = recommendation.recommend(
        record.profile, payload["exclusions"], payload["baseCurrency"],
        payload["initialAmount"], payload["monthlyContribution"],
        scoring_version=record.scoring_version,
        limits=[lim["code"] for lim in record.scoring["limits"]],
    )
    assert record.recommendation == expected.to_record()
    assert record.recommendation_version == record.recommendation["version"] == "recommendation_v1"
    assert record.recommendation["profile"] == record.profile
    assert record.recommendation["market_data"] is None  # prices are fetched on read


def test_short_horizon_gets_the_cash_heavy_portfolio(client, payload, fake_session) -> None:
    client.post("/assessments", json={**payload, "horizon": "lt_2y"})
    [record] = fake_session.added
    assert record.profile == "conservative"
    assert record.recommendation["targets_variant"] == "capital_preservation"
    assert record.recommendation["inputs"]["limits"] == ["loss_up_to_15", "prefers_portfolio_b", "short_horizon"]


# --- GET /assessments/{id} ------------------------------------------------------------


def test_get_returns_the_stored_result_with_prices(client, payload, fake_session) -> None:
    created = client.post("/assessments", json=payload).json()
    res = client.get(f"/assessments/{created['id']}")
    assert res.status_code == 200
    body = res.json()
    [record] = fake_session.added
    assert body["id"] == created["id"]
    assert body["profile"] == created["profile"] == record.profile
    assert body["reasons"] == created["reasons"]
    assert body["bindingLimit"] == created["bindingLimit"]
    p = body["portfolio"]
    assert p["version"] == "recommendation_v1" and p["baseCurrency"] == "AED"
    assert p["fxNote"] == "fx_pegged" and p["targetsVariant"] == "standard"
    assert sum(ln["weight"] for ln in p["lines"]) == pytest.approx(100)
    assert [ln["ticker"] for ln in p["lines"]] == [ln["ticker"] for ln in record.recommendation["lines"]]
    first = p["lines"][0]
    assert first["name"] and first["expenseRatioPct"] is not None and "initialAmount" in first
    md = body["marketData"]
    held = {ln["ticker"] for ln in p["lines"] if ln["ticker"]}
    assert set(md["byTicker"]) == held
    assert md["source"] == "snapshot" and md["snapshotAsOf"] == "2026-09-16"
    assert all(m["source"] == "snapshot" for m in md["byTicker"].values())
    # The web app reads exactly these keys (web/src/lib/results/types.ts).
    assert set(next(iter(md["byTicker"].values()))) == {
        "source", "reason", "lastClose", "lastCloseDate", "return1yPct", "return3yAnnualisedPct",
        "volatility1yPct", "maxDrawdown3yPct", "notes",
    }
    assert next(iter(md["byTicker"].values()))["return1yPct"] is not None


def test_get_skips_cash_held_without_a_fund(client, payload) -> None:
    created = client.post("/assessments", json={**payload, "exclusions": ["sharia_only"]}).json()
    body = client.get(f"/assessments/{created['id']}").json()
    cash = [ln for ln in body["portfolio"]["lines"] if ln["ticker"] is None]
    assert cash and all(ln["name"] is None for ln in cash)
    assert None not in body["marketData"]["byTicker"] and "null" not in body["marketData"]["byTicker"]


@pytest.mark.parametrize("bad_id", ["00000000-0000-4000-8000-000000000000", "not-a-uuid", "1"])
def test_get_unknown_or_malformed_id_is_404(client, bad_id) -> None:
    res = client.get(f"/assessments/{bad_id}")
    assert res.status_code == 404
    assert res.json() == {"detail": "Assessment not found."}


def test_get_needs_the_api_key(anon, client, payload) -> None:
    created = client.post("/assessments", json=payload).json()
    assert anon.get(f"/assessments/{created['id']}").status_code == 401
