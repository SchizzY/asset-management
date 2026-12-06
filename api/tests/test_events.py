"""The event log: what gets recorded, what never does, and that a failure is swallowed.

Rows are captured by the recorded_events fixture (conftest); the database side
(insert-only, the CHECKs, the real insert) is in test_db.py.
"""

import asyncio
import importlib.util
import logging
import uuid
from pathlib import Path

import pytest

from app.services import events
from app.services import summary
from conftest import REAL_INSERT

VISIT = "6f1c2a0e-3b7d-4c4e-9a52-0d6b1f0f7e11"
MIGRATION = Path(__file__).resolve().parent.parent / "migrations/versions/0005_events.py"


def _of(rows, kind):
    return [r for r in rows if r.type == kind]


# ---------- the allow-list ----------


def test_type_list_matches_the_migration_check() -> None:
    spec = importlib.util.spec_from_file_location("m0005", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert set(module.TYPES) == events.TYPES
    assert events.BROWSER_TYPES < events.TYPES


def test_unknown_type_is_dropped_not_raised(recorded_events, caplog) -> None:
    with caplog.at_level(logging.WARNING, "asset-management.events"):
        asyncio.run(events.record("answers_dumped"))
    assert recorded_events == []
    assert "not recorded" in caplog.text


def test_only_codes_are_accepted_as_data(recorded_events) -> None:
    asyncio.run(events.record("submitted", profile={"yearOfBirth": 1985}))
    asyncio.run(events.record("submitted", profile=["x"]))
    assert recorded_events == []


# ---------- a failed write never breaks anything ----------


def test_failed_write_is_logged_at_warning_and_swallowed(monkeypatch, caplog) -> None:
    async def boom(row):
        raise OSError("connection refused to secret-host:5432 password=hunter2")

    monkeypatch.setattr(events, "_insert", boom)
    with caplog.at_level(logging.WARNING, "asset-management.events"):
        asyncio.run(events.record("submitted", profile="balanced"))  # does not raise
    assert "event submitted not recorded (OSError)" in caplog.text
    assert "secret-host" not in caplog.text and "hunter2" not in caplog.text


def test_slow_write_is_cut_off(monkeypatch, caplog) -> None:
    async def hang(row):
        await asyncio.sleep(60)

    monkeypatch.setattr(events, "_insert", hang)
    monkeypatch.setattr(events, "TIMEOUT_S", 0.05)
    with caplog.at_level(logging.WARNING, "asset-management.events"):
        asyncio.run(events.record("market_data", source="live"))
    assert "(TimeoutError)" in caplog.text


def test_real_writer_with_no_database_is_swallowed(monkeypatch, caplog) -> None:
    # The unit-test DATABASE_URL points at a closed port: the genuine failure path.
    monkeypatch.setattr(events, "_insert", REAL_INSERT)
    with caplog.at_level(logging.WARNING, "asset-management.events"):
        asyncio.run(events.record("submitted", profile="balanced"))
    assert "event submitted not recorded" in caplog.text


def test_submit_succeeds_even_if_the_event_write_fails(client, payload, monkeypatch) -> None:
    async def boom(row):
        raise RuntimeError("events table missing")

    monkeypatch.setattr(events, "_insert", boom)
    res = client.post("/assessments", json=payload)
    assert res.status_code == 201


# ---------- what each path records ----------


def test_submit_records_profile_and_binding_limit_only(client, payload, recorded_events) -> None:
    res = client.post("/assessments", json=payload, headers={"X-Visit-Id": VISIT})
    assert res.status_code == 201
    [row] = _of(recorded_events, "submitted")
    assert row.assessment_id is None  # never tied to a record, so never to a person
    assert str(row.visit_id) == VISIT
    assert row.data == {"profile": res.json()["profile"], "binding_limit": "loss_up_to_15"}


def test_bad_visit_header_is_ignored(client, payload, recorded_events) -> None:
    assert client.post("/assessments", json=payload, headers={"X-Visit-Id": "nope"}).status_code == 201
    [row] = _of(recorded_events, "submitted")
    assert row.visit_id is None


def test_rejected_submit_records_its_status_and_nothing_submitted(client, payload, recorded_events) -> None:
    res = client.post(
        "/assessments", json={**payload, "yearOfBirth": "1985", "notes": "my secret"},
        headers={"X-Visit-Id": VISIT},
    )
    assert res.status_code == 422
    [row] = recorded_events
    assert (row.type, row.data, str(row.visit_id)) == ("submit_failed", {"status": 422}, VISIT)


def test_database_down_on_submit_records_503(client, payload, recorded_events, fake_session) -> None:
    async def down():
        raise OSError("refused")

    fake_session.commit = down
    res = client.post("/assessments", json=payload)
    assert res.status_code == 503
    assert [(r.type, r.data) for r in recorded_events] == [("submit_failed", {"status": 503})]


def test_other_routes_dont_record_submit_failures(client, recorded_events) -> None:
    assert client.post("/events", json={"type": "nope"}).status_code == 422
    assert recorded_events == []


def test_reading_a_result_records_the_market_data_source(client, payload, recorded_events) -> None:
    created = client.post("/assessments", json=payload).json()
    assert client.get(f"/assessments/{created['id']}").status_code == 200
    [row] = _of(recorded_events, "market_data")
    assert row.data == {"source": "snapshot"}  # conftest: prices from snapshot.json


@pytest.mark.parametrize(
    "outcome, kind, data",
    [
        ("no model", "summary_unavailable", {}),
        ("bad answer", "summary_rejected", {"reason": "advice_wording"}),
        ("good answer", "summary_shown", {}),
    ],
)
def test_summary_outcomes(client, payload, recorded_events, monkeypatch, outcome, kind, data) -> None:
    text = {
        "no model": None,
        "bad answer": "You should buy more.",
        "good answer": "Your profile is balanced.",
    }[outcome]

    async def fake_generate(given):
        return text

    monkeypatch.setattr(summary, "generate", fake_generate)
    created = client.post("/assessments", json=payload).json()
    client.get(f"/assessments/{created['id']}/summary")
    rows = [r for r in recorded_events if r.type.startswith("summary_")]
    assert [(r.type, r.data) for r in rows] == [(kind, data)]


def test_a_stored_summary_counts_as_shown_each_time(client, payload, recorded_events, monkeypatch) -> None:
    async def fake_generate(given):
        return "Your profile is balanced."

    monkeypatch.setattr(summary, "generate", fake_generate)
    created = client.post("/assessments", json=payload).json()
    client.get(f"/assessments/{created['id']}/summary")
    client.get(f"/assessments/{created['id']}/summary")
    assert [r.type for r in recorded_events if r.type.startswith("summary_")] == ["summary_shown"] * 2


@pytest.mark.parametrize(
    "problem, category",
    [
        ("empty", "empty"),
        ("too long", "too_long"),
        ("advice wording", "advice_wording"),
        ("number not in the facts: 12.5", "unknown_number"),
        ("unknown ticker-like word: ABCD", "unknown_ticker"),
        ("something new", "other"),
    ],
)
def test_reject_reason_is_a_category_never_the_text(problem, category) -> None:
    assert summary.reject_category(problem) == category


# ---------- POST /events (the browser's steps, via the Next server) ----------


@pytest.mark.parametrize(
    "body, data",
    [
        ({"type": "questionnaire_started", "visitId": VISIT}, {}),
        ({"type": "step_completed", "visitId": VISIT, "part": "B"}, {"part": "B"}),
        ({"type": "review_opened", "visitId": VISIT}, {}),
    ],
)
def test_browser_event_is_recorded(client, recorded_events, body, data) -> None:
    res = client.post("/events", json=body)
    assert res.status_code == 204
    [row] = recorded_events
    assert (row.type, str(row.visit_id), row.data) == (body["type"], VISIT, data)


@pytest.mark.parametrize(
    "body",
    [
        {"type": "submitted", "visitId": VISIT},  # server-side only
        {"type": "summary_shown", "visitId": VISIT},
        {"type": "whatever", "visitId": VISIT},
        {"type": "questionnaire_started"},  # no visit
        {"type": "questionnaire_started", "visitId": "not-a-uuid"},
        {"type": "step_completed", "visitId": VISIT},  # no part
        {"type": "step_completed", "visitId": VISIT, "part": "D"},
        {"type": "review_opened", "visitId": VISIT, "part": "A"},  # part on the wrong type
        {"type": "review_opened", "visitId": VISIT, "notes": "hello"},  # anything extra
    ],
)
def test_browser_event_outside_the_allow_list_is_refused(client, recorded_events, body) -> None:
    assert client.post("/events", json=body).status_code == 422
    assert recorded_events == []


def test_events_need_the_api_key(anon) -> None:
    body = {"type": "questionnaire_started", "visitId": str(uuid.uuid4())}
    assert anon.post("/events", json=body).status_code == 401


def test_browser_event_write_failure_still_204(client, monkeypatch) -> None:
    async def boom(row):
        raise OSError

    monkeypatch.setattr(events, "_insert", boom)
    res = client.post("/events", json={"type": "review_opened", "visitId": VISIT})
    assert res.status_code == 204


def test_no_event_ever_carries_who_or_which_assessment(client, payload, recorded_events, monkeypatch) -> None:
    """Accounts: the event log gets no user id, email, assessment id or typed text."""
    from conftest import TEST_USER
    from app.services import summary

    async def fake_generate(_facts):
        return None

    monkeypatch.setattr(summary, "generate", fake_generate)
    created = client.post(
        "/assessments", json={**payload, "notes": "my typed note"}, headers={"X-Visit-Id": VISIT}
    ).json()
    client.get(f"/assessments/{created['id']}")
    client.get(f"/assessments/{created['id']}/summary")
    assert {r.type for r in recorded_events} >= {"submitted", "market_data", "summary_unavailable"}
    for row in recorded_events:
        assert row.assessment_id is None
        text = repr((row.type, row.visit_id, row.data))
        assert TEST_USER not in text and created["id"] not in text and "typed note" not in text
