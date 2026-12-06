"""Portfolio recommendation, version recommendation_v1.

Pure and deterministic: the same profile, inputs and universe always give the same result, whatever
order the universe lists its instruments in. The design and how the numbers were chosen is in
docs/recommendation.md. Any change to a weight, filter, fallback or tie-break is a new version,
never an edit of v1, because stored assessments record which version produced them.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import date
from functools import cache
from pathlib import Path

from app.services.scoring import PROFILES
from app.services.scoring import VERSION as SCORING_VERSION

VERSION = "recommendation_v1"

UNIVERSE_PATH = Path(__file__).resolve().parents[3] / "universe.json"  # the repo root

# Sleeves in display order. Equity is split 60/30/10 US / developed ex-US / emerging in every profile.
SLEEVES = (
    "us_equity",
    "intl_developed_equity",
    "em_equity",
    "aggregate_bonds",
    "inflation_linked",
    "cash",
    "gold",
    "crypto",
)
EQUITY_SLEEVES = frozenset({"us_equity", "intl_developed_equity", "em_equity", "global_equity"})

# Target weights in percent, one row per profile, columns in SLEEVES order. Equity plus crypto
# totals 20/40/60/75/90: Conservative, Balanced and Aggressive are the questionnaire's portfolios
# A/B/C. Growth and Aggressive take their bitcoin slice (2% / 3%) out of US equity.
TARGETS: dict[str, tuple[float, ...]] = {
    #                           US    DM    EM   Agg  TIPS  Cash  Gold  BTC
    "conservative":            (12,    6,    2,   50,   15,   15,    0,   0),
    "moderately_conservative": (24,   12,    4,   35,   10,   10,    5,   0),
    "balanced":                (36,   18,    6,   23,    7,    5,    5,   0),
    "growth":                  (43, 22.5,  7.5,   13,    4,    3,    5,   2),
    "aggressive":              (51,   27,    9,    5,    0,    0,    5,   3),
}  # fmt: skip

# Conservative customers capped because they need the money within 2 years or accept no loss
# get a cash-heavy version instead of the Conservative row.
CAPITAL_PRESERVATION = (6, 3, 1, 30, 10, 50, 0, 0)
CAPITAL_PRESERVATION_LIMITS = frozenset({"short_horizon", "no_loss"})

# The universe labels spot bitcoin, bitcoin futures (BITO), ether (ETHA) and crypto equities alike,
# so the crypto sleeve is limited to the spot bitcoin ETFs by name, then ranked like any sleeve.
SPOT_BITCOIN = frozenset({"IBIT", "FBTC", "ARKB", "BITB"})
# Any of these choices moves the bitcoin slice back into US equity.
NO_CRYPTO_IF = frozenset({"no_crypto", "sharia_only", "esg_preference"})

# The "core" exposure of each sleeve, by universe category (and region where the sleeve needs it).
# global_equity and sukuk are fallback-only sleeves.
CORE_CATEGORIES: dict[str, frozenset[str]] = {
    "us_equity": frozenset({"Large Blend"}),
    "intl_developed_equity": frozenset({"Foreign Large Blend"}),
    "em_equity": frozenset({"Diversified Emerging Mkts"}),
    "aggregate_bonds": frozenset({"Intermediate Core Bond"}),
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
    "intl_developed_equity": frozenset({"developed_ex_us"}),
    "em_equity": frozenset({"emerging"}),
    "aggregate_bonds": frozenset({"us"}),
}

# In the universe's cash sleeve but holding corporate credit: not cash.
NOT_CASH = frozenset({"FLOT", "FLRN", "ICSH", "JPST", "MINT"})

# Where a sleeve's weight goes when the sleeve has no eligible instrument. Anything still unfilled
# moves to the cash sleeve, so a gap can never add risk.
FALLBACK_SLEEVE = {
    "intl_developed_equity": "global_equity",
    "em_equity": "global_equity",
    "aggregate_bonds": "sukuk",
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
    return (
        inst["sleeve"] == sleeve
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


def rank_key(inst: dict) -> tuple:
    """Cheapest, then longest record, then ticker. Fund size is not a key: for some providers it
    covers every share class of the fund (universe.json field_notes)."""
    return (inst["expense_ratio_pct"], inst["inception_date"], inst["ticker"])


def _pick(universe: Universe, sleeve: str, exclusions: frozenset[str]) -> tuple[dict | None, int, bool]:
    """Best instrument for a sleeve, how many were eligible, and whether the ESG preference was met."""
    pool = sorted(
        (i for i in universe.instruments if eligible(i, sleeve, universe.as_of, exclusions)),
        key=rank_key,
    )
    if not pool:
        return None, 0, False
    if "esg_preference" in exclusions:
        esg = [i for i in pool if i["esg"]]
        if esg:
            return esg[0], len(pool), True
    return pool[0], len(pool), False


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
    scoring_version: str = SCORING_VERSION,
    limits: Iterable[str] = (),
) -> Recommendation:
    """`limits`: codes of the scoring hard limits that fired (scoring record `limits[].code`)."""
    if profile not in TARGETS:
        raise ValueError(f"unknown profile: {profile!r}")
    if base_currency not in FX_NOTES:
        raise ValueError(f"unknown base currency: {base_currency!r}")
    if initial_amount < 0 or monthly_contribution < 0:
        raise ValueError("amounts must not be negative")
    excl = normalise_exclusions(exclusions)
    universe = universe or default_universe()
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

    cash_inst, cash_count, cash_esg = _pick(universe, "cash", excl)
    lines: list[Line] = []
    for sleeve, weight in targets.items():
        if weight == 0:
            continue
        inst, count, esg_met = _pick(universe, sleeve, excl)
        filled_from, notes = sleeve, []
        if inst is None and sleeve in FALLBACK_SLEEVE:
            inst, count, esg_met = _pick(universe, FALLBACK_SLEEVE[sleeve], excl)
            if inst is not None:
                filled_from = FALLBACK_SLEEVE[sleeve]
                notes.append(NOTE_FALLBACK)
        if inst is None and sleeve == "crypto":
            # No spot bitcoin ETF left in the universe: hold it as US equity, which is less risky.
            inst, count, esg_met = _pick(universe, "us_equity", excl)
            filled_from = "us_equity"
            notes.append(NOTE_FALLBACK)
        if inst is None and sleeve != "cash":
            notes.append(NOTE_MOVED_TO_CASH)
            filled_from, inst, count, esg_met = "cash", cash_inst, cash_count, cash_esg
        if inst is None:
            notes.append(NOTE_UNINVESTED_CASH)
        elif "esg_preference" in excl and not esg_met:
            notes.append(NOTE_NO_ESG_OPTION)
        lines.append(line(sleeve, weight, inst, filled_from, notes, count))

    return Recommendation(
        version=VERSION,
        scoring_version=scoring_version,
        profile=profile,
        inputs={
            "exclusions": sorted(excl),
            "base_currency": base_currency,
            "initial_amount": initial_amount,
            "monthly_contribution": monthly_contribution,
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
