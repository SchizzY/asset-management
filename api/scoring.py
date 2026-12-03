"""Risk-profile scoring, version scoring_v1.

Pure and deterministic: the same answers and date always give the same result.
The design and how the numbers were chosen is in docs/scoring.md. Any change to
a weight, point value, cut-off or limit is a new version, never an edit of v1,
because stored assessments record which version produced them.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from schemas import AssessmentRequest

VERSION = "scoring_v1"

PROFILES = ("conservative", "moderately_conservative", "balanced", "growth", "aggressive")
CONSERVATIVE, MODERATELY_CONSERVATIVE, BALANCED, GROWTH, AGGRESSIVE = range(5)

# Lower edge of each profile above Conservative, on the combined 0-100 score.
CUTOFFS = (28.0, 59.0, 84.0, 92.0)

# Points per answer, 0 = safest, 1 = riskiest. Spacing reflects the real gap between options.
POINTS: dict[str, dict[str, float]] = {
    "horizon": {"lt_2y": 0.0, "2_5y": 0.35, "5_10y": 0.75, "10y_plus": 1.0},
    "emergency_fund": {"none": 0.0, "lt_3m": 0.4, "3_6m": 0.8, "6m_plus": 1.0},
    "income_stability": {
        "no_earned_income": 0.2,
        "self_employed": 0.55,
        "variable": 0.6,
        "salaried": 1.0,
    },
    "liquid_net_worth_share": {"gt_50": 0.1, "25_50": 0.45, "10_25": 0.8, "lt_10": 1.0},
    "withdrawal_expected": {"yes": 0.0, "no": 1.0},
    "contributes_monthly": {"no": 0.0, "yes": 1.0},
    "primary_goal": {
        "capital_preservation": 0.0,
        "income": 0.3,
        "balanced_growth": 0.65,
        "aggressive_growth": 1.0,
    },
    "drawdown_reaction": {"sell_all": 0.0, "sell_some": 0.35, "hold": 0.75, "buy_more": 1.0},
    "max_loss": {"0": 0.0, "-5": 0.25, "-15": 0.65, "-30_plus": 1.0},
    "portfolio_preference": {"A": 0.15, "B": 0.55, "C": 1.0},
    "experience": {
        "none": 0.2,
        "funds_only": 0.6,
        "stocks_etfs": 1.0,
        "derivatives_leverage": 1.0,
    },
}

# Weights within each section; each section sums to 100.
CAPACITY_WEIGHTS = {
    "horizon": 30,
    "emergency_fund": 15,
    "liquid_net_worth_share": 15,
    "withdrawal_expected": 15,
    "income_stability": 12,
    "age": 8,
    "contributes_monthly": 5,
}
TOLERANCE_WEIGHTS = {
    "drawdown_reaction": 30,
    "max_loss": 25,
    "portfolio_preference": 20,
    "primary_goal": 15,
    "experience": 10,
}

# Capacity is a weighted power mean with this exponent: below 1, one weak answer
# pulls the score down more than a plain average would.
CAPACITY_POWER = 0.5

# How far the combined score moves from the weaker section towards the stronger one.
GAP_SHARE = 0.25

AGE_FULL_POINTS, AGE_ZERO_POINTS = 30, 75


@dataclass(frozen=True)
class Answers:
    """The answers that feed the score, in the API's option vocabulary."""

    year_of_birth: int
    horizon: str
    emergency_fund: str
    income_stability: str
    liquid_net_worth_share: str
    withdrawal_expected: str
    monthly_contribution: float
    primary_goal: str
    drawdown_reaction: str
    max_loss: str
    portfolio_preference: str
    experience: str

    @classmethod
    def from_request(cls, req: AssessmentRequest) -> Answers:
        return cls(**{f: getattr(req, f) for f in cls.__dataclass_fields__})


@dataclass(frozen=True)
class Limit:
    code: str
    max_profile: str
    reason: str


@dataclass(frozen=True)
class Contribution:
    question: str
    answer: str
    points: float
    weight: int


@dataclass(frozen=True)
class Result:
    version: str
    profile: str
    capacity: float
    tolerance: float
    combined: float
    score_profile: str
    limits: tuple[Limit, ...]
    binding_limit: Limit | None
    capacity_breakdown: tuple[Contribution, ...]
    tolerance_breakdown: tuple[Contribution, ...]
    cutoffs: tuple[float, ...]
    age: int
    as_of: str

    def to_record(self) -> dict:
        """Plain JSON types only, so a stored JSONB record equals a fresh to_record()."""
        return json.loads(json.dumps(asdict(self)))


def age_on(year_of_birth: int, as_of: date) -> int:
    return as_of.year - year_of_birth


def age_points(age: int) -> float:
    span = AGE_ZERO_POINTS - AGE_FULL_POINTS
    return min(max((AGE_ZERO_POINTS - age) / span, 0.0), 1.0)


def _weighted_power_mean(items: list[Contribution], p: float) -> float:
    total = sum(c.weight for c in items)
    if p == 1:
        return sum(c.weight * c.points for c in items) / total
    return (sum(c.weight * c.points**p for c in items) / total) ** (1 / p)


def capacity_breakdown(a: Answers, age: int) -> tuple[Contribution, ...]:
    answers = {
        "horizon": a.horizon,
        "emergency_fund": a.emergency_fund,
        "liquid_net_worth_share": a.liquid_net_worth_share,
        "withdrawal_expected": a.withdrawal_expected,
        "income_stability": a.income_stability,
        "contributes_monthly": "yes" if a.monthly_contribution > 0 else "no",
    }
    items = [Contribution(q, v, POINTS[q][v], CAPACITY_WEIGHTS[q]) for q, v in answers.items()]
    items.append(Contribution("age", str(age), age_points(age), CAPACITY_WEIGHTS["age"]))
    return tuple(items)


def tolerance_breakdown(a: Answers) -> tuple[Contribution, ...]:
    return tuple(
        Contribution(q, getattr(a, q), POINTS[q][getattr(a, q)], w)
        for q, w in TOLERANCE_WEIGHTS.items()
    )


def capacity_score(a: Answers, age: int) -> float:
    return 100 * _weighted_power_mean(list(capacity_breakdown(a, age)), CAPACITY_POWER)


def tolerance_score(a: Answers) -> float:
    return 100 * _weighted_power_mean(list(tolerance_breakdown(a)), 1)


def combine(capacity: float, tolerance: float) -> float:
    """Combined score as stored and shown, rounded to 2 dp. Banding uses this exact value,
    so a customer shown 92.00 is always in the band that starts at 92."""
    low, high = sorted((capacity, tolerance))
    return round(low + GAP_SHARE * (high - low), 2)


def band(combined: float) -> int:
    return sum(combined >= c for c in CUTOFFS)


def limits_for(a: Answers) -> tuple[Limit, ...]:
    """Hard limits that fired, strictest first. Each caps the profile; none can raise it."""
    fired: list[tuple[int, str, str]] = []
    if a.horizon == "lt_2y":
        fired.append((CONSERVATIVE, "short_horizon", "Money is needed within 2 years."))
    if a.max_loss == "0":
        fired.append((CONSERVATIVE, "no_loss", "Can't accept any loss in a year."))
    if a.drawdown_reaction == "sell_all":
        fired.append(
            (MODERATELY_CONSERVATIVE, "sells_all", "Would sell everything after a 20% fall.")
        )
    if a.drawdown_reaction != "buy_more":
        fired.append(
            (GROWTH, "not_buying_dips", "Aggressive requires buying more after a 20% fall.")
        )
    fired.sort(key=lambda f: f[0])
    return tuple(Limit(code, PROFILES[cap], reason) for cap, code, reason in fired)


def score(a: Answers, as_of: date) -> Result:
    age = age_on(a.year_of_birth, as_of)
    cap_items = capacity_breakdown(a, age)
    tol_items = tolerance_breakdown(a)
    capacity = 100 * _weighted_power_mean(list(cap_items), CAPACITY_POWER)
    tolerance = 100 * _weighted_power_mean(list(tol_items), 1)
    combined = combine(capacity, tolerance)
    by_score = band(combined)
    limits = limits_for(a)
    binding = limits[0] if limits and PROFILES.index(limits[0].max_profile) < by_score else None
    final = PROFILES.index(binding.max_profile) if binding else by_score
    return Result(
        version=VERSION,
        profile=PROFILES[final],
        capacity=round(capacity, 2),
        tolerance=round(tolerance, 2),
        combined=combined,
        score_profile=PROFILES[by_score],
        limits=limits,
        binding_limit=binding,
        capacity_breakdown=cap_items,
        tolerance_breakdown=tol_items,
        cutoffs=CUTOFFS,
        age=age,
        as_of=as_of.isoformat(),
    )
