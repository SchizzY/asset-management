"""The API's use of the customer keys (crypto.py) and the personal split (personal.py):
get or create a customer's data key, lock a new assessment, open a stored one, and
erase a customer. Row-level security limits every query here to the signed-in user.
"""

import logging
import uuid
from typing import Any

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

import config
import crypto
import personal
from models import Assessment, UserKey

log = logging.getLogger("asset-management.vault")

PERSONAL_FORMAT = 1  # personal/v1: stored in assessments.personal_key_version


async def data_key(session: AsyncSession, user_id: str, *, create: bool) -> bytes | None:
    """The user's data key; with create, made on first use. None if there is none
    (never submitted, or erased)."""
    row = await session.get(UserKey, user_id)
    if row is None:
        if not create:
            return None
        key = crypto.new_data_key()
        wrapped, version = config.DATA_KEYS.wrap(user_id, key)
        try:
            async with session.begin_nested():
                session.add(UserKey(user_id=user_id, wrapped_key=wrapped, key_version=version))
            return key
        except IntegrityError:
            # Two first submits at once: the other one's key won; use it.
            row = await session.get(UserKey, user_id, populate_existing=True)
            if row is None:
                raise
    return config.DATA_KEYS.unwrap(user_id, row.wrapped_key, row.key_version)


def lock_columns(
    assessment_id: uuid.UUID, user_id: str, key: bytes,
    inputs: dict[str, Any], scoring: dict[str, Any], recommendation: dict[str, Any],
) -> dict[str, Any]:
    """Column values for a new row: readable records, the locked part and the seal."""
    readable, secret = personal.split_personal(inputs, scoring, recommendation)
    locked = crypto.lock(key, str(assessment_id), user_id, personal.to_bytes(secret))
    return {
        **readable,
        "personal": locked,
        "personal_key_version": PERSONAL_FORMAT,
        "sealed_sha256": personal.sealed_sha256(
            str(assessment_id), user_id, readable["inputs"], readable["scoring"],
            readable["recommendation"], locked,
        ),
    }


def open_row(row: Assessment, key: bytes) -> dict[str, Any]:
    """The full {inputs, scoring, recommendation} of a locked row."""
    if row.personal_key_version != PERSONAL_FORMAT:
        raise ValueError(f"unknown personal format {row.personal_key_version}")
    secret = personal.from_bytes(crypto.unlock(key, str(row.id), row.user_id, row.personal))
    readable = {"inputs": row.inputs, "scoring": row.scoring, "recommendation": row.recommendation}
    return personal.merge(readable, secret)


async def erase(session: AsyncSession, user_id: str) -> None:
    """Delete the user's data key: all their personal parts become unreadable."""
    await session.execute(delete(UserKey).where(UserKey.user_id == user_id))
