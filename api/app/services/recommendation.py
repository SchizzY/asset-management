"""Portfolio recommendation, version recommendation_v2.

Pure and deterministic: the same profile, inputs and universe always give the same result, whatever
order the universe lists its instruments in. The design and how the numbers were chosen is in
docs/recommendation.md. Any change to a weight, filter, fallback or tie-break is a new version,
never an edit of v1, because stored assessments record which version produced them.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from datetime import date
from functools import cache
from pathlib import Path

from app.services.market_data import TickerMetrics, snapshot_metrics
from app.services.scoring import LIMIT_DRAWDOWN_FLOORS, PROFILES, band_midpoint
from app.services.scoring import VERSION as SCORING_VERSION

VERSION = "recommendation_v2"

UNIVERSE_PATH = Path(__file__).resolve().parents[3] / "universe.json"  # the repo root

# Sleeves in display order. Equity is split 60/30/10 US / developed ex-US / emerging in every profile.
SLEEVES = (
    "us_equity",
    "us_value_equity",
    "us_mid_small_equity",
    "intl_developed_equity",
    "intl_developed_value",
    "em_equity",
    "aggregate_bonds",
    "treasuries",
    "corporate_bonds",
    "inflation_linked",
    "cash",
    "gold",
    "crypto",
)
SLEEVE_ASSET_CLASS: dict[str, str] = {
    "us_equity": "shares",
    "us_value_equity": "shares",
    "us_mid_small_equity": "shares",
    "intl_developed_equity": "shares",
    "intl_developed_value": "shares",
    "em_equity": "shares",
    "global_equity": "shares",
    "aggregate_bonds": "bonds",
    "treasuries": "bonds",
    "corporate_bonds": "bonds",
    "inflation_linked": "bonds",
    "sukuk": "bonds",
    "cash": "cash",
    "gold": "gold",
    "crypto": "bitcoin",
}
EQUITY_SLEEVES = frozenset(
    sleeve for sleeve, asset_class in SLEEVE_ASSET_CLASS.items() if asset_class == "shares"
)

# UCITS Directive Article 55: single-fund maximum weight (20%). Every sleeve target stays <= 20%,
# including after a crypto exclusion moves the bitcoin slice into us_equity.
MAX_SINGLE_FUND_WEIGHT = 20.0

# Target weights in percent, one row per profile, columns in SLEEVES order. Equity plus crypto
# totals 20/40/60/75/90: Conservative, Balanced and Aggressive are the questionnaire's portfolios
# A/B/C. Growth and Aggressive take their bitcoin slice (2% / 3%) out of US equity.
TARGETS: dict[str, tuple[float, ...]] = {
    #                           US  USVal USMid  DM  DMVal   EM   Agg  Trs  Corp TIPS Cash Gold BTC
    "conservative":            ( 6,    6,    0,   6,    0,    2,   20,  20,   10,  15,  15,   0,  0),
    "moderately_conservative": (12,    8,    4,   8,    4,    4,   15,  12,    8,  10,  10,   5,  0),
    "balanced":                (16,   12,    8,  12,    6,    6,   10,   8,    5,   7,   5,   5,  0),
    "growth":                  (17,   14,   12,  15,  7.5,  7.5,    6,   4,    3,   4,   3,   5,  2),
    "aggressive":              (17,   17,   17,  18,    9,    9,    5,   0,    0,   0,   0,   5,  3),
}  # fmt: skip

# Conservative customers capped because they need the money within 2 years or accept no loss
# get a cash-heavy version instead of the Conservative row.
CAPITAL_PRESERVATION = (4, 2, 0, 3, 0, 1, 20, 20, 10, 20, 20, 0, 0)
CAPITAL_PRESERVATION_LIMITS = frozenset({"short_horizon", "no_loss"})

# The universe labels spot bitcoin, bitcoin futures (BITO), ether (ETHA) and crypto equities alike,
# so the crypto sleeve is limited to the spot bitcoin ETFs by name, then ranked like any sleeve.
SPOT_BITCOIN = frozenset({"IBIT", "FBTC", "ARKB", "BITB"})
# Any of these choices moves the bitcoin slice back into US equity.
NO_CRYPTO_IF = frozenset({"no_crypto", "sharia_only", "esg_preference"})

# Sub-sleeves that read from a broader sleeve in universe.json (distinguished by CORE_CATEGORIES).
UNIVERSE_SLEEVE: dict[str, str] = {
    "us_value_equity": "us_equity",
    "us_mid_small_equity": "us_equity",
    "intl_developed_value": "intl_developed_equity",
}

# The "core" exposure of each sleeve, by universe category (and region where the sleeve needs it).
# global_equity and sukuk are fallback-only sleeves.
CORE_CATEGORIES: dict[str, frozenset[str]] = {
    "us_equity": frozenset({"Large Blend"}),
    "us_value_equity": frozenset({"Large Value"}),
    "us_mid_small_equity": frozenset({"Mid-Cap Blend", "Small Blend"}),
    "intl_developed_equity": frozenset({"Foreign Large Blend"}),
    "intl_developed_value": frozenset({"Foreign Large Value"}),
    "em_equity": frozenset({"Diversified Emerging Mkts"}),
    "aggregate_bonds": frozenset({"Intermediate Core Bond"}),
    "treasuries": frozenset({"Short Government", "Intermediate Government"}),
    "corporate_bonds": frozenset({"Short-Term Bond", "Corporate Bond"}),
    "inflation_linked": frozenset(
        {"Inflation-Protected Bond", "Short-Term Inflation-Protected Bond"}
    ),
    "cash": frozenset({"Ultrashort Bond"}),
    "gold": frozenset({"Commodities Focused"}),
    "crypto": frozenset({"Digital Assets"}),
    "global_equity": frozenset({"Foreign Large Blend", "Foreign Large Growth", "Foreign Large Value"}),
    "sukuk": frozenset({"Global Bond"}),
}
CORE_REGIONS: dict[str, frozenset[str]] = {
    "us_equity": frozenset({"us"}),
    "us_value_equity": frozenset({"us"}),
    "us_mid_small_equity": frozenset({"us"}),
    "intl_developed_equity": frozenset({"developed_ex_us"}),
    "intl_developed_value": frozenset({"developed_ex_us", "global_ex_us"}),
    "em_equity": frozenset({"emerging"}),
    "aggregate_bonds": frozenset({"us"}),
    "treasuries": frozenset({"us"}),
    "corporate_bonds": frozenset({"us"}),
}

# In the universe's cash sleeve but holding corporate credit: not cash.
NOT_CASH = frozenset({"FLOT", "FLRN", "ICSH", "JPST", "MINT"})

# Where a sleeve's weight goes when the sleeve has no eligible instrument. Anything still unfilled
# moves to the cash sleeve, so a gap can never add risk.
FALLBACK_SLEEVE = {
    "us_value_equity": "us_equity",
    "us_mid_small_equity": "us_equity",
    "intl_developed_equity": "global_equity",
    "intl_developed_value": "global_equity",
    "em_equity": "global_equity",
    "aggregate_bonds": "sukuk",
    "treasuries": "sukuk",
    "corporate_bonds": "sukuk",
    "inflation_linked": "sukuk",
}  # crypto falls back to us_equity in recommend(), never to cash

MIN_TRACK_RECORD_YEARS = 3
MIN_FUND_ASSETS_USD = 100_000_000

EXCLUSIONS = ("no_crypto", "sharia_only", "esg_preference")
FX_NOTES = {"USD": "fx_none", "AED": "fx_pegged", "EUR": "fx_unhedged", "GBP": "fx_unhedged"}

# Note codes on a line. Customer-facing copy is written from these, never the other way round.
NOTE_FALLBACK = "fallback"  # filled from FALLBACK_SLEEVE[sleeve]; see line.filled_from
NOTE_MOVED_TO_CASH = "moved_to_cash"  # no eligible instrument even after fallback
NOTE_UNINVESTED_CASH = "uninvested_cash"  # no eligible cash instrument: held as plain cash
NOTE_NO_ESG_OPTION = "no_esg_option"  # ESG preferred, none eligible here


@dataclass(frozen=True)
class Universe:
    as_of: str
    sha256: str
    instruments: tuple[dict, ...]

    @classmethod
    def from_bytes(cls, raw: bytes) -> Universe:
        data = json.loads(raw)
        return cls(data["as_of"], hashlib.sha256(raw).hexdigest(), tuple(data["instruments"]))


@cache
def default_universe() -> Universe:
    """universe.json, read and hashed once per process."""
    return Universe.from_bytes(UNIVERSE_PATH.read_bytes())


@dataclass(frozen=True)
class Line:
    sleeve: str  # the target sleeve this weight belongs to
    weight: float
    ticker: str | None  # None: held as cash, no instrument
    filled_from: str  # sleeve the instrument came from ("cash" when moved to cash)
    notes: tuple[str, ...]
    eligible_count: int  # eligible instruments in filled_from after exclusions
    initial_amount: float
    monthly_amount: float
    instrument: dict | None  # universe attributes copied at the time, so the record explains itself


@dataclass(frozen=True)
class Recommendation:
    version: str
    scoring_version: str
    profile: str
    inputs: dict
    universe: dict
    targets: dict
    lines: tuple[Line, ...]
    fx_note: str
    # "capital_preservation" when a short-horizon / no-loss limit replaced the Conservative row.
    targets_variant: str
    # Why the bitcoin slice went back into US equity (sorted exclusion codes), if it did.
    crypto_moved_by: tuple[str, ...]
    market_data: None  # filled by the market-data step, not here

    def to_record(self) -> dict:
        """Plain JSON types only, so a stored JSONB record equals a fresh to_record()."""
        return json.loads(json.dumps(asdict(self)))

    def holdings(self) -> dict[str | None, float]:
        """Weight per instrument (None = cash), merging sleeves that landed in the same one."""
        out: dict[str | None, float] = {}
        for ln in self.lines:
            out[ln.ticker] = out.get(ln.ticker, 0) + ln.weight
        return out

    def equity_weight(self) -> float:
        return sum(ln.weight for ln in self.lines if ln.ticker and ln.filled_from in EQUITY_SLEEVES)


def _three_years_before(as_of: str) -> str:
    d = date.fromisoformat(as_of)
    try:
        return d.replace(year=d.year - MIN_TRACK_RECORD_YEARS).isoformat()
    except ValueError:  # 29 February
        return d.replace(year=d.year - MIN_TRACK_RECORD_YEARS, day=28).isoformat()


def eligible(inst: dict, sleeve: str, as_of: str, exclusions: frozenset[str]) -> bool:
    is_crypto_sleeve = sleeve == "crypto"
    universe_sleeve = UNIVERSE_SLEEVE.get(sleeve, sleeve)
    return (
        inst["sleeve"] == universe_sleeve
        and inst["category"] in CORE_CATEGORIES[sleeve]
        and (sleeve not in CORE_REGIONS or inst["region"] in CORE_REGIONS[sleeve])
        and not (sleeve == "cash" and inst["ticker"] in NOT_CASH)
        and inst["currency"] == "USD"
        # The spot bitcoin ETFs all launched in January 2024, so the crypto sleeve is exempt.
        and (is_crypto_sleeve or inst["inception_date"] <= _three_years_before(as_of))
        and inst["fund_net_assets_usd"] >= MIN_FUND_ASSETS_USD
        and inst["crypto"] == is_crypto_sleeve
        and (not is_crypto_sleeve or inst["ticker"] in SPOT_BITCOIN)
        and ("sharia_only" not in exclusions or inst["sharia_compliant"])
    )


def _drawdown_floor(limits: frozenset[str]) -> float | None:
    """Strictest client-stated drawdown floor (e.g. -19.0), or None."""
    floors = [LIMIT_DRAWDOWN_FLOORS[limit_code] for limit_code in limits if limit_code in LIMIT_DRAWDOWN_FLOORS]
    return max(floors) if floors else None


def _within_drawdown(
    instrument: dict, metrics: Mapping[str, TickerMetrics], drawdown_floor: float | None
) -> bool:
    if drawdown_floor is None:
        return True
    ticker_metrics = metrics.get(instrument["ticker"])
    return (
        ticker_metrics is not None
        and ticker_metrics.max_drawdown_3y_pct is not None
        and ticker_metrics.max_drawdown_3y_pct >= drawdown_floor
    )


def _normalize(value: float | None, values: list[float], *, higher_is_better: bool) -> float:
    """Scale `value` into [0, 1] relative to the other funds in the same sleeve."""
    if not values:
        return 1.0
    if value is None:
        return 0.0
    lowest, highest = min(values), max(values)
    if highest == lowest:
        return 1.0
    scaled = (value - lowest) / (highest - lowest)
    return scaled if higher_is_better else 1.0 - scaled


def _rank_pool(
    candidates: list[dict],
    risk_score: float,
    metrics: Mapping[str, TickerMetrics],
) -> list[dict]:
    """Rank eligible funds in a sleeve using scoring.py's 0-100 risk score across the 4 display figures."""
    return_weight = risk_score / 100.0
    safety_weight = 1.0 - return_weight

    metric_rows = []
    for instrument in candidates:
        ticker_metrics = metrics.get(instrument["ticker"])
        max_drawdown_3y = (
            abs(ticker_metrics.max_drawdown_3y_pct)
            if (ticker_metrics and ticker_metrics.max_drawdown_3y_pct is not None)
            else None
        )
        metric_rows.append((
            instrument,
            ticker_metrics.return_1y_pct if ticker_metrics else None,
            ticker_metrics.return_3y_annualised_pct if ticker_metrics else None,
            ticker_metrics.volatility_1y_pct if ticker_metrics else None,
            max_drawdown_3y,
            instrument["expense_ratio_pct"],
        ))

    returns_1y = [row[1] for row in metric_rows if row[1] is not None]
    returns_3y = [row[2] for row in metric_rows if row[2] is not None]
    volatilities_1y = [row[3] for row in metric_rows if row[3] is not None]
    drawdowns_3y = [row[4] for row in metric_rows if row[4] is not None]

    def score_key(row: tuple) -> tuple:
        instrument, return_1y, return_3y, volatility_1y, max_drawdown_3y, expense_ratio = row
        return_score = (
            _normalize(return_1y, returns_1y, higher_is_better=True)
            + _normalize(return_3y, returns_3y, higher_is_better=True)
        ) / 2
        safety_score = (
            _normalize(volatility_1y, volatilities_1y, higher_is_better=False)
            + _normalize(max_drawdown_3y, drawdowns_3y, higher_is_better=False)
        ) / 2
        total_score = return_weight * return_score + safety_weight * safety_score
        # Highest score first; deterministic tie-break on fee -> inception -> ticker.
        return (-round(total_score, 6), expense_ratio, instrument["inception_date"], instrument["ticker"])

    return [row[0] for row in sorted(metric_rows, key=score_key)]


def rank_key(inst: dict) -> tuple:
    """Cheapest, then longest record, then ticker. Fund size is not a key: for some providers it
    covers every share class of the fund (universe.json field_notes)."""
    return (inst["expense_ratio_pct"], inst["inception_date"], inst["ticker"])


def _pick_pool(
    universe: Universe,
    sleeve: str,
    exclusions: frozenset[str],
    risk_score: float,
    *,
    metrics: Mapping[str, TickerMetrics],
    limits: frozenset[str] = frozenset(),
) -> tuple[list[dict], int, bool]:
    """Ranked eligible instruments for a sleeve, total eligible count, and whether ESG was met."""
    drawdown_floor = _drawdown_floor(limits)
    candidates = [
        instrument
        for instrument in universe.instruments
        if eligible(instrument, sleeve, universe.as_of, exclusions)
        and _within_drawdown(instrument, metrics, drawdown_floor)
    ]
    if not candidates:
        return [], 0, False
    ranked_pool = _rank_pool(candidates, risk_score, metrics)
    if "esg_preference" in exclusions:
        esg_funds = [instrument for instrument in ranked_pool if instrument["esg"]]
        if esg_funds:
            return esg_funds, len(ranked_pool), True
    return ranked_pool, len(ranked_pool), False


def _allocate_sleeve(
    weight: float,
    ranked_pool: list[dict],
    used_by_ticker: dict[str, float],
    max_weight: float | None = None,
) -> list[tuple[dict, float]]:
    """Split `weight` across `ranked_pool` so no single ticker exceeds `max_weight`
    whenever additional eligible funds exist."""
    cap = MAX_SINGLE_FUND_WEIGHT if max_weight is None else max_weight
    remaining = weight
    allocations: list[tuple[dict, float]] = []
    for instrument in ranked_pool:
        if remaining <= 0:
            break
        ticker = instrument["ticker"]
        room = round(cap - used_by_ticker.get(ticker, 0.0), 4)
        if room <= 0:
            continue
        take = round(min(remaining, room), 4)
        allocations.append((instrument, take))
        used_by_ticker[ticker] = round(used_by_ticker.get(ticker, 0.0) + take, 4)
        remaining = round(remaining - take, 4)
    if remaining > 0 and ranked_pool:
        # Only one eligible fund (e.g. Sharia SPSK) or all eligible funds are at cap:
        # place the remainder on the top-ranked fund so weights still sum to 100%.
        top_fund = ranked_pool[0]
        if allocations and allocations[0][0]["ticker"] == top_fund["ticker"]:
            allocations[0] = (top_fund, round(allocations[0][1] + remaining, 4))
        else:
            allocations.append((top_fund, remaining))
        top_ticker = top_fund["ticker"]
        used_by_ticker[top_ticker] = round(used_by_ticker.get(top_ticker, 0.0) + remaining, 4)
    return allocations


def normalise_exclusions(exclusions: Iterable[str]) -> frozenset[str]:
    chosen = frozenset(exclusions) - {"none"}
    unknown = chosen - set(EXCLUSIONS)
    if unknown:
        raise ValueError(f"unknown exclusions: {sorted(unknown)}")
    return chosen


def recommend(
    profile: str,
    exclusions: Iterable[str],
    base_currency: str,
    initial_amount: float,
    monthly_contribution: float,
    universe: Universe | None = None,
    *,
    metrics: Mapping[str, TickerMetrics] | None = None,
    scoring_version: str = SCORING_VERSION,
    risk_score: float | None = None,
    limits: Iterable[str] = (),
) -> Recommendation:
    """`limits`: codes of the scoring hard limits that fired (scoring record `limits[].code`)."""
    if profile not in TARGETS:
        raise ValueError(f"unknown profile: {profile!r}")
    if base_currency not in FX_NOTES:
        raise ValueError(f"unknown base currency: {base_currency!r}")
    if initial_amount < 0 or monthly_contribution < 0:
        raise ValueError("amounts must not be negative")
    if risk_score is not None and not 0 <= risk_score <= 100:
        raise ValueError("risk_score must be between 0 and 100")
    excl = normalise_exclusions(exclusions)
    universe = universe or default_universe()
    resolved_metrics = snapshot_metrics() if metrics is None else metrics
    effective_risk_score = band_midpoint(profile) if risk_score is None else risk_score
    fired = frozenset(limits)
    variant = "standard"
    row = TARGETS[profile]
    if profile == "conservative" and fired & CAPITAL_PRESERVATION_LIMITS:
        variant, row = "capital_preservation", CAPITAL_PRESERVATION
    targets = dict(zip(SLEEVES, row, strict=True))
    crypto_moved_by = tuple(sorted(excl & NO_CRYPTO_IF)) if targets["crypto"] else ()
    if crypto_moved_by:
        targets["us_equity"] += targets["crypto"]
        targets["crypto"] = 0

    def pick_pool(sleeve: str) -> tuple[list[dict], int, bool]:
        return _pick_pool(
            universe,
            sleeve,
            excl,
            effective_risk_score,
            metrics=resolved_metrics,
            limits=fired,
        )

    def line(sleeve, weight, inst, filled_from, notes, count) -> Line:
        return Line(
            sleeve=sleeve,
            weight=weight,
            ticker=inst["ticker"] if inst else None,
            filled_from=filled_from,
            notes=tuple(notes),
            eligible_count=count,
            initial_amount=round(initial_amount * weight / 100, 2),
            monthly_amount=round(monthly_contribution * weight / 100, 2),
            instrument=dict(inst) if inst else None,
        )

    cash_pool, cash_count, cash_esg = pick_pool("cash")
    used_by_ticker: dict[str, float] = {}
    lines: list[Line] = []
    for sleeve, weight in targets.items():
        if weight == 0:
            continue
        ranked_pool, count, esg_met = pick_pool(sleeve)
        filled_from, notes = sleeve, []
        if not ranked_pool and sleeve in FALLBACK_SLEEVE:
            ranked_pool, count, esg_met = pick_pool(FALLBACK_SLEEVE[sleeve])
            if ranked_pool:
                filled_from = FALLBACK_SLEEVE[sleeve]
                notes.append(NOTE_FALLBACK)
        if not ranked_pool and sleeve == "crypto":
            # No spot bitcoin ETF left in the universe (or blocked by drawdown floor):
            # hold it as US equity, which is less risky.
            ranked_pool, count, esg_met = pick_pool("us_equity")
            if ranked_pool:
                filled_from = "us_equity"
                notes.append(NOTE_FALLBACK)
        if not ranked_pool and sleeve != "cash":
            notes.append(NOTE_MOVED_TO_CASH)
            filled_from, ranked_pool, count, esg_met = "cash", cash_pool, cash_count, cash_esg
        if not ranked_pool:
            notes.append(NOTE_UNINVESTED_CASH)
            lines.append(line(sleeve, weight, None, filled_from, notes, count))
            continue
        if "esg_preference" in excl and not esg_met:
            notes.append(NOTE_NO_ESG_OPTION)
        for instrument, split_weight in _allocate_sleeve(weight, ranked_pool, used_by_ticker):
            lines.append(line(sleeve, split_weight, instrument, filled_from, notes, count))

    return Recommendation(
        version=VERSION,
        scoring_version=scoring_version,
        profile=profile,
        inputs={
            "exclusions": sorted(excl),
            "base_currency": base_currency,
            "initial_amount": initial_amount,
            "monthly_contribution": monthly_contribution,
            "risk_score": effective_risk_score,
            "limits": sorted(fired),
        },
        universe={"as_of": universe.as_of, "sha256": universe.sha256},
        targets=targets,
        lines=tuple(lines),
        fx_note=FX_NOTES[base_currency],
        targets_variant=variant,
        crypto_moved_by=crypto_moved_by,
        market_data=None,
    )



if set(TARGETS) != set(PROFILES):
    raise RuntimeError("recommendation TARGETS must cover exactly scoring.PROFILES")
if not set(SLEEVES) <= set(SLEEVE_ASSET_CLASS):
    raise RuntimeError("SLEEVE_ASSET_CLASS must cover every sleeve in SLEEVES")
