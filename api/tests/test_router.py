from datetime import UTC, datetime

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
