"""Payload and response for POST /assessments.

The payload mirrors the frontend's zod schema and `toSubmission()` in
web/src/lib/questionnaire/schema.ts, but trusts none of it: every field is
re-validated here. Option values must match web/src/lib/questionnaire/options.ts.
"""

import math
import re
import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel

# Bump when the payload shape changes; stored on every assessment.
INPUT_VERSION = 1

MIN_AGE, MAX_AGE = 18, 110
MAX_AMOUNT = 1_000_000_000_000  # sanity ceiling, not a product limit
MAX_NOTES = 1000

# Control characters other than tab / newline / carriage return.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

Horizon = Literal["lt_2y", "2_5y", "5_10y", "10y_plus"]
EmergencyFund = Literal["none", "lt_3m", "3_6m", "6m_plus"]
IncomeStability = Literal["salaried", "variable", "self_employed", "no_earned_income"]
LiquidNetWorthShare = Literal["lt_10", "10_25", "25_50", "gt_50"]
YesNo = Literal["yes", "no"]
PrimaryGoal = Literal["capital_preservation", "income", "balanced_growth", "aggressive_growth"]
DrawdownReaction = Literal["sell_all", "sell_some", "hold", "buy_more"]
MaxLoss = Literal["0", "-5", "-15", "-30_plus"]
PortfolioPreference = Literal["A", "B", "C"]
Experience = Literal["none", "funds_only", "stocks_etfs", "derivatives_leverage"]
BaseCurrency = Literal["USD", "AED", "EUR", "GBP"]
Exclusion = Literal["none", "no_crypto", "sharia_only", "esg_preference"]


def _money(v: float, *, allow_zero: bool) -> float:
    if not math.isfinite(v):
        raise ValueError("must be a finite number")
    if v < 0 or (v == 0 and not allow_zero):
        raise ValueError("must be more than zero" if not allow_zero else "must not be negative")
    if v > MAX_AMOUNT:
        raise ValueError("is unrealistically large")
    if round(v, 2) != v:
        raise ValueError("must have at most two decimal places")
    return v


class AssessmentRequest(BaseModel):
    # strict: no coercion ("1985" is not a year, true is not 1).
    # forbid: unknown keys are rejected rather than silently dropped.
    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        alias_generator=to_camel,
        populate_by_name=False,
        frozen=True,
    )

    # Section A — risk capacity
    year_of_birth: int
    horizon: Horizon
    initial_amount: float
    monthly_contribution: float
    emergency_fund: EmergencyFund
    income_stability: IncomeStability
    liquid_net_worth_share: LiquidNetWorthShare
    withdrawal_expected: YesNo

    # Section B — risk tolerance
    primary_goal: PrimaryGoal
    drawdown_reaction: DrawdownReaction
    max_loss: MaxLoss
    portfolio_preference: PortfolioPreference
    experience: Experience

    # Section C — constraints
    base_currency: BaseCurrency
    exclusions: list[Exclusion] = Field(min_length=1, max_length=4)
    notes: str | None = Field(max_length=MAX_NOTES)

    @field_validator("initial_amount", "monthly_contribution", mode="before")
    @classmethod
    def _numbers_only(cls, v: object) -> object:
        # Strict float still accepts ints, which is fine; reject bools explicitly.
        if isinstance(v, bool):
            raise ValueError("must be a number")
        return v

    @field_validator("year_of_birth")
    @classmethod
    def _adult(cls, v: int) -> int:
        age = date.today().year - v
        if not MIN_AGE <= age <= MAX_AGE:
            raise ValueError(f"age must be between {MIN_AGE} and {MAX_AGE}")
        return v

    @field_validator("initial_amount")
    @classmethod
    def _initial(cls, v: float) -> float:
        return _money(v, allow_zero=False)

    @field_validator("monthly_contribution")
    @classmethod
    def _monthly(cls, v: float) -> float:
        return _money(v, allow_zero=True)

    @field_validator("exclusions")
    @classmethod
    def _exclusions(cls, v: list[str]) -> list[str]:
        if len(set(v)) != len(v):
            raise ValueError("must not contain duplicates")
        if "none" in v and len(v) > 1:
            raise ValueError("'none' cannot be combined with other exclusions")
        return v

    @field_validator("notes")
    @classmethod
    def _notes(cls, v: str | None) -> str | None:
        if v is None:
            return None
        if _CONTROL.search(v):
            raise ValueError("contains control characters")
        return v.strip() or None


class _Out(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, validate_by_name=True, frozen=True)


class BindingLimit(_Out):
    code: str
    max_profile: str
    reason: str


class AssessmentCreated(_Out):
    """Response to POST /assessments. The full explanation is in the stored record."""

    id: uuid.UUID
    message: str = "assessments"
    profile: str
    scoring_version: str
    # The hard limit that lowered the profile, if one did.
    binding_limit: BindingLimit | None
    reasons: list[str]


class Holding(_Out):
    """One line of the portfolio. ticker None: held as plain cash, no fund."""

    sleeve: str
    weight: float
    ticker: str | None
    name: str | None
    expense_ratio_pct: float | None
    filled_from: str
    notes: list[str]
    initial_amount: float
    monthly_amount: float


class Portfolio(_Out):
    version: str
    base_currency: str
    exclusions: list[str]
    targets_variant: str
    crypto_moved_by: list[str]
    fx_note: str
    universe_as_of: str
    lines: list[Holding]


class Metrics(_Out):
    source: str  # live | snapshot | unavailable
    reason: str | None
    last_close: float | None
    last_close_date: str | None
    # Explicit aliases: to_camel would give "return1YPct".
    return_1y_pct: float | None = Field(alias="return1yPct")
    return_3y_annualised_pct: float | None = Field(alias="return3yAnnualisedPct")
    volatility_1y_pct: float | None = Field(alias="volatility1yPct")
    max_drawdown_3y_pct: float | None = Field(alias="maxDrawdown3yPct")
    notes: list[str]


class MarketDataOut(_Out):
    source: str  # live | snapshot | mixed | unavailable
    fetched_at: str
    snapshot_as_of: str | None
    by_ticker: dict[str, Metrics]


class AssessmentResult(_Out):
    """Response to GET /assessments/{id}: the stored result, plus prices fetched now."""

    id: uuid.UUID
    created_at: datetime
    profile: str
    scoring_version: str
    binding_limit: BindingLimit | None
    reasons: list[str]
    portfolio: Portfolio
    market_data: MarketDataOut


class AssessmentListItem(_Out):
    """One row of GET /assessments: what the account page lists. Never the answers."""

    id: uuid.UUID
    created_at: datetime
    profile: str
    scoring_version: str
    recommendation_version: str


class SummaryOut(_Out):
    """Response to GET /assessments/{id}/summary. text None: no summary to show."""

    text: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    created_at: datetime | None = None


# ---------- events and stats ----------


class EventIn(BaseModel):
    """POST /events: a questionnaire step the browser reports (via the Next server).

    Only these three types and a part letter; nothing else is accepted.
    """

    model_config = ConfigDict(extra="forbid", alias_generator=to_camel, populate_by_name=False)

    type: Literal["questionnaire_started", "step_completed", "review_opened"]
    visit_id: uuid.UUID
    part: Literal["A", "B", "C"] | None = None

    @model_validator(mode="after")
    def _part_only_for_steps(self) -> "EventIn":
        if (self.type == "step_completed") != (self.part is not None):
            raise ValueError("part is required for step_completed and only for it")
        return self


class FunnelStep(_Out):
    step: str  # started | part_a | part_b | part_c | review | submitted
    visits: int
    drop_off_pct: float | None  # share of the previous step's visits that didn't get here


class Count(_Out):
    value: str | None  # a code, e.g. a profile or an HTTP status; None if not recorded
    count: int
    pct: float | None


class SummaryRates(_Out):
    total: int
    shown: int
    rejected: int
    unavailable: int
    shown_pct: float | None
    rejected_pct: float | None
    unavailable_pct: float | None


class StatsOut(_Out):
    """Response to GET /stats: counts over the last `days` days, or all time."""

    days: int | None
    generated_at: datetime
    submissions: int
    funnel: list[FunnelStep]
    profiles: list[Count]
    binding_limits: list[Count]
    summaries: SummaryRates
    summary_rejections: list[Count]
    market_data: list[Count]
    submit_failures: list[Count]
