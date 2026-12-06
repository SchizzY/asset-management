"""The API half of the shared validation cases in contracts/assessment-validation.json.

web/src/lib/questionnaire/schema.test.ts runs the same cases against the form's zod
schema; both must reach the verdict the case expects, so the two can't drift apart.
"""

import json
from datetime import date
from pathlib import Path
from typing import get_args

import pytest
from pydantic import ValidationError

from app.schemas import AssessmentRequest

CONTRACT = json.loads(
    (Path(__file__).resolve().parents[2] / "contracts" / "assessment-validation.json").read_text()
)


def resolve(v):
    if isinstance(v, str) and v.startswith("$AGE:"):
        return date.today().year - int(v.removeprefix("$AGE:"))
    if isinstance(v, str) and v.startswith("$REPEAT:"):
        s, n = v.removeprefix("$REPEAT:").rsplit(":", 1)
        return s * int(n)
    return v


def payload(case: dict) -> dict:
    p = {k: resolve(v) for k, v in CONTRACT["base"].items()}
    p.update({k: resolve(v) for k, v in case.get("set", {}).items()})
    for k in case.get("drop", []):
        del p[k]
    return p


def accepts(p: dict) -> bool:
    try:
        AssessmentRequest.model_validate(p)
    except ValidationError:
        return False
    return True


@pytest.mark.parametrize("case", CONTRACT["cases"], ids=lambda c: c["name"])
def test_case(case):
    assert accepts(payload(case)) == (case["expect"] == "accept")


@pytest.mark.parametrize("field", sorted(CONTRACT["options"]))
def test_option_values_match(field):
    snake = AssessmentRequest.model_fields
    name = next(n for n, f in snake.items() if f.alias == field)
    annotation = snake[name].annotation
    if field == "exclusions":
        (annotation,) = get_args(annotation)  # list[Exclusion] -> Exclusion
    assert sorted(get_args(annotation)) == sorted(CONTRACT["options"][field])
    for value in CONTRACT["options"][field]:
        p = payload({})
        p[field] = [value] if field == "exclusions" else value
        assert accepts(p), value
