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

from app.services import scoring
from conftest import API_KEY, TEST_USER
from app.db.session import get_session, scope_to_user
from app.main import app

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
# A locked personal part (migration 0007): stand-in bytes, a format version and a seal.
LOCKED_COLUMNS = ", personal, personal_key_version, sealed_sha256"
LOCKED_VALUES = ", '\\x00'::bytea, 1, sha256('test'::bytea)"
# Owned by whoever the transaction runs as (app.user_id), as the API writes it.
INSERT_SCORED = text(
    "INSERT INTO assessments (id, input_version, inputs, profile, scoring_version, scoring, "
    "recommendation_version, recommendation, user_id" + LOCKED_COLUMNS + ") "
    "VALUES (gen_random_uuid(), 1, '{}', 'balanced', 'scoring_v1', "
    "'{\"profile\": \"balanced\", \"version\": \"scoring_v1\"}'" + RECOMMENDED
    + ", current_setting('app.user_id', true)" + LOCKED_VALUES + ") RETURNING id"
)
# Users in these tests. USER_A is also who the app runs as (conftest's TEST_USER).
USER_A = TEST_USER
USER_B = "dbTestUserB00000000000000000000b"


def run(coro):
    return asyncio.run(coro)


async def as_user(conn, user_id: str | None) -> None:
    """Run the rest of the current transaction as `user_id` (None: no user)."""
    await conn.execute(text("SELECT set_config('app.user_id', :u, true)"), {"u": user_id or ""})


async def _in_rolled_back_transaction(work, url=None, user: str | None = USER_A):
    """Run `work(conn)` inside one transaction that is always rolled back, as `user`.

    The table is immutable, so a committed test row could never be removed.
    """
    engine = create_async_engine(url or URL)
    try:
        async with engine.connect() as conn:
            outer = await conn.begin()
            try:
                await as_user(conn, user)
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
    """All rows, as the owner (the API login sees only its user's)."""
    engine = create_async_engine(OWNER_URL)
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
        scope_to_user(session, TEST_USER)  # as get_session does; the app runs as TEST_USER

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
                    "SELECT id, created_at, input_version, inputs, profile, scoring_version, scoring, "
                    "recommendation_version, recommendation, user_id, personal, "
                    "personal_key_version, sealed_sha256 FROM assessments WHERE id = :id"
                ),
                {"id": res.json()["id"]},
            )
        ).mappings().one()
        return res, {**row, **await _opened(conn, row), "_stored": row, "_get": got}

    return await _in_rolled_back_transaction(work)


async def _opened(conn, row) -> dict:
    """The row's full inputs/scoring/recommendation: its locked part opened with the
    owner's data key (read from user_keys as that user), exactly as the API does."""
    from app.core import config
    from app.services import vault
    from app.db.models import Assessment

    key_row = (await conn.execute(
        text("SELECT wrapped_key, key_version FROM user_keys WHERE user_id = :u"), {"u": row["user_id"]}
    )).one()
    key = config.DATA_KEYS.unwrap(row["user_id"], key_row.wrapped_key, key_row.key_version)
    columns = ("id", "user_id", "inputs", "scoring", "recommendation", "personal", "personal_key_version")
    return vault.open_row(Assessment(**{c: row[c] for c in columns}), key)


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
        f"INSERT INTO assessments (id, input_version, inputs, user_id{LOCKED_COLUMNS}{columns}) "
        f"VALUES (gen_random_uuid(), 1, '{{}}', '{USER_A}'{LOCKED_VALUES}{values})"
    )

    async def work(conn):
        return await _try(conn, statement)

    err = run(_in_rolled_back_transaction(work))
    assert "assessments_scored" in err


def test_post_stores_score_with_answers(payload) -> None:
    res, row = run(_post_and_read_back(payload))
    assert res.status_code == 201
    body = res.json()
    assert row["inputs"] == payload  # opened with the user's key
    assert row["_stored"]["inputs"] == {}  # stored: only locked
    assert row["user_id"] == TEST_USER  # the signed-in user, from the token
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
    from app.services import recommendation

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
    from app.services import recommendation

    _, row = run(_post_and_read_back(payload))
    rec = row["recommendation"]
    again = recommendation.recommend(
        rec["profile"], rec["inputs"]["exclusions"], rec["inputs"]["base_currency"],
        rec["inputs"]["initial_amount"], rec["inputs"]["monthly_contribution"],
        scoring_version=rec["scoring_version"],
        risk_score=rec["inputs"]["risk_score"],
        limits=rec["inputs"]["limits"],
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
        f"INSERT INTO assessments (id, input_version, inputs, user_id{LOCKED_COLUMNS}{SCORED_COLUMNS}{columns}) "
        f"VALUES (gen_random_uuid(), 1, '{{}}', '{USER_A}'{LOCKED_VALUES}{SCORED_VALUES}{values})"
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


# --- migration 0005: the insert-only event log, and the stats queries over it ---------------

INSERT_EVENT = text(
    "INSERT INTO events (id, type, data) VALUES (gen_random_uuid(), 'submitted', "
    "'{\"profile\": \"balanced\"}') RETURNING id"
)


async def _event_then(statement: str, url: str | None = None) -> str:
    async def work(conn):
        row_id = (await conn.execute(INSERT_EVENT)).scalar_one()
        return await _try(conn, statement, {"id": row_id})

    return await _in_rolled_back_transaction(work, url or OWNER_URL)


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE events SET type = 'submit_failed' WHERE id = :id",
        "UPDATE events SET data = '{}' WHERE id = :id",
        "DELETE FROM events WHERE id = :id",
        "TRUNCATE events",
    ],
)
def test_an_event_can_never_change(statement) -> None:
    err = run(_event_then(statement))
    assert "events are immutable" in err, err


@pytest.mark.skipif(not _SEPARATE_APP_ROLE, reason="API logs in as the owner (single DATABASE_URL)")
def test_api_login_can_add_and_read_events_but_not_edit_them() -> None:
    assert run(_event_then("SELECT * FROM events WHERE id = :id", url=URL)) == "allowed"
    for statement in ("UPDATE events SET data = '{}' WHERE id = :id", "DELETE FROM events WHERE id = :id",
                      "TRUNCATE events", "ALTER TABLE events DISABLE TRIGGER USER"):
        err = run(_event_then(statement, url=URL))
        assert "permission denied" in err or "must be owner" in err, err


@pytest.mark.parametrize(
    "type_, data, constraint",
    [
        ("answers", "{}", "events_type_allowed"),
        ("SUBMITTED", "{}", "events_type_allowed"),
        ("submitted", "[1, 2]", "events_data_small"),
        ("submitted", '{"notes": "' + "x" * 300 + '"}', "events_data_small"),
    ],
)
def test_event_type_and_size_are_checked(type_, data, constraint) -> None:
    async def work(conn):
        return await _try(
            conn, "INSERT INTO events (id, type, data) VALUES (gen_random_uuid(), :t, CAST(:d AS jsonb))",
            {"t": type_, "d": data},
        )

    assert constraint in run(_in_rolled_back_transaction(work))


def test_record_writes_one_row(monkeypatch) -> None:
    """events.record through a real session, as the API login, rolled back after."""
    import uuid

    from app.db import session as db
    from app.services import events
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from conftest import REAL_INSERT

    visit = uuid.uuid4()

    async def work(conn):
        monkeypatch.setattr(events, "_insert", REAL_INSERT)
        monkeypatch.setattr(
            db, "SessionLocal",
            async_sessionmaker(bind=conn, join_transaction_mode="create_savepoint"),
        )
        await events.record(
            "submitted", visit_id=visit, profile="growth", binding_limit=None
        )
        return (await conn.execute(
            text("SELECT type, assessment_id, data, created_at FROM events WHERE visit_id = :v"),
            {"v": visit},
        )).mappings().all()

    [row] = run(_in_rolled_back_transaction(work, URL))
    assert row["type"] == "submitted" and row["assessment_id"] is None
    assert row["data"] == {"profile": "growth", "binding_limit": None}
    assert row["created_at"] is not None


# Fixture rows dated in the future, so real rows in the database never mix in.
FUTURE = "2999-06-01T12:00:00+00:00"
FIXTURE_EVENTS = [
    # (type, visit, data); visits a-d started, fewer at each step
    *[("questionnaire_started", v, {}) for v in "abcd"],
    *[("step_completed", v, {"part": "A"}) for v in "abc"],
    ("step_completed", "a", {"part": "A"}),  # pressed twice: still one visit
    *[("step_completed", v, {"part": "B"}) for v in "ab"],
    *[("step_completed", v, {"part": "C"}) for v in "ab"],
    *[("review_opened", v, {}) for v in "ab"],
    ("submitted", "a", {"profile": "balanced", "binding_limit": "loss_up_to_15"}),
    ("submitted", None, {"profile": "balanced", "binding_limit": None}),  # no visit id (curl)
    ("submitted", None, {"profile": "growth", "binding_limit": "loss_up_to_15"}),
    ("submit_failed", "b", {"status": 422}),
    ("submit_failed", None, {"status": 503}),
    ("submit_failed", None, {"status": 422}),
    ("summary_shown", None, {}),
    ("summary_shown", None, {}),
    ("summary_rejected", None, {"reason": "unknown_number"}),
    ("summary_unavailable", None, {}),
    ("market_data", None, {"source": "live"}),
    ("market_data", None, {"source": "live"}),
    ("market_data", None, {"source": "snapshot"}),
]


def _stats_over_fixtures(since: str, old_row: bool = False) -> dict:
    import json
    import uuid
    from datetime import datetime

    from app.services import stats

    visits = {v: uuid.uuid4() for v in "abcd"}

    async def work(conn):
        rows = [(t, v, d, FUTURE) for t, v, d in FIXTURE_EVENTS]
        if old_row:
            rows.append(("submitted", None, {"profile": "aggressive", "binding_limit": None},
                         "2999-01-01T00:00:00+00:00"))
        for t, v, d, at in rows:
            await conn.execute(
                text("INSERT INTO events (id, created_at, type, visit_id, data) "
                     "VALUES (gen_random_uuid(), :at, :t, :v, CAST(:d AS jsonb))"),
                {"at": datetime.fromisoformat(at), "t": t, "v": visits.get(v), "d": json.dumps(d)},
            )
        session = AsyncSession(bind=conn, join_transaction_mode="create_savepoint")
        try:
            return await stats.compute(session, datetime.fromisoformat(since))
        finally:
            await session.close()

    return run(_in_rolled_back_transaction(work, URL))


def test_stats_queries_on_fixture_rows() -> None:
    out = _stats_over_fixtures("2999-05-01T00:00:00+00:00", old_row=True)
    assert [(s["step"], s["visits"], s["drop_off_pct"]) for s in out["funnel"]] == [
        ("started", 4, None), ("part_a", 3, 25.0), ("part_b", 2, 33.3),
        ("part_c", 2, 0.0), ("review", 2, 0.0), ("submitted", 1, 50.0),
    ]
    assert out["submissions"] == 3  # all submissions, with or without a visit id; not the old row
    assert out["profiles"] == [
        {"value": "balanced", "count": 2, "pct": 66.7},
        {"value": "growth", "count": 1, "pct": 33.3},
    ]
    assert out["binding_limits"][0] == {"value": "loss_up_to_15", "count": 2, "pct": 66.7}
    assert out["binding_limits"][1]["value"] is None
    assert out["summaries"] == {
        "total": 4, "shown": 2, "rejected": 1, "unavailable": 1,
        "shown_pct": 50.0, "rejected_pct": 25.0, "unavailable_pct": 25.0,
    }
    assert out["summary_rejections"] == [{"value": "unknown_number", "count": 1, "pct": 100.0}]
    assert out["market_data"] == [
        {"value": "live", "count": 2, "pct": 66.7},
        {"value": "snapshot", "count": 1, "pct": 33.3},
    ]
    assert out["submit_failures"] == [
        {"value": "422", "count": 2, "pct": 66.7},
        {"value": "503", "count": 1, "pct": 33.3},
    ]


def test_stats_period_leaves_older_rows_out() -> None:
    included = _stats_over_fixtures("2998-01-01T00:00:00+00:00", old_row=True)
    assert included["submissions"] == 4
    after = _stats_over_fixtures("2999-07-01T00:00:00+00:00", old_row=True)
    assert after["submissions"] == 0 and after["funnel"][0]["visits"] == 0


# --- migration 0006: each user sees only their own rows (row-level security) ---------------
# These run as the API login; the owner bypasses RLS, so they need a separate app role.

needs_app_role = pytest.mark.skipif(
    not _SEPARATE_APP_ROLE, reason="API logs in as the owner (single DATABASE_URL)"
)


async def _as(conn, user: str | None, statement, params=None):
    await as_user(conn, user)
    return (await conn.execute(text(statement) if isinstance(statement, str) else statement,
                               params or {}))


@needs_app_role
def test_a_user_cannot_read_another_users_assessment_even_with_its_id() -> None:
    async def work(conn):
        a_row = (await conn.execute(INSERT_SCORED)).scalar_one()  # as USER_A
        mine = (await _as(conn, USER_A, "SELECT count(*) FROM assessments WHERE id = :id",
                          {"id": a_row})).scalar_one()
        theirs = (await _as(conn, USER_B, "SELECT count(*) FROM assessments WHERE id = :id",
                            {"id": a_row})).scalar_one()
        return mine, theirs

    assert run(_in_rolled_back_transaction(work)) == (1, 0)


@needs_app_role
def test_the_api_answers_404_for_another_users_assessment(payload, monkeypatch) -> None:
    """User A submits through the app; the same id read through the app as user B is a 404."""
    from app.core.auth import current_user

    async def work(conn):
        session = AsyncSession(bind=conn, join_transaction_mode="create_savepoint",
                               expire_on_commit=False)
        who = {"user": USER_A}
        scope_to_user(session, USER_A)

        async def real_session():
            yield session

        app.dependency_overrides[get_session] = real_session
        app.dependency_overrides[current_user] = lambda: who["user"]
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://localhost",
                                     headers={"X-API-Key": API_KEY}) as client:
            created = await client.post("/assessments", json=payload)
            own = await client.get(f"/assessments/{created.json()['id']}")
            await session.close()
            # A new request for user B: a fresh session on the same connection.
            b_session = AsyncSession(bind=conn, join_transaction_mode="create_savepoint")
            scope_to_user(b_session, USER_B)

            async def b_real_session():
                yield b_session

            app.dependency_overrides[get_session] = b_real_session
            who["user"] = USER_B
            other = await client.get(f"/assessments/{created.json()['id']}")
            other_summary = await client.get(f"/assessments/{created.json()['id']}/summary")
            await b_session.close()
        return created.status_code, own.status_code, other.status_code, other_summary.status_code

    assert run(_in_rolled_back_transaction(work)) == (201, 200, 404, 404)


@needs_app_role
def test_with_no_user_set_every_query_returns_nothing() -> None:
    async def work(conn):
        await conn.execute(INSERT_SCORED)
        unset = (await _as(conn, None, "SELECT count(*) FROM assessments")).scalar_one()
        # A connection that never set app.user_id at all reads NULL, not ''.
        await conn.execute(text("RESET app.user_id"))
        never = (await conn.execute(text("SELECT count(*) FROM assessments"))).scalar_one()
        summaries = (await conn.execute(text("SELECT count(*) FROM assessment_summaries"))).scalar_one()
        return unset, never, summaries

    assert run(_in_rolled_back_transaction(work)) == (0, 0, 0)


INSERT_FOR = (
    "INSERT INTO assessments (id, input_version, inputs, profile, scoring_version, scoring, "
    "recommendation_version, recommendation, user_id" + LOCKED_COLUMNS + ") "
    "VALUES (gen_random_uuid(), 1, '{}', 'balanced', 'scoring_v1', "
    "'{\"profile\": \"balanced\", \"version\": \"scoring_v1\"}'" + RECOMMENDED + ", :owner"
    + LOCKED_VALUES + ")"
)


@needs_app_role
@pytest.mark.parametrize("owner", [USER_B, None, ""])
def test_an_insert_for_someone_else_or_no_one_is_refused(owner) -> None:
    """Running as user A, a row owned by B, by nobody or by '' is refused (42501)."""
    async def work(conn):
        try:
            async with conn.begin_nested():
                await conn.execute(text(INSERT_FOR), {"owner": owner})
            return "allowed"
        except DBAPIError as e:
            return e.orig.sqlstate if hasattr(e.orig, "sqlstate") else str(e.orig)

    assert run(_in_rolled_back_transaction(work)) == "42501"


def test_an_unowned_insert_is_refused_even_by_the_owner() -> None:
    """The NOT VALID check binds every new row, whoever writes it."""
    async def work(conn):
        return await _try(conn, text(INSERT_FOR), {"owner": None})

    assert "assessments_owned" in run(_in_rolled_back_transaction(work, OWNER_URL))


async def _summary_for(conn, assessment_id) -> str:
    return await _try(
        conn,
        "INSERT INTO assessment_summaries (assessment_id, prompt_version, model, facts, text) "
        "VALUES (:id, 'summary_test', 'test-model', '{}', 'A summary.')",
        {"id": assessment_id},
    )


@needs_app_role
def test_a_user_cannot_add_or_read_a_summary_of_another_users_assessment() -> None:
    async def work(conn):
        a_row = (await conn.execute(INSERT_SCORED)).scalar_one()  # A's assessment
        await as_user(conn, USER_B)
        b_insert = await _summary_for(conn, a_row)
        await as_user(conn, USER_A)
        a_insert = await _summary_for(conn, a_row)
        a_reads = (await conn.execute(text("SELECT count(*) FROM assessment_summaries "
                                           "WHERE assessment_id = :id"), {"id": a_row})).scalar_one()
        await as_user(conn, USER_B)
        b_reads = (await conn.execute(text("SELECT count(*) FROM assessment_summaries "
                                           "WHERE assessment_id = :id"), {"id": a_row})).scalar_one()
        return b_insert, a_insert, a_reads, b_reads

    b_insert, a_insert, a_reads, b_reads = run(_in_rolled_back_transaction(work))
    assert "row-level security" in b_insert, b_insert
    assert (a_insert, a_reads, b_reads) == ("allowed", 1, 0)


def test_old_anonymous_rows_are_invisible_to_every_user() -> None:
    """Rows from before accounts have no owner. Made here as the owner, the only way such a
    row can exist now (dropping the 0006 check inside the rolled-back transaction), then
    looked at with RLS forced on the owner too, so the policies decide as for the API."""

    async def work(conn):
        await conn.execute(text("ALTER TABLE assessments DROP CONSTRAINT assessments_owned"))
        old = (await conn.execute(text(INSERT_FOR + " RETURNING id"), {"owner": None})).scalar_one()
        await conn.execute(text("ALTER TABLE assessments FORCE ROW LEVEL SECURITY"))
        seen = []
        for user in (USER_A, USER_B, None, ""):
            await as_user(conn, user)
            seen.append((await conn.execute(
                text("SELECT count(*) FROM assessments WHERE id = :id"), {"id": old})).scalar_one())
        return seen

    assert run(_in_rolled_back_transaction(work, OWNER_URL)) == [0, 0, 0, 0]


@needs_app_role
def test_the_user_is_set_per_transaction_and_never_leaks_to_the_next_request() -> None:
    """Real commits on one pooled connection (no outer test transaction, so nothing is
    written): every new transaction in the session runs as the user again, as in
    get_summary's commit -> rollback -> read path; and the next request on the same
    connection, without the hook, runs as no one and sees no rows.

    (The test transactions elsewhere can't show this: their savepoints keep the setting.)"""
    from sqlalchemy.pool import StaticPool

    async def scenario():
        engine = create_async_engine(URL, poolclass=StaticPool)
        try:
            session = AsyncSession(bind=engine)
            scope_to_user(session, USER_A)
            seen = []
            q = text("SELECT current_setting('app.user_id', true)")
            seen.append((await session.execute(q)).scalar_one())
            await session.commit()
            seen.append((await session.execute(q)).scalar_one())  # new transaction, set again
            await session.rollback()
            seen.append((await session.execute(q)).scalar_one())  # and again after a rollback
            await session.close()
            async with engine.connect() as conn:  # same single connection, no hook
                seen.append((await conn.execute(q)).scalar_one())
                seen.append((await conn.execute(text("SELECT count(*) FROM assessments"))).scalar_one())
            return seen
        finally:
            await engine.dispose()

    assert run(scenario()) == [USER_A, USER_A, USER_A, "", 0]


def test_the_api_refuses_to_log_in_as_the_owner() -> None:
    """db.check_login is what main's lifespan runs: as the owner it raises; as the app
    login it passes."""
    from app.db import session as db

    async def check(url):
        engine = db.make_engine(url)
        try:
            await db.check_login(engine)
            return "allowed"
        except db.PrivilegedLogin as e:
            return str(e)
        finally:
            await engine.dispose()

    assert "row-level security doesn't apply" in run(check(OWNER_URL))
    if _SEPARATE_APP_ROLE:
        assert run(check(URL)) == "allowed"


def test_the_privileged_check_still_answers_before_the_tables_exist() -> None:
    """Before migrations, a superuser or BYPASSRLS login must still be caught: the
    check returns a row (not none) even when public.assessments is missing."""
    from app.db import session as db

    async def work(conn):
        q = db._BYPASSES_RLS.replace("public.assessments", "public.no_such_table_yet")
        return (await conn.execute(text(q))).all()

    [row] = run(_in_rolled_back_transaction(work, OWNER_URL))
    assert row[0] is not True  # the owner of nothing yet, not a superuser here


def test_the_app_does_not_start_as_the_owner(monkeypatch) -> None:
    from app.db import session as db
    from fastapi.testclient import TestClient

    owner_engine = db.make_engine(OWNER_URL)
    monkeypatch.setattr(db, "engine", owner_engine)
    with pytest.raises(db.PrivilegedLogin):
        with TestClient(app):
            pass


@needs_app_role
def test_the_api_login_cannot_switch_row_level_security_off() -> None:
    async def work(conn):
        disable = await _try(conn, "ALTER TABLE assessments DISABLE ROW LEVEL SECURITY")
        policy = await _try(conn, "DROP POLICY own_rows_read ON assessments")
        await conn.execute(INSERT_SCORED)  # a row the user could see, so off would matter
        await conn.execute(text("SET LOCAL row_security = off"))
        off = await _try(conn, "SELECT count(*) FROM assessments")
        return disable, policy, off

    disable, policy, off = run(_in_rolled_back_transaction(work))
    assert "must be owner" in disable and "must be owner" in policy
    assert "row-level security" in off, off


# --- migration 0007: personal answers locked per customer; erasure (crypto-shredding) -------


@pytest.mark.parametrize(
    "inputs, locked_columns, locked_values",
    [
        ('{"yearOfBirth": 1977}', LOCKED_COLUMNS, LOCKED_VALUES),  # answers in plain text
        ("'{}'", "", ""),  # nothing locked at all
        ("'{}'", ", personal, personal_key_version", ", '\\x00'::bytea, 1"),  # no seal
        ("'{}'", ", personal, sealed_sha256", ", '\\x00'::bytea, sha256('x'::bytea)"),  # no format
        ("'{}'", LOCKED_COLUMNS, ", '\\x00'::bytea, 1, '\\x00'::bytea"),  # not a sha256
    ],
)
def test_new_rows_must_keep_answers_locked(inputs, locked_columns, locked_values) -> None:
    inputs = inputs if inputs.startswith("'") else f"'{inputs}'"
    statement = (
        f"INSERT INTO assessments (id, input_version, inputs, user_id{locked_columns}{SCORED_COLUMNS}) "
        f"VALUES (gen_random_uuid(), 1, {inputs}, '{USER_A}'{locked_values}{SCORED_VALUES})"
    )

    async def work(conn):
        return await _try(conn, statement)

    assert "assessments_personal_locked" in run(_in_rolled_back_transaction(work, OWNER_URL))


INSERT_KEY = "INSERT INTO user_keys (user_id, wrapped_key, key_version) VALUES (:u, '\\x01', 1)"


@needs_app_role
def test_a_user_cannot_read_add_or_delete_another_users_key() -> None:
    async def work(conn):
        await conn.execute(text(INSERT_KEY), {"u": USER_A})  # as A
        await as_user(conn, USER_B)
        read = (await conn.execute(text("SELECT count(*) FROM user_keys"))).scalar_one()
        deleted = (await conn.execute(text("DELETE FROM user_keys WHERE user_id = :u"),
                                      {"u": USER_A})).rowcount
        added = await _try(conn, INSERT_KEY, {"u": USER_A})
        updated = await _try(conn, "UPDATE user_keys SET key_version = 2")
        await as_user(conn, USER_A)
        still = (await conn.execute(text("SELECT count(*) FROM user_keys"))).scalar_one()
        return read, deleted, added, updated, still

    read, deleted, added, updated, still = run(_in_rolled_back_transaction(work))
    assert (read, deleted, still) == (0, 0, 1)
    assert "row-level security" in added, added
    assert "permission denied" in updated, updated


@needs_app_role
def test_the_api_login_can_delete_only_from_user_keys() -> None:
    async def work(conn):
        row = (await conn.execute(INSERT_SCORED)).scalar_one()
        await conn.execute(text(INSERT_KEY), {"u": USER_A})
        own_key = (await conn.execute(text("DELETE FROM user_keys"))).rowcount
        assessment = await _try(conn, "DELETE FROM assessments WHERE id = :id", {"id": row})
        return own_key, assessment

    own_key, assessment = run(_in_rolled_back_transaction(work))
    assert own_key == 1
    assert "permission denied" in assessment


def _seal_of(row) -> bytes:
    from app.services import personal

    return personal.sealed_sha256(
        str(row["id"]), row["user_id"], row["inputs"], row["scoring"], row["recommendation"],
        bytes(row["personal"]),
    )


def test_erasure_unreadable_answers_same_row_same_stats(payload, monkeypatch) -> None:
    """Sign-up -> submit -> summary -> erase, through the app as user A, then:
    - GET of the result and its summary are 404;
    - the row is still there, byte for byte (seal), with profile, versions, scores,
      limits and funds readable, and both NOT VALID checks still true of it;
    - the customer's data key is gone, so the locked part can't be opened;
    - the summary row is untouched;
    - the stats count the submission the same before and after.

    Runs as the owner with row-level security forced on, so the app sees exactly what
    the API login would, and the owner can then look at everything (rolled back)."""
    from datetime import UTC, datetime

    from app.db import session as db
    from app.services import events
    from app.services import stats
    from app.services import summary
    from conftest import REAL_INSERT
    from sqlalchemy.ext.asyncio import async_sessionmaker

    async def fake_generate(_facts):
        return "A Moderately conservative mix."

    monkeypatch.setattr(summary, "generate", fake_generate)
    monkeypatch.setattr(summary, "check", lambda text, given: None)
    since = datetime.now(UTC)

    async def work(conn):
        for table in ("assessments", "assessment_summaries", "user_keys", "erased_users"):
            await conn.execute(text(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY"))
        # Events written for real, into this transaction.
        monkeypatch.setattr(events, "_insert", REAL_INSERT)
        monkeypatch.setattr(db, "SessionLocal",
                            async_sessionmaker(bind=conn, join_transaction_mode="create_savepoint"))

        def session_for(user):
            s = AsyncSession(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)
            scope_to_user(s, user)
            return s

        async def call(method, path, **kw):
            s = session_for(USER_A)

            async def real_session():
                yield s

            app.dependency_overrides[get_session] = real_session
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                         base_url="http://localhost",
                                         headers={"X-API-Key": API_KEY}) as client:
                res = await client.request(method, path, **kw)
            await s.close()
            return res

        created = (await call("POST", "/assessments", json=payload)).json()
        path = f"/assessments/{created['id']}"
        before = [(await call("GET", path)).status_code, (await call("GET", f"{path}/summary")).json()]

        async def counts():
            s = AsyncSession(bind=conn, join_transaction_mode="create_savepoint")
            out = await stats.compute(s, since)
            await s.close()
            return out["submissions"], out["profiles"]

        await as_user(conn, USER_A)  # the stats session runs inside the same transaction
        stats_before = await counts()
        stored_before = (await conn.execute(
            text("SELECT * FROM assessments WHERE id = :id"), {"id": created["id"]})).mappings().one()
        summary_before = (await conn.execute(
            text("SELECT * FROM assessment_summaries WHERE assessment_id = :id"),
            {"id": created["id"]})).mappings().one()
        key_before = (await conn.execute(text("SELECT * FROM user_keys"))).mappings().all()

        erased = await call("DELETE", "/me/data-key")
        after = [(await call("GET", path)).status_code, (await call("GET", f"{path}/summary")).status_code]
        # A submit landing after erasure (another tab, or in flight) gets no new key.
        late = (await call("POST", "/assessments", json=payload)).status_code

        # Now look as the owner, with nothing hidden.
        for table in ("assessments", "assessment_summaries", "user_keys", "erased_users"):
            await conn.execute(text(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY"))
        stored_after = (await conn.execute(
            text("SELECT * FROM assessments WHERE id = :id"), {"id": created["id"]})).mappings().one()
        summary_after = (await conn.execute(
            text("SELECT * FROM assessment_summaries WHERE assessment_id = :id"),
            {"id": created["id"]})).mappings().one()
        keys_after = (await conn.execute(
            text("SELECT count(*) FROM user_keys WHERE user_id = :u"), {"u": USER_A})).scalar_one()
        marked = (await conn.execute(
            text("SELECT count(*) FROM erased_users WHERE user_id = :u"), {"u": USER_A})).scalar_one()
        rows_after = (await conn.execute(
            text("SELECT count(*) FROM assessments WHERE user_id = :u"), {"u": USER_A})).scalar_one()
        checks = (await conn.execute(text(
            """SELECT
                 profile IN ('conservative', 'moderately_conservative', 'balanced', 'growth', 'aggressive')
                   AND scoring->>'profile' = profile AND scoring->>'version' = scoring_version,
                 recommendation->>'version' = recommendation_version
                   AND recommendation->>'profile' = profile
               FROM assessments WHERE id = :id"""), {"id": created["id"]})).one()
        stats_after = await counts()
        return (created, before, key_before, stats_before, stored_before, summary_before, erased,
                after, stored_after, summary_after, keys_after, tuple(checks), stats_after,
                (late, marked, rows_after))

    (created, before, key_before, stats_before, stored_before, summary_before, erased, after,
     stored_after, summary_after, keys_after, checks, stats_after, late) = run(
        _in_rolled_back_transaction(work, OWNER_URL))

    assert before[0] == 200 and before[1]["text"] == "A Moderately conservative mix."
    assert len(key_before) == 1
    assert erased.status_code == 204
    assert after == [404, 404]  # the customer (or anyone with a token) can't open it

    assert dict(stored_after) == dict(stored_before)  # the row never changed
    assert bytes(stored_after["sealed_sha256"]) == _seal_of(stored_after)  # provably so
    assert keys_after == 0
    assert late == (410, 1, 1)  # refused, marked erased, no new row
    # Readable without any key: what audit and statistics need.
    assert stored_after["profile"] == created["profile"]
    assert stored_after["scoring"]["binding_limit"]["code"] == created["bindingLimit"]["code"]
    assert scoring.explain(stored_after["scoring"]) == created["reasons"]
    assert [ln["ticker"] for ln in stored_after["recommendation"]["lines"]]
    assert stored_after["inputs"] == {} and "age" not in stored_after["scoring"]
    assert checks == (True, True)
    assert dict(summary_after) == dict(summary_before)
    assert stats_after == stats_before and stats_after[0] >= 1


def test_rotating_the_master_key_rewraps_keys_and_nothing_else() -> None:
    import base64
    import importlib.util
    import secrets

    from app.core import crypto

    spec = importlib.util.spec_from_file_location(
        "rotate_master_key", Path(__file__).resolve().parent.parent / "scripts" / "rotate_master_key.py")
    rotate_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rotate_module)

    v1 = base64.b64encode(secrets.token_bytes(32)).decode()
    old = crypto.keyring_from_env({"DATA_MASTER_KEY": v1})
    new = crypto.keyring_from_env({"DATA_MASTER_KEY": base64.b64encode(secrets.token_bytes(32)).decode(),
                                   "DATA_MASTER_KEY_VERSION": "2", "DATA_MASTER_KEY_V1": v1})
    data_key = crypto.new_data_key()

    async def work(conn):
        # Real customers' keys (wrapped under the real master key) out of the way; rolled back.
        await conn.execute(text("DELETE FROM user_keys"))
        wrapped, version = old.wrap(USER_A, data_key)
        await conn.execute(text(
            "INSERT INTO user_keys (user_id, wrapped_key, key_version) VALUES (:u, :w, :v)"),
            {"u": USER_A, "w": wrapped, "v": version})
        row = (await conn.execute(INSERT_SCORED)).scalar_one()
        before = (await conn.execute(text("SELECT * FROM assessments WHERE id = :id"), {"id": row})).one()
        n = await rotate_module.rotate(conn, new)
        again = await rotate_module.rotate(conn, new)
        key = (await conn.execute(text(
            "SELECT wrapped_key, key_version FROM user_keys WHERE user_id = :u"), {"u": USER_A})).one()
        after = (await conn.execute(text("SELECT * FROM assessments WHERE id = :id"), {"id": row})).one()
        return n, again, key, before == after

    n, again, key, unchanged = run(_in_rolled_back_transaction(work, OWNER_URL))
    assert (n, again, unchanged) == (1, 0, True)
    assert key.key_version == 2
    assert new.unwrap(USER_A, bytes(key.wrapped_key), 2) == data_key


# --- GET /assessments: the account page's list ---------------------------------------

INSERT_AT = text(
    "INSERT INTO assessments (id, created_at, input_version, inputs, profile, scoring_version, "
    "scoring, recommendation_version, recommendation, user_id" + LOCKED_COLUMNS + ") "
    "VALUES (gen_random_uuid(), :at, 1, '{}', 'balanced', 'scoring_v1', "
    "'{\"profile\": \"balanced\", \"version\": \"scoring_v1\"}'" + RECOMMENDED
    + ", current_setting('app.user_id', true)" + LOCKED_VALUES + ") RETURNING id"
)


async def _rows_for(conn, user: str, count: int, start: str = "2030-01-01") -> list[str]:
    """`count` of `user`'s rows, one a day from `start` (in a transaction now() is fixed,
    so the order has to come from here), plus their data key. Ids oldest first."""
    from datetime import datetime, timedelta

    await as_user(conn, user)
    await conn.execute(text(INSERT_KEY), {"u": user})  # never opened; only needs to exist
    day0 = datetime.fromisoformat(start).replace(tzinfo=UTC)
    return [str((await conn.execute(INSERT_AT, {"at": day0 + timedelta(days=i)})).scalar_one())
            for i in range(count)]


async def _call_as(conn, user: str, method: str, path: str, **kw) -> httpx.Response:
    """One request through the real app, as `user`, on a fresh session (as get_session)."""
    from app.core.auth import current_user

    session = AsyncSession(bind=conn, join_transaction_mode="create_savepoint",
                           expire_on_commit=False)
    scope_to_user(session, user)

    async def real_session():
        yield session

    app.dependency_overrides[get_session] = real_session
    app.dependency_overrides[current_user] = lambda: user
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://localhost",
                                     headers={"X-API-Key": API_KEY}) as client:
            return await client.request(method, path, **kw)
    finally:
        await session.close()


@needs_app_role
def test_the_list_shows_only_the_callers_own_rows_newest_first() -> None:
    async def work(conn):
        mine = await _rows_for(conn, USER_A, 3)
        theirs = await _rows_for(conn, USER_B, 2, start="2031-01-01")  # newer than all of A's
        a = await _call_as(conn, USER_A, "GET", "/assessments")
        b = await _call_as(conn, USER_B, "GET", "/assessments")
        return mine, theirs, a, b

    mine, theirs, a, b = run(_in_rolled_back_transaction(work))
    assert a.status_code == 200 and b.status_code == 200
    assert [r["id"] for r in a.json()] == mine[::-1]
    assert [r["id"] for r in b.json()] == theirs[::-1]
    # Only these fields: no answers, no locked part, no owner.
    assert a.json()[0] == {
        "id": mine[-1], "createdAt": "2030-01-03T00:00:00Z", "profile": "balanced",
        "scoringVersion": "scoring_v1", "recommendationVersion": "recommendation_v1",
    }


@needs_app_role
def test_a_user_with_no_rows_sees_an_empty_list_not_someone_elses() -> None:
    async def work(conn):
        await _rows_for(conn, USER_A, 2)
        return await _call_as(conn, USER_B, "GET", "/assessments")

    res = run(_in_rolled_back_transaction(work))
    assert (res.status_code, res.json()) == (200, [])


def test_the_list_is_capped_at_the_newest_50() -> None:
    from app.controllers.assessments import LIST_LIMIT

    async def work(conn):
        ids = await _rows_for(conn, USER_A, LIST_LIMIT + 5)
        return ids, await _call_as(conn, USER_A, "GET", "/assessments")

    ids, res = run(_in_rolled_back_transaction(work))
    assert LIST_LIMIT == 50
    assert [r["id"] for r in res.json()] == ids[::-1][:LIST_LIMIT]


def test_an_erased_user_lists_nothing(payload) -> None:
    """Their results are a 404 after erasure, so the list doesn't offer them either."""

    async def work(conn):
        created = (await _call_as(conn, USER_A, "POST", "/assessments", json=payload)).json()
        before = (await _call_as(conn, USER_A, "GET", "/assessments")).json()
        erased = await _call_as(conn, USER_A, "DELETE", "/me/data-key")
        after = await _call_as(conn, USER_A, "GET", "/assessments")
        return created, before, erased.status_code, after

    created, before, erased, after = run(_in_rolled_back_transaction(work))
    assert [r["id"] for r in before] == [created["id"]]
    assert before[0]["profile"] == created["profile"]
    assert erased == 204
    assert (after.status_code, after.json()) == (200, [])
