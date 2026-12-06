import itertools
import json
from dataclasses import replace
from datetime import date
from typing import get_args

import pytest
from pydantic.alias_generators import to_camel

from app.services import scoring
from app.schemas import AssessmentRequest
from app.services.scoring import PROFILES, V1, Answers

AS_OF = date(2026, 12, 3)


def score(a: Answers, as_of: date) -> scoring.Result:
    """This file pins scoring_v1, which stays unchanged for stored assessments; v2 is in test_scoring_v2.py."""
    return scoring.score(a, as_of, V1)

ORDER = {q: list(points) for q, points in scoring.POINTS.items()}
CAPACITY_QS = ["horizon", "emergency_fund", "income_stability", "liquid_net_worth_share", "withdrawal_expected"]
TOLERANCE_QS = list(scoring.TOLERANCE_WEIGHTS)
AGES = [18, 25, 30, 40, 50, 60, 70, 75, 90, 110]


def answers(age, h, e, inc, nw, wd, contrib, goal, dd, ml, pf, ex) -> Answers:
    """Answers by option index, safest first, matching the scoring simulation."""
    pick = lambda q, i: ORDER[q][i]  # noqa: E731
    return Answers(
        year_of_birth=AS_OF.year - age,
        horizon=pick("horizon", h),
        emergency_fund=pick("emergency_fund", e),
        income_stability=pick("income_stability", inc),
        liquid_net_worth_share=pick("liquid_net_worth_share", nw),
        withdrawal_expected=pick("withdrawal_expected", wd),
        monthly_contribution=500.0 if contrib else 0.0,
        primary_goal=pick("primary_goal", goal),
        drawdown_reaction=pick("drawdown_reaction", dd),
        max_loss=pick("max_loss", ml),
        portfolio_preference=pick("portfolio_preference", pf),
        experience=pick("experience", ex),
    )


# The 22 example customers signed off on 2026-12-03 (docs/scoring.md), with their v1 labels.
EXAMPLES = [
    ("Retiree drawing income soon", answers(72, 1, 3, 0, 1, 0, 0, 1, 1, 1, 0, 1), "conservative"),
    ("Saving for a house deposit in 18m", answers(28, 0, 2, 3, 2, 1, 1, 2, 2, 2, 1, 2), "conservative"),
    ("Wants no loss at all", answers(45, 3, 3, 3, 3, 1, 1, 0, 0, 0, 0, 0), "conservative"),
    ("High capacity, sells at the bottom", answers(40, 3, 3, 3, 2, 1, 1, 2, 0, 2, 1, 1), "moderately_conservative"),
    ("Pre-retiree, cautious", answers(57, 2, 2, 3, 1, 1, 1, 1, 1, 1, 0, 1), "moderately_conservative"),
    ("Nervous, sells some, picks A", answers(50, 2, 2, 3, 2, 1, 1, 0, 1, 2, 0, 1), "moderately_conservative"),
    ("Income seeker, sells some", answers(62, 2, 3, 0, 2, 1, 0, 1, 1, 2, 0, 1), "moderately_conservative"),
    ("Wealthy but timid", answers(48, 3, 3, 3, 3, 1, 1, 1, 1, 2, 0, 2), "moderately_conservative"),
    ("Thin buffer, keen investor", answers(25, 3, 0, 2, 0, 1, 1, 3, 3, 3, 2, 3), "balanced"),
    ("Mid-career, middle answers", answers(45, 2, 2, 3, 2, 1, 1, 2, 2, 2, 1, 2), "balanced"),
    ("60, steady, holds through drops", answers(60, 2, 3, 3, 2, 1, 1, 2, 2, 2, 1, 2), "balanced"),
    ("Young, small buffer, holds", answers(35, 3, 1, 2, 2, 1, 1, 2, 2, 2, 1, 1), "balanced"),
    ("Fine finances, 2-5y, holds, B", answers(42, 1, 2, 3, 2, 1, 1, 2, 2, 2, 1, 2), "balanced"),
    ("Long horizon, holds, B, funds", answers(38, 3, 2, 3, 2, 1, 1, 2, 2, 2, 1, 1), "balanced"),
    ("Keen, but most of net worth here", answers(35, 3, 2, 3, 0, 1, 1, 3, 3, 3, 2, 2), "balanced"),
    ("Keen but no experience", answers(40, 3, 3, 1, 2, 1, 1, 3, 3, 3, 2, 0), "growth"),
    ("Buys the dip, 5-10y, solid", answers(44, 2, 3, 3, 2, 1, 1, 3, 3, 3, 2, 2), "growth"),
    ("Aggressive goal, holds, -30, C", answers(36, 3, 2, 2, 2, 1, 1, 3, 2, 3, 2, 2), "growth"),
    ("Long horizon, keen, holds", answers(33, 3, 3, 3, 3, 1, 1, 3, 2, 3, 2, 2), "growth"),
    ("50, wealthy, holds, picks C", answers(50, 3, 3, 3, 3, 1, 1, 3, 2, 3, 2, 3), "growth"),
    ("Young, wealthy, buys the dip", answers(30, 3, 3, 3, 3, 1, 1, 3, 3, 3, 2, 2), "aggressive"),
    ("Seasoned, buys dips, long horizon", answers(42, 3, 3, 3, 3, 1, 1, 3, 3, 3, 2, 3), "aggressive"),
]


@pytest.mark.parametrize("name,a,expected", EXAMPLES, ids=[e[0] for e in EXAMPLES])
def test_example_customers(name, a, expected) -> None:
    assert score(a, AS_OF).profile == expected


def test_weights_sum_to_100() -> None:
    assert sum(scoring.CAPACITY_WEIGHTS.values()) == 100
    assert sum(scoring.TOLERANCE_WEIGHTS.values()) == 100


def test_points_ordered_safest_to_riskiest() -> None:
    for q, points in scoring.POINTS.items():
        values = list(points.values())
        assert values == sorted(values), q
        assert all(0 <= v <= 1 for v in values), q


def _capacity_combos():
    for combo in itertools.product(*(range(len(ORDER[q])) for q in CAPACITY_QS)):
        for contrib in (0, 1):
            yield dict(zip(CAPACITY_QS, combo)), contrib


def _cap_answers(idx, contrib, age):
    base = EXAMPLES[0][1]
    return replace(
        base,
        year_of_birth=AS_OF.year - age,
        monthly_contribution=500.0 if contrib else 0.0,
        **{q: ORDER[q][i] for q, i in idx.items()},
    )


@pytest.mark.parametrize("version", list(scoring.VERSIONS.values()), ids=list(scoring.VERSIONS))
def test_capacity_monotonic_exhaustive(version) -> None:
    # Every capacity answer combination x ages: a riskier answer or a younger age never lowers capacity.
    cap = lambda a, age: scoring.capacity_score(a, age, version)  # noqa: E731
    for idx, contrib in _capacity_combos():
        for age in AGES:
            a = _cap_answers(idx, contrib, age)
            c = cap(a, age)
            assert 0 <= c <= 100
            for q in CAPACITY_QS:
                if idx[q] + 1 < len(ORDER[q]):
                    b = _cap_answers({**idx, q: idx[q] + 1}, contrib, age)
                    assert cap(b, age) >= c - 1e-9, (idx, q, age)
            if not contrib:
                assert cap(_cap_answers(idx, 1, age), age) >= c - 1e-9
            assert cap(a, age - 1) >= c - 1e-9


HIGH_CAPACITY = answers(30, 3, 3, 3, 3, 1, 1, 0, 0, 0, 0, 0)


def _tol_answers(idx, base=HIGH_CAPACITY):
    # High capacity, so the tolerance answers alone can reach every band.
    return replace(base, **{q: ORDER[q][i] for q, i in idx.items()})


def _tolerance_combos():
    for combo in itertools.product(*(range(len(ORDER[q])) for q in TOLERANCE_QS)):
        yield dict(zip(TOLERANCE_QS, combo))


def test_tolerance_monotonic_exhaustive() -> None:
    for idx in _tolerance_combos():
        t = scoring.tolerance_score(_tol_answers(idx))
        assert 0 <= t <= 100
        for q in TOLERANCE_QS:
            if idx[q] + 1 < len(ORDER[q]):
                assert scoring.tolerance_score(_tol_answers({**idx, q: idx[q] + 1})) >= t - 1e-9


def test_combine_and_band_monotonic() -> None:
    grid = [x / 2 for x in range(201)]
    for c in grid:
        for t in grid:
            s = scoring.combine(c, t)
            assert min(c, t) <= s <= max(c, t)
            if c + 0.5 <= 100:
                assert scoring.combine(c + 0.5, t) >= s
            if t + 0.5 <= 100:
                assert scoring.combine(c, t + 0.5) >= s
    assert [scoring.band(x, V1) for x in grid] == sorted(scoring.band(x, V1) for x in grid)


def test_limits_never_raise_and_loosen_with_riskier_answers() -> None:
    seen_bands = set()

    def cap(a):
        lim = scoring.limits_for(a, V1)
        return PROFILES.index(lim[0].max_profile) if lim else len(PROFILES) - 1

    for idx in _tolerance_combos():
        for h in range(len(ORDER["horizon"])):
            a = replace(_tol_answers(idx), horizon=ORDER["horizon"][h])
            r = score(a, AS_OF)
            seen_bands.add(r.score_profile)
            assert PROFILES.index(r.profile) <= PROFILES.index(r.score_profile)
            assert PROFILES.index(r.profile) == min(cap(a), PROFILES.index(r.score_profile))
            for q in TOLERANCE_QS:
                if idx[q] + 1 < len(ORDER[q]):
                    b = replace(_tol_answers({**idx, q: idx[q] + 1}), horizon=a.horizon)
                    assert cap(b) >= cap(a)
            if h + 1 < len(ORDER["horizon"]):
                assert cap(replace(a, horizon=ORDER["horizon"][h + 1])) >= cap(a)
    assert seen_bands == set(PROFILES)


def test_every_profile_reachable() -> None:
    seen = {score(a, AS_OF).profile for _, a, _ in EXAMPLES}
    assert seen == set(PROFILES)


def test_aggressive_requires_buying_more() -> None:
    best = answers(30, 3, 3, 3, 3, 1, 1, 3, 3, 3, 2, 3)
    assert score(best, AS_OF).profile == "aggressive"
    held = replace(best, drawdown_reaction="hold")
    r = score(held, AS_OF)
    assert r.profile == "growth"
    assert r.binding_limit.code == "not_buying_dips"


def test_explains_binding_limit() -> None:
    r = score(EXAMPLES[1][1], AS_OF)  # house deposit in 18 months
    assert r.score_profile != "conservative"
    assert r.profile == "conservative"
    assert r.binding_limit.code == "short_horizon"


def test_no_binding_limit_when_score_is_already_lower() -> None:
    r = score(EXAMPLES[0][1], AS_OF)  # retiree, scores conservative on its own
    assert r.binding_limit is None
    assert r.profile == r.score_profile == "conservative"


def test_deterministic_and_serialisable() -> None:
    a = EXAMPLES[9][1]
    first = score(a, AS_OF).to_record()
    assert all(score(a, AS_OF).to_record() == first for _ in range(5))
    assert first["version"] == "scoring_v1"
    assert first["as_of"] == "2026-12-03"
    assert {c["question"] for c in first["capacity_breakdown"]} == set(scoring.CAPACITY_WEIGHTS)


def test_age_uses_submission_date() -> None:
    a = EXAMPLES[9][1]
    assert score(a, date(2026, 12, 3)).age == 45
    assert score(a, date(2036, 12, 3)).age == 55
    assert score(a, date(2036, 12, 3)).capacity < score(a, date(2026, 12, 3)).capacity


@pytest.mark.parametrize("question", [q for q in scoring.POINTS if q != "contributes_monthly"])
def test_option_values_match_api_schema(question) -> None:
    # Every option the API accepts has points, and nothing else does; a mismatch would 500.
    annotation = AssessmentRequest.model_fields[question].annotation
    assert set(get_args(annotation)) == set(scoring.POINTS[question])


def test_answers_from_request() -> None:
    req = AssessmentRequest.model_validate(
        {
            "yearOfBirth": 1990, "horizon": "10y_plus", "initialAmount": 250000,
            "monthlyContribution": 0, "emergencyFund": "6m_plus", "incomeStability": "salaried",
            "liquidNetWorthShare": "10_25", "withdrawalExpected": "no",
            "primaryGoal": "balanced_growth", "drawdownReaction": "hold", "maxLoss": "-15",
            "portfolioPreference": "B", "experience": "stocks_etfs", "baseCurrency": "AED",
            "exclusions": ["no_crypto"], "notes": None,
        }
    )
    r = score(Answers.from_request(req), AS_OF)
    assert r.age == 36
    assert r.profile == "balanced"
    contrib = {c.question: c.answer for c in r.capacity_breakdown}
    assert contrib["contributes_monthly"] == "no"


def test_signed_off_numbers_are_pinned() -> None:
    # docs/scoring.md, agreed 2026-12-03. Changing any of these means scoring_v2.
    assert V1.name == "scoring_v1"
    assert V1.cutoffs == (28.0, 59.0, 84.0, 92.0)
    assert V1.capacity_power == 0.5
    assert scoring.GAP_SHARE == 0.25
    assert scoring.CAPACITY_WEIGHTS == {
        "horizon": 30, "emergency_fund": 15, "liquid_net_worth_share": 15,
        "withdrawal_expected": 15, "income_stability": 12, "age": 8, "contributes_monthly": 5,
    }
    assert scoring.TOLERANCE_WEIGHTS == {
        "drawdown_reaction": 30, "max_loss": 25, "portfolio_preference": 20,
        "primary_goal": 15, "experience": 10,
    }
    assert {q: list(p.values()) for q, p in scoring.POINTS.items()} == {
        "horizon": [0.0, 0.35, 0.75, 1.0],
        "emergency_fund": [0.0, 0.4, 0.8, 1.0],
        "income_stability": [0.2, 0.55, 0.6, 1.0],
        "liquid_net_worth_share": [0.1, 0.45, 0.8, 1.0],
        "withdrawal_expected": [0.0, 1.0],
        "contributes_monthly": [0.0, 1.0],
        "primary_goal": [0.0, 0.3, 0.65, 1.0],
        "drawdown_reaction": [0.0, 0.35, 0.75, 1.0],
        "max_loss": [0.0, 0.25, 0.65, 1.0],
        "portfolio_preference": [0.15, 0.55, 1.0],
        "experience": [0.2, 0.6, 1.0, 1.0],
    }


@pytest.mark.parametrize("age,points", [(18, 1.0), (30, 1.0), (75, 0.0), (110, 0.0)])
def test_age_points(age, points) -> None:
    assert scoring.age_points(age) == points
    assert scoring.age_points(52) == pytest.approx(0.5111, abs=1e-4)


def test_score_is_banded_as_shown() -> None:
    # Raw 91.9986 is stored and shown as 92.00, so it is Aggressive, not Growth.
    assert scoring.combine(94.994, 91.0) == 92.0
    assert scoring.band(scoring.combine(94.994, 91.0), V1) == scoring.AGGRESSIVE
    assert scoring.band(91.99, V1) == scoring.GROWTH
    assert [scoring.band(c, V1) for c in V1.cutoffs] == [1, 2, 3, 4]


def test_sells_all_caps_a_high_scorer() -> None:
    a = replace(HIGH_CAPACITY, primary_goal="aggressive_growth", drawdown_reaction="sell_all",
                max_loss="-30_plus", portfolio_preference="C", experience="stocks_etfs")
    r = score(a, AS_OF)
    assert scoring.PROFILES.index(r.score_profile) > scoring.MODERATELY_CONSERVATIVE
    assert r.profile == "moderately_conservative"
    assert r.binding_limit.code == "sells_all"


def test_no_binding_limit_when_cap_equals_score_band() -> None:
    # Growth-scoring customer who holds: the Growth cap fires but lowers nothing.
    a = EXAMPLES[17][1]  # "Aggressive goal, holds, -30, C"
    r = score(a, AS_OF)
    assert r.score_profile == r.profile == "growth"
    assert [lim.code for lim in r.limits] == ["not_buying_dips"]
    assert r.binding_limit is None


def test_record_round_trips_through_json() -> None:
    rec = score(EXAMPLES[1][1], AS_OF).to_record()
    assert json.loads(json.dumps(rec)) == rec
    assert rec["binding_limit"]["code"] == "short_horizon"


def test_answers_from_stored_inputs_skip_todays_validation() -> None:
    # Stored years ago at 110: re-validating today would reject it, re-scoring must not.
    a = EXAMPLES[0][1]
    inputs = {to_camel(f): getattr(a, f) for f in Answers.__dataclass_fields__}
    inputs |= {"yearOfBirth": 1900, "baseCurrency": "USD", "notes": None}
    assert Answers.from_inputs(inputs) == replace(a, year_of_birth=1900)


@pytest.mark.parametrize(
    "profile, band_text",
    [
        ("conservative", "(below 28)"),
        ("balanced", "(59 to under 84)"),
        ("aggressive", "(92 or above)"),
    ],
)
def test_explain_names_the_band(profile, band_text) -> None:
    r = next(score(a, AS_OF) for _, a, _ in EXAMPLES if score(a, AS_OF).score_profile == profile)
    [first, *_] = scoring.explain(r.to_record())
    assert f"combine to {r.combined:.2f}, in the {profile} band {band_text}." in first


def test_explain_adds_binding_limit_only() -> None:
    rec = score(EXAMPLES[1][1], AS_OF).to_record()  # short horizon binds
    assert scoring.explain(rec)[1:] == ["Capped at conservative: Money is needed within 2 years."]
    rec = score(EXAMPLES[17][1], AS_OF).to_record()  # growth cap fires, doesn't bind
    assert len(scoring.explain(rec)) == 1
