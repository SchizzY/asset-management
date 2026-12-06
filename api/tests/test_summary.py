"""The "In plain words" AI summary: the facts it gets, the check on its answer, and
the endpoint (stored once, never shown if it fails the check). The model is never
called here: summary.generate is replaced with a fake."""

import pytest

from app.services import summary
from app.db.models import AssessmentSummary


@pytest.fixture
def stored(client, payload):
    """A real POST, so the FakeSession holds a scored row with a portfolio."""
    res = client.post("/assessments", json={**payload, "exclusions": ["none"]})
    assert res.status_code == 201
    return res.json()["id"]


@pytest.fixture
def given(client, stored):
    from app.controllers.assessments import load  # noqa: F401  (the same facts the endpoint builds)
    from app.schemas import AssessmentResult

    return summary.facts(AssessmentResult.model_validate(client.get(f"/assessments/{stored}").json()))


def a_good_summary(given) -> str:
    big = max(given["funds"], key=lambda f: f["weight_pct"])
    return (
        f"Your profile is {given['profile']}, so most of your money leans towards shares "
        f"({given['mix_pct']['shares']}%). The largest part is in {big['ticker']}, which fell "
        f"{abs(big['worst_fall_3y_pct'])}% at its worst in recent years. Expect ups and downs."
    )


# ---------- facts ----------


def test_facts_hold_only_what_the_page_shows(given):
    assert set(given) == {
        "profile", "profiles_from_safest", "answer_that_limited_the_profile", "average_fee_per_year_pct",
        "currency", "mix_pct", "funds", "situations",
    }
    assert round(sum(given["mix_pct"].values())) == 100
    assert all(f["ticker"] for f in given["funds"])


def test_facts_never_include_the_free_text_notes(client, payload):
    secret = "Saving for my divorce lawyer"
    res = client.post("/assessments", json={**payload, "notes": secret})
    from app.schemas import AssessmentResult

    result = AssessmentResult.model_validate(client.get(f"/assessments/{res.json()['id']}").json())
    assert secret not in str(summary.facts(result))


@pytest.mark.parametrize("exclusions", [["sharia_only"], ["no_crypto", "esg_preference"]])
def test_facts_never_include_who_or_their_answers(client, payload, exclusions):
    """Accounts and crypto-shredding: the model never gets the user, their amounts, their
    age or year of birth, or their exclusion codes, and the API's result has no user field."""
    from conftest import TEST_USER
    from app.schemas import AssessmentCreated, AssessmentResult

    answers = {**payload, "yearOfBirth": 1977, "initialAmount": 98765.43,
               "monthlyContribution": 1234.56, "exclusions": exclusions}
    res = client.post("/assessments", json=answers)
    result = AssessmentResult.model_validate(client.get(f"/assessments/{res.json()['id']}").json())
    given = summary.facts(result)
    text = str(given)
    for value in (TEST_USER, "1977", "98765", "98,765", "1234.56", "1,234", *exclusions):
        assert value not in text, value

    def keys(x):  # every key at any depth: none about age, birth, amounts or the user
        if isinstance(x, dict):
            return set(x) | set().union(*(keys(v) for v in x.values()))
        if isinstance(x, list):
            return set().union(*(keys(v) for v in x)) if x else set()
        return set()

    banned = ("age", "birth", "amount", "contribution", "user", "email", "exclusion", "notes")
    assert not [k for k in keys(given) if set(k.split("_")) & set(banned)]
    for model in (AssessmentResult, AssessmentCreated):
        assert not any("user" in name or "email" in name for name in model.model_fields)


# ---------- the check ----------


def test_a_faithful_summary_passes(given):
    assert summary.check(a_good_summary(given), given) is None


@pytest.mark.parametrize(
    "bad, why",
    [
        ("Your portfolio returned 41.7% last year.", "number not in the facts"),
        ("Most of it is in VOO, a large US fund.", "unknown ticker-like word: VOO"),
        ("You should buy more shares when prices fall.", "advice wording"),
        ("These funds will rise over time.", "advice wording"),
        ("Returns are guaranteed.", "advice wording"),
        ("", "empty"),
        ("Word " * 300, "too long"),
    ],
)
def test_an_unfaithful_summary_is_rejected(given, bad, why):
    assert why in (summary.check(bad, given) or "")


# ---------- endpoint ----------


@pytest.fixture
def model(monkeypatch):
    """A fake model: returns `answer` and counts calls."""
    calls = []

    class Fake:
        answer = None

        async def __call__(self, given):
            calls.append(given)
            return self.answer

    fake = Fake()
    monkeypatch.setattr(summary, "generate", fake)
    fake.calls = calls
    return fake


def test_summary_is_written_once_then_stored(client, stored, given, model, fake_session):
    model.answer = a_good_summary(given)
    first = client.get(f"/assessments/{stored}/summary").json()
    again = client.get(f"/assessments/{stored}/summary").json()

    assert first["text"] == model.answer == again["text"]
    assert first["model"] == summary.MODEL and first["promptVersion"] == summary.PROMPT_VERSION
    assert len(model.calls) == 1  # the second visit read the stored one
    saved = [o for o in fake_session.added if isinstance(o, AssessmentSummary)]
    assert len(saved) == 1 and saved[0].facts == given  # what the model was given is kept


def test_a_rejected_answer_is_not_shown_or_stored(client, stored, model, fake_session):
    model.answer = "Your money will rise 12% a year in VOO."
    assert client.get(f"/assessments/{stored}/summary").json()["text"] is None
    assert not [o for o in fake_session.added if isinstance(o, AssessmentSummary)]


def test_no_model_means_no_summary(client, stored, model):
    model.answer = None
    assert client.get(f"/assessments/{stored}/summary").json() == {
        "text": None, "model": None, "promptVersion": None, "createdAt": None,
    }


def test_unknown_assessment_has_no_summary(client, model):
    assert client.get("/assessments/not-an-id/summary").status_code == 404
    assert client.get("/assessments/00000000-0000-4000-8000-000000000000/summary").status_code == 404
    assert model.calls == []


def test_generate_without_a_key_returns_none(monkeypatch):
    import asyncio

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    assert asyncio.run(summary.generate({"funds": []})) is None


def test_the_prompt_for_this_version_is_a_file():
    import re

    assert summary.SYSTEM_PROMPT.strip()
    assert summary.SYSTEM_PROMPT == (summary.PROMPTS_DIR / f"{summary.PROMPT_VERSION}.md").read_text()
    versions = [p.name for p in summary.PROMPTS_DIR.glob("*.md") if p.name != "README.md"]
    assert f"{summary.PROMPT_VERSION}.md" in versions
    assert all(re.fullmatch(r"summary_v\d+\.md", name) for name in versions), versions


# Released prompts, by sha256 of the file. Stored summaries name their version, so a
# released file never changes: a new prompt is a new file (app/prompts/README.md).
RELEASED_PROMPTS = {
    "summary_v2": "e7786cde2c6e91136add4dc86f03cd46d9671cf14aa70fea49a383af051984fa",
}


def test_released_prompts_are_never_edited():
    import hashlib

    assert summary.PROMPT_VERSION in RELEASED_PROMPTS
    for version, sha in RELEASED_PROMPTS.items():
        data = (summary.PROMPTS_DIR / f"{version}.md").read_bytes()
        assert hashlib.sha256(data).hexdigest() == sha, f"{version}.md was edited"


# ---------- model health: not_configured | ready | cooling_down ----------


@pytest.fixture
def clock(monkeypatch):
    """A fake time.monotonic() the test moves by hand."""
    now = [1000.0]
    monkeypatch.setattr(summary.time, "monotonic", lambda: now[0])
    return now


def test_fresh_health_with_a_key_is_ready(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    assert summary.ModelHealth().state == "ready"


def test_fresh_health_without_a_key_is_not_configured(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    health = summary.ModelHealth()
    assert health.state == "not_configured"
    assert health.info() == {"last_success_at": None, "last_failure_at": None, "last_failure_kind": None}


def test_a_failure_starts_the_cooldown_and_records_its_kind(monkeypatch, clock):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    health = summary.ModelHealth()
    health.record_failure("ConnectTimeout")
    assert health.state == "cooling_down"
    assert health.cooling_down
    info = health.info()
    assert info["last_failure_kind"] == "ConnectTimeout"
    assert info["last_failure_at"] and info["last_success_at"] is None


def test_ready_again_once_the_cooldown_has_passed(monkeypatch, clock):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    health = summary.ModelHealth()
    health.record_failure("ConnectError")
    clock[0] += summary.COOLDOWN_S - 0.001
    assert health.state == "cooling_down"
    clock[0] += 0.001
    assert health.state == "ready"
    assert health.info()["last_failure_kind"] == "ConnectError"  # still shown to admins


def test_a_success_records_when():
    health = summary.ModelHealth()
    health.record_success()
    info = health.info()
    assert info["last_success_at"] and info["last_failure_at"] is None


def test_status_and_last_outcomes_read_the_module_instance(monkeypatch, clock):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setattr(summary, "model_health", summary.ModelHealth())
    assert summary.status() == "ready"
    summary.model_health.record_failure("HTTPStatusError")
    assert summary.status() == "cooling_down"
    assert summary.last_outcomes()["last_failure_kind"] == "HTTPStatusError"
