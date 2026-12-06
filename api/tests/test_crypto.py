"""Crypto-shredding without a database: the personal split, the locks and the seal."""

import base64
import json
import secrets
import uuid
from datetime import date

import pytest

from app.core import crypto
from app.services import personal
from app.services import recommendation
from app.services import scoring

USER = "cryptoTestUser000000000000000000"
OTHER = "cryptoTestOther00000000000000000"


def records(payload: dict, version: str) -> tuple[dict, dict, dict]:
    """(inputs, scoring record, recommendation record) as create_assessment builds them."""
    result = scoring.score(scoring.Answers.from_inputs(payload), date(2026, 12, 4),
                           scoring.get_version(version))
    portfolio = recommendation.recommend(
        result.profile, payload["exclusions"], payload["baseCurrency"],
        payload["initialAmount"], payload["monthlyContribution"],
        scoring_version=result.version, limits=[lim.code for lim in result.limits],
    )
    return payload, result.to_record(), portfolio.to_record()


ANSWERS = [
    {},
    {"exclusions": ["sharia_only"], "baseCurrency": "USD"},
    {"exclusions": ["no_crypto"], "horizon": "lt_2y", "monthlyContribution": 0},
    {"drawdownReaction": "buy_more", "maxLoss": "-30_plus", "portfolioPreference": "C",
     "experience": "derivatives_leverage", "exclusions": ["none"], "notes": "Health: surgery 2027."},
]


@pytest.mark.parametrize("version", ["scoring_v1", "scoring_v2"])
@pytest.mark.parametrize("overrides", ANSWERS)
def test_merge_undoes_split_exactly(payload, version, overrides) -> None:
    inputs, score, rec = records({**payload, **overrides}, version)
    readable, secret = personal.split_personal(inputs, score, rec)
    # Through bytes and back, as stored.
    secret = personal.from_bytes(personal.to_bytes(secret))
    assert personal.merge(readable, secret) == {"inputs": inputs, "scoring": score, "recommendation": rec}
    assert (inputs, score, rec) == records({**payload, **overrides}, version)  # inputs untouched


@pytest.mark.parametrize("overrides", ANSWERS)
def test_the_readable_part_holds_no_answer_values(payload, overrides) -> None:
    answers = {**payload, **overrides, "yearOfBirth": 1977, "initialAmount": 98765.43,
               "monthlyContribution": 1234.56}
    inputs, score, rec = records(answers, "scoring_v2")
    readable, _ = personal.split_personal(inputs, score, rec)
    text = json.dumps(readable)
    assert readable["inputs"] == {}
    for value in ("1977", "98765", "1234.56", '"age"', "capacity_breakdown", "tolerance_breakdown",
                  "initial_amount", "monthly_amount", "monthly_contribution", "crypto_moved_by",
                  *[e for e in answers["exclusions"] if e != "none"],
                  *([answers["notes"]] if answers.get("notes") else [])):
        assert value not in text, value
    # What audit and stats need stays readable.
    assert readable["scoring"]["profile"] == score["profile"]
    assert readable["scoring"]["binding_limit"] == score["binding_limit"]
    assert scoring.explain(readable["scoring"]) == scoring.explain(score)
    assert [ln["ticker"] for ln in readable["recommendation"]["lines"]] == [ln["ticker"] for ln in rec["lines"]]
    assert readable["recommendation"]["inputs"]["base_currency"] == answers["baseCurrency"]


def test_merge_refuses_a_personal_part_from_another_portfolio(payload) -> None:
    readable, secret = personal.split_personal(*records(payload, "scoring_v2"))
    secret["recommendation"]["lines"] = secret["recommendation"]["lines"][:-1]
    with pytest.raises(ValueError):
        personal.merge(readable, secret)


# ---------- locks ----------

KEY = crypto.new_data_key()
ROW = str(uuid.uuid4())
PLAIN = b'{"inputs": {"yearOfBirth": 1977}}'


def test_a_locked_part_opens_only_on_its_own_row_for_its_own_user_with_its_key() -> None:
    locked = crypto.lock(KEY, ROW, USER, PLAIN)
    assert crypto.unlock(KEY, ROW, USER, locked) == PLAIN
    assert PLAIN not in locked
    flipped = bytearray(locked)
    flipped[20] ^= 1
    for key, row, user, blob in [
        (KEY, str(uuid.uuid4()), USER, locked),  # copied onto another row
        (KEY, ROW, OTHER, locked),  # claimed for another user
        (crypto.new_data_key(), ROW, USER, locked),  # wrong data key
        (KEY, ROW, USER, bytes(flipped)),  # one byte changed
    ]:
        with pytest.raises(crypto.InvalidTag):
            crypto.unlock(key, row, user, blob)


def test_each_lock_uses_a_fresh_nonce() -> None:
    assert crypto.lock(KEY, ROW, USER, PLAIN) != crypto.lock(KEY, ROW, USER, PLAIN)


def _b64() -> str:
    return base64.b64encode(secrets.token_bytes(32)).decode()


def test_a_wrapped_data_key_opens_only_for_its_user() -> None:
    ring = crypto.keyring_from_env({"DATA_MASTER_KEY": _b64()})
    wrapped, version = ring.wrap(USER, KEY)
    assert version == 1 and KEY not in wrapped
    assert ring.unwrap(USER, wrapped, version) == KEY
    with pytest.raises(crypto.InvalidTag):
        ring.unwrap(OTHER, wrapped, version)
    other_ring = crypto.keyring_from_env({"DATA_MASTER_KEY": _b64()})
    with pytest.raises(crypto.InvalidTag):
        other_ring.unwrap(USER, wrapped, version)


def test_a_key_wrapped_under_master_v1_still_opens_after_rotating_to_v2() -> None:
    v1 = _b64()
    old_ring = crypto.keyring_from_env({"DATA_MASTER_KEY": v1})
    wrapped, version = old_ring.wrap(USER, KEY)
    new_ring = crypto.keyring_from_env(
        {"DATA_MASTER_KEY": _b64(), "DATA_MASTER_KEY_VERSION": "2", "DATA_MASTER_KEY_V1": v1}
    )
    assert new_ring.unwrap(USER, wrapped, version) == KEY  # the old key still opens
    rewrapped, new_version = new_ring.wrap(USER, new_ring.unwrap(USER, wrapped, version))
    assert new_version == 2 and new_ring.unwrap(USER, rewrapped, 2) == KEY
    # Once v1 is dropped from the environment, only re-wrapped keys open.
    final = crypto.keyring_from_env({"DATA_MASTER_KEY": base64.b64encode(new_ring.keys[2]).decode(),
                                     "DATA_MASTER_KEY_VERSION": "2"})
    with pytest.raises(KeyError):
        final.unwrap(USER, wrapped, 1)


@pytest.mark.parametrize(
    "env, message",
    [
        ({}, "DATA_MASTER_KEY must be set"),
        ({"DATA_MASTER_KEY": "short"}, "32 random bytes"),
        ({"DATA_MASTER_KEY": base64.b64encode(b"x" * 16).decode()}, "32 random bytes"),
        ({"DATA_MASTER_KEY": _b64(), "DATA_MASTER_KEY_VERSION": "two"}, "whole number"),
        ({"DATA_MASTER_KEY": _b64(), "DATA_MASTER_KEY_VERSION": "2", "DATA_MASTER_KEY_V1": "nope"},
         "DATA_MASTER_KEY_V1"),
    ],
)
def test_a_missing_or_malformed_master_key_refuses_to_start(env, message) -> None:
    with pytest.raises(RuntimeError, match=message):
        crypto.keyring_from_env(env)


# ---------- the seal ----------


def test_the_seal_changes_if_any_part_of_the_row_does(payload) -> None:
    readable, _ = personal.split_personal(*records(payload, "scoring_v2"))
    locked = crypto.lock(KEY, ROW, USER, PLAIN)
    args = [ROW, USER, readable["inputs"], readable["scoring"], readable["recommendation"], locked]
    seal = personal.sealed_sha256(*args)
    assert len(seal) == 32 and personal.sealed_sha256(*args) == seal
    changed_score = {**readable["scoring"], "combined": readable["scoring"]["combined"] + 0.01}
    for i, other in [(0, str(uuid.uuid4())), (1, OTHER), (3, changed_score), (5, locked[:-1] + b"\0")]:
        assert personal.sealed_sha256(*args[:i], other, *args[i + 1:]) != seal
