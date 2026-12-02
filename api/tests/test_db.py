"""Integration tests against the real Postgres in api/.env (skipped if absent).

Run migrations first: poetry run alembic upgrade head
"""

import asyncio
from pathlib import Path

import pytest
from dotenv import dotenv_values
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

URL = dotenv_values(Path(__file__).resolve().parent.parent / ".env").get("DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="DATABASE_URL not set in api/.env")


def run(coro):
    return asyncio.run(coro)


async def _insert_then(statement: str) -> str:
    """Insert a row, try `statement` on it, then roll everything back.

    The table is immutable, so a committed test row could never be removed.
    Everything runs in one transaction that is always rolled back.
    """
    engine = create_async_engine(URL)
    try:
        async with engine.connect() as conn:
            outer = await conn.begin()
            try:
                row_id = (
                    await conn.execute(
                        text(
                            "INSERT INTO assessments (id, input_version, inputs) "
                            "VALUES (gen_random_uuid(), 1, '{\"test\": true}') RETURNING id"
                        )
                    )
                ).scalar_one()
                try:
                    async with conn.begin_nested():
                        await conn.execute(text(statement), {"id": row_id})
                    return "allowed"
                except DBAPIError as e:
                    return str(e.orig)
            finally:
                await outer.rollback()
    finally:
        await engine.dispose()


async def _count() -> int:
    engine = create_async_engine(URL)
    try:
        async with engine.connect() as conn:
            return (await conn.execute(text("SELECT count(*) FROM assessments"))).scalar_one()
    finally:
        await engine.dispose()


def test_tests_leave_no_rows_behind() -> None:
    before = run(_count())
    run(_insert_then("UPDATE assessments SET input_version = 2 WHERE id = :id"))
    assert run(_count()) == before


def test_update_is_rejected() -> None:
    err = run(_insert_then("UPDATE assessments SET input_version = 2 WHERE id = :id"))
    assert "immutable" in err and "UPDATE" in err


def test_delete_is_rejected() -> None:
    err = run(_insert_then("DELETE FROM assessments WHERE id = :id"))
    assert "immutable" in err and "DELETE" in err


def test_truncate_is_rejected() -> None:
    err = run(_insert_then("TRUNCATE assessments"))
    assert "immutable" in err and "TRUNCATE" in err
