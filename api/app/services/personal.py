"""Which parts of a stored assessment are personal, and the seal over the whole row.

An assessment row holds three JSON records: the answers (inputs), the score
(scoring.Result.to_record()) and the portfolio (recommendation.Recommendation.
to_record()). split_personal() takes out everything the customer typed or chose,
which is locked with their key (crypto.py); the rest stays readable, for audit and
statistics, even after the customer is erased:

Locked (personal):
- inputs: all of it (year of birth, amounts, every answer, exclusions, notes)
- scoring: age, capacity_breakdown, tolerance_breakdown (each answer again)
- recommendation: inputs.initial_amount, inputs.monthly_contribution,
  inputs.exclusions, crypto_moved_by (exclusion codes), and each line's
  initial_amount and monthly_amount

Readable: profile, versions, scores, cut-offs, limits (fixed wording), currency,
targets and the funds with their weights. scoring.explain() needs nothing locked.

merge(split_personal(x)) == x exactly, so a stored record still equals a fresh
to_record() while the key exists. See docs/accounts-design.md section 10.
"""

import copy
import hashlib
import json
from typing import Any

Record = dict[str, Any]

SCORING_FIELDS = ("age", "capacity_breakdown", "tolerance_breakdown")
RECOMMENDATION_INPUT_FIELDS = ("initial_amount", "monthly_contribution", "exclusions")
RECOMMENDATION_FIELDS = ("crypto_moved_by",)
LINE_FIELDS = ("initial_amount", "monthly_amount")


def _take(record: Record, fields: tuple[str, ...]) -> Record:
    return {f: record.pop(f) for f in fields if f in record}


def split_personal(inputs: Record, scoring: Record, recommendation: Record) -> tuple[Record, Record]:
    """(readable, personal). readable has keys inputs (always {}), scoring and
    recommendation; personal holds what was taken out, to be locked."""
    scoring, recommendation = copy.deepcopy(scoring), copy.deepcopy(recommendation)
    rec_personal: Record = _take(recommendation, RECOMMENDATION_FIELDS)
    if "inputs" in recommendation:
        rec_personal["inputs"] = _take(recommendation["inputs"], RECOMMENDATION_INPUT_FIELDS)
    rec_personal["lines"] = [_take(line, LINE_FIELDS) for line in recommendation.get("lines", [])]
    personal = {
        "inputs": copy.deepcopy(inputs),
        "scoring": _take(scoring, SCORING_FIELDS),
        "recommendation": rec_personal,
    }
    return {"inputs": {}, "scoring": scoring, "recommendation": recommendation}, personal


def merge(readable: Record, personal: Record) -> Record:
    """The full records again: {inputs, scoring, recommendation}."""
    scoring = {**readable["scoring"], **personal["scoring"]}
    recommendation = copy.deepcopy(readable["recommendation"])
    rec_personal = personal["recommendation"]
    recommendation.update({k: v for k, v in rec_personal.items() if k not in ("inputs", "lines")})
    if "inputs" in rec_personal:
        recommendation["inputs"].update(rec_personal["inputs"])
    lines = recommendation.get("lines", [])
    if len(lines) != len(rec_personal["lines"]):
        raise ValueError("personal part doesn't match the portfolio's lines")
    for line, amounts in zip(lines, rec_personal["lines"], strict=True):
        line.update(amounts)
    return {"inputs": copy.deepcopy(personal["inputs"]), "scoring": scoring, "recommendation": recommendation}


def canonical(value: Any) -> bytes:
    """One fixed JSON spelling of a record: sorted keys, no spaces."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def to_bytes(personal: Record) -> bytes:
    return canonical(personal)


def from_bytes(data: bytes) -> Record:
    return json.loads(data)


def sealed_sha256(
    assessment_id: str, user_id: str, inputs: Record, scoring: Record, recommendation: Record,
    personal_locked: bytes,
) -> bytes:
    """SHA-256 over the row as written: its id and owner, the readable records and the
    locked bytes. Anyone can recompute it from the row to show nothing changed, even
    after erasure (it needs no key). It deliberately covers no plain answers: a hash of
    the answers alone could be brute-forced back (the answer space is small)."""
    h = hashlib.sha256(b"asset-management-sealed/v1\n")
    for part in (assessment_id.encode(), user_id.encode(), canonical(inputs), canonical(scoring),
                 canonical(recommendation), personal_locked):
        h.update(len(part).to_bytes(8, "big"))
        h.update(part)
    return h.digest()
