"""Integration tests against the real Postgres in api/.env.

Skipped if DATABASE_URL isn't set or the database can't be reached.
Run migrations first: poetry run alembic upgrade head
"""

import asyncio
from datetime import UTC
from pathlib import Path

import asyncpg
import httpx
import pytest
from dotenv import dotenv_values
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

import scoring
from conftest import API_KEY
from db import get_session
from main import app

ENV = dotenv_values(Path(__file__).resolve().parent.parent / ".env")
URL = ENV.get("DATABASE_URL")  # what the API logs in as
OWNER_URL = ENV.get("MIGRATIONS_DATABASE_URL") or URL  # owns the table


def _unreachable() -> str | None:
    if not URL:
        return "DATABASE_URL not set in api/.env"

    async def probe() -> None:
        conn = await asyncpg.connect(URL.replace("+asyncpg", ""), timeout=3)
        await conn.close()

    try:
        asyncio.run(probe())
    except (OSError, TimeoutError) as e:  # not auth errors: a wrong password should fail loudly
        return f"database unreachable ({type(e).__name__})"
    return None


SKIP_REASON = _unreachable()
pytestmark = pytest.mark.skipif(SKIP_REASON is not None, reason=SKIP_REASON or "")

# A scored row that satisfies the assessments_scored check (migration 0002).
# A recommendation matching it (migration 0003).
RECOMMENDED = (
    ", 'recommendation_v1', "
    "'{\"profile\": \"balanced\", \"version\": \"recommendation_v1\"}'"
)
INSERT_SCORED = text(
    "INSERT INTO assessments (id, input_version, inputs, profile, scoring_version, scoring, "
    "recommendation_version, recommendation) "
    "VALUES (gen_random_uuid(), 1, '{\"test\": true}', 'balanced', 'scoring_v1', "
    "'{\"profile\": \"balanced\", \"version\": \"scoring_v1\"}'" + RECOMMENDED + ") RETURNING id"
)


def run(coro):
    return asyncio.run(coro)


async def _in_rolled_back_transaction(work, url=None):
    """Run `work(conn)` inside one transaction that is always rolled back.

    The table is immutable, so a committed test row could never be removed.
    """
    engine = create_async_engine(url or URL)
    try:
        async with engine.connect() as conn:
            outer = await conn.begin()
            try:
                return await work(conn)
            finally:
                await outer.rollback()
    finally:
        await engine.dispose()


async def _try(conn, statement, params=None) -> str:
    try:
        async with conn.begin_nested():
            await conn.execute(text(statement) if isinstance(statement, str) else statement, params)
        return "allowed"
    except DBAPIError as e:
        return str(e.orig)


async def _insert_then(statement: str, url: str | None = None) -> str:
    """Insert a scored row, then try `statement` on it (as the owner unless told otherwise).

    The triggers are tested as the owner: they must hold even for the role that could
    otherwise change anything.
    """

    async def work(conn):
        row_id = (await conn.execute(INSERT_SCORED)).scalar_one()
        return await _try(conn, statement, {"id": row_id})

    return await _in_rolled_back_transaction(work, url or OWNER_URL)


async def _count() -> int:
    engine = create_async_engine(URL)
    try:
        async with engine.connect() as conn:
            return (await conn.execute(text("SELECT count(*) FROM assessments"))).scalar_one()
    finally:
        await engine.dispose()


async def _post_and_read_back(payload: dict) -> tuple[httpx.Response, dict]:
    """POST through the real app and session, then read the stored row, all rolled back."""

    async def work(conn):
        session = AsyncSession(
            bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False
        )

        async def real_session():
            yield session

        app.dependency_overrides[get_session] = real_session
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://localhost", headers={"X-API-Key": API_KEY}
        ) as client:
            res = await client.post("/assessments", json=payload)
            got = await client.get(f"/assessments/{res.json()['id']}")
        await session.close()
        row = (
            await conn.execute(
                text(
                    "SELECT created_at, input_version, inputs, profile, scoring_version, scoring, "
                    "recommendation_version, recommendation FROM assessments WHERE id = :id"
                ),
                {"id": res.json()["id"]},
            )
        ).mappings().one()
        return res, {**row, "_get": got}

    return await _in_rolled_back_transaction(work)


def test_tests_leave_no_rows_behind(payload) -> None:
    before = run(_count())
    run(_insert_then("UPDATE assessments SET input_version = 2 WHERE id = :id"))
    run(_post_and_read_back(payload))
    assert run(_count()) == before


def test_update_is_rejected() -> None:
    err = run(_insert_then("UPDATE assessments SET input_version = 2 WHERE id = :id"))
    assert "immutable" in err and "UPDATE" in err


def test_score_cannot_be_rewritten() -> None:
    err = run(_insert_then("UPDATE assessments SET profile = 'aggressive' WHERE id = :id"))
    assert "immutable" in err and "UPDATE" in err


def test_delete_is_rejected() -> None:
    err = run(_insert_then("DELETE FROM assessments WHERE id = :id"))
    assert "immutable" in err and "DELETE" in err


def test_truncate_is_rejected() -> None:
    err = run(_insert_then("TRUNCATE assessments"))
    # Refused either way: the summaries table's foreign key blocks a plain TRUNCATE
    # before the trigger runs, and the trigger blocks the CASCADE form.
    assert "foreign key" in err or ("immutable" in err and "TRUNCATE" in err), err
    err = run(_insert_then("TRUNCATE assessments CASCADE"))
    assert "immutable" in err and "TRUNCATE" in err, err


@pytest.mark.parametrize(
    "columns, values",
    [
        ("", ""),  # no score at all
        (", profile, scoring_version", ", 'balanced', 'scoring_v1'"),  # no record
        (", profile, scoring_version, scoring", ", 'balanced', 'scoring_v1', '{}'"),  # empty record
        (  # profile column disagrees with the record
            ", profile, scoring_version, scoring",
            ", 'aggressive', 'scoring_v1', '{\"profile\": \"balanced\", \"version\": \"scoring_v1\"}'",
        ),
        (  # version column disagrees with the record
            ", profile, scoring_version, scoring",
            ", 'balanced', 'scoring_v2', '{\"profile\": \"balanced\", \"version\": \"scoring_v1\"}'",
        ),
        (  # not one of the five profiles
            ", profile, scoring_version, scoring",
            ", 'yolo', 'scoring_v1', '{\"profile\": \"yolo\", \"version\": \"scoring_v1\"}'",
        ),
    ],
)
def test_new_rows_must_carry_a_consistent_score(columns, values) -> None:
    statement = (
        f"INSERT INTO assessments (id, input_version, inputs{columns}) "
        f"VALUES (gen_random_uuid(), 1, '{{}}'{values})"
    )

    async def work(conn):
        return await _try(conn, statement)

    err = run(_in_rolled_back_transaction(work))
    assert "assessments_scored" in err


def test_post_stores_score_with_answers(payload) -> None:
    res, row = run(_post_and_read_back(payload))
    assert res.status_code == 201
    body = res.json()
    assert row["inputs"] == payload
    assert row["profile"] == body["profile"] == row["scoring"]["profile"]
    assert row["scoring_version"] == body["scoringVersion"] == scoring.VERSION
    assert body["reasons"] == scoring.explain(row["scoring"])
    binding = row["scoring"]["binding_limit"]
    assert binding is not None  # the default payload is capped by its -15% loss answer
    assert body["bindingLimit"] == {
        "code": binding["code"], "maxProfile": binding["max_profile"], "reason": binding["reason"],
    }

@pytest.mark.parametrize(
    "overrides",
    [
        {},
        {"drawdownReaction": "sell_all", "maxLoss": "-30_plus", "portfolioPreference": "C"},
        {"horizon": "lt_2y"},
        {"yearOfBirth": 1950, "monthlyContribution": 0},
    ],
)
def test_stored_row_alone_explains_the_profile(payload, overrides) -> None:
    """Six months on, re-scoring the stored answers with the stored version on the stored
    date reproduces the stored record exactly, using nothing but the row."""
    _, row = run(_post_and_read_back({**payload, **overrides}))
    scored_on = row["created_at"].astimezone(UTC).date()
    assert row["scoring"]["as_of"] == scored_on.isoformat()
    assert row["scoring_version"] == "scoring_v2"
    version = scoring.get_version(row["scoring_version"])
    again = scoring.score(scoring.Answers.from_inputs(row["inputs"]), scored_on, version)
    assert again.to_record() == row["scoring"]
    assert again.profile == row["profile"]


# --- migration 0003: the portfolio is stored with the score, and read back by GET ----------


def test_post_stores_the_portfolio_and_get_reads_it_back(payload) -> None:
    import recommendation

    res, row = run(_post_and_read_back(payload))
    assert row["recommendation_version"] == row["recommendation"]["version"] == recommendation.VERSION
    assert row["recommendation"]["profile"] == row["profile"]
    got = row["_get"]
    assert got.status_code == 200
    body = got.json()
    assert body["profile"] == res.json()["profile"]
    assert [ln["ticker"] for ln in body["portfolio"]["lines"]] == [
        ln["ticker"] for ln in row["recommendation"]["lines"]
    ]
    assert body["marketData"]["source"] == "snapshot"  # the conftest stub: no network in tests


def test_stored_portfolio_alone_reproduces_itself(payload) -> None:
    """Re-running the recommender on the stored inputs gives the stored record exactly."""
    import recommendation

    _, row = run(_post_and_read_back(payload))
    rec = row["recommendation"]
    again = recommendation.recommend(
        rec["profile"], rec["inputs"]["exclusions"], rec["inputs"]["base_currency"],
        rec["inputs"]["initial_amount"], rec["inputs"]["monthly_contribution"],
        scoring_version=rec["scoring_version"], limits=rec["inputs"]["limits"],
    )
    assert again.to_record() == rec


SCORED_COLUMNS = ", profile, scoring_version, scoring"
SCORED_VALUES = ", 'balanced', 'scoring_v1', '{\"profile\": \"balanced\", \"version\": \"scoring_v1\"}'"


@pytest.mark.parametrize(
    "columns, values",
    [
        ("", ""),  # no recommendation
        (", recommendation_version, recommendation", ", 'recommendation_v1', '{}'"),  # empty record
        (  # version column disagrees with the record
            ", recommendation_version, recommendation",
            ", 'recommendation_v2', '{\"profile\": \"balanced\", \"version\": \"recommendation_v1\"}'",
        ),
        (  # portfolio built for a different profile than the row's
            ", recommendation_version, recommendation",
            ", 'recommendation_v1', '{\"profile\": \"growth\", \"version\": \"recommendation_v1\"}'",
        ),
    ],
)
def test_new_rows_must_carry_a_consistent_portfolio(columns, values) -> None:
    statement = (
        f"INSERT INTO assessments (id, input_version, inputs{SCORED_COLUMNS}{columns}) "
        f"VALUES (gen_random_uuid(), 1, '{{}}'{SCORED_VALUES}{values})"
    )

    async def work(conn):
        return await _try(conn, statement)

    err = run(_in_rolled_back_transaction(work))
    assert "assessments_with_recommendation" in err


def test_models_match_the_migrations(monkeypatch) -> None:
    # Autogenerate would want to change nothing: models.py and the migrated schema agree.
    from alembic import command
    from alembic.config import Config

    monkeypatch.setenv("MIGRATIONS_DATABASE_URL", OWNER_URL)
    command.check(Config(str(Path(__file__).resolve().parent.parent / "alembic.ini")))


_SEPARATE_APP_ROLE = OWNER_URL != URL


@pytest.mark.skipif(not _SEPARATE_APP_ROLE, reason="API logs in as the owner (single DATABASE_URL)")
@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE assessments SET input_version = 2 WHERE id = :id",
        "DELETE FROM assessments WHERE id = :id",
        "TRUNCATE assessments",
        "ALTER TABLE assessments DISABLE TRIGGER USER",
        "DROP TABLE assessments",
    ],
)
def test_api_login_can_only_read_and_insert(statement) -> None:
    # Without owner rights the API can't even reach the triggers, let alone switch them off.
    err = run(_insert_then(statement, url=URL))
    assert "permission denied" in err or "must be owner" in err, err


async def _summary_then(statement: str, url: str | None = None) -> str:
    """Insert a scored row and its summary, then try `statement` on the summary."""

    async def work(conn):
        row_id = (await conn.execute(INSERT_SCORED)).scalar_one()
        await conn.execute(
            text(
                "INSERT INTO assessment_summaries (assessment_id, prompt_version, model, facts, text) "
                "VALUES (:id, 'summary_test', 'test-model', '{}', 'A summary.')"
            ),
            {"id": row_id},
        )
        return await _try(conn, statement, {"id": row_id})

    return await _in_rolled_back_transaction(work, url or OWNER_URL)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE assessment_summaries SET text = 'Something else.' WHERE assessment_id = :id",
        "DELETE FROM assessment_summaries WHERE assessment_id = :id",
        "TRUNCATE assessment_summaries",
    ],
)
def test_a_stored_summary_can_never_change(statement) -> None:
    err = run(_summary_then(statement))
    assert "immutable" in err, err


@pytest.mark.skipif(not _SEPARATE_APP_ROLE, reason="API logs in as the owner (single DATABASE_URL)")
def test_api_login_can_add_a_summary_but_not_edit_it() -> None:
    assert run(_summary_then("SELECT 1", url=URL)) == "allowed"  # insert + read work
    err = run(_summary_then("UPDATE assessment_summaries SET text = 'x' WHERE assessment_id = :id", url=URL))
    assert "permission denied" in err, err
