import hashlib
import itertools
import json
import random
from dataclasses import replace

import pytest

from app.services import recommendation as rec
from app.services.market_data import snapshot_metrics
from app.services.recommendation import Universe, recommend
from app.services.scoring import PROFILES, band_midpoint

U = rec.default_universe()
BY_TICKER = {i["ticker"]: i for i in U.instruments}
SNAPSHOT = snapshot_metrics()
CURRENCIES = ("USD", "AED", "EUR", "GBP")

COMBOS = [
    (), ("no_crypto",), ("esg_preference",), ("sharia_only",),
    ("sharia_only", "esg_preference"), ("no_crypto", "esg_preference"),
    ("no_crypto", "sharia_only"), ("no_crypto", "sharia_only", "esg_preference"),
]  # fmt: skip
ALL = list(itertools.product(PROFILES, COMBOS))

# Golden portfolios for recommendation_v2 (UCITS <= 20% per ETF, 4-metric risk_score ranking).
# None = held as cash. "No crypto", Sharia and ESG all move the bitcoin slice back into us_equity,
# and no fund is both Sharia and ESG, so 4 tables cover all 8 combos.
NO_CRYPTO = {
    "conservative": {"BND": 20, "VGSH": 20, "SGOV": 15, "STIP": 15, "SPSB": 10, "USMV": 6, "SPLV": 6, "EFAV": 6, "EEMV": 2},
    "moderately_conservative": {"BND": 15, "SPTS": 12, "USMV": 12, "SGOV": 10, "STIP": 10, "EFAV": 8, "HDV": 8, "SPSB": 8, "GLDM": 5, "EEMV": 4, "IDV": 4, "VO": 4},
    "balanced": {"USMV": 16, "EFAV": 12, "HDV": 12, "BND": 10, "SPTS": 8, "VO": 8, "STIP": 7, "EEMV": 6, "IDV": 6, "GLDM": 5, "SGOV": 5, "SPSB": 5},
    "growth": {"SPMO": 19, "SCHF": 15, "VLUE": 14, "IWM": 12, "EMXC": 7.5, "IDV": 7.5, "BND": 6, "GLDM": 5, "SPTS": 4, "STIP": 4, "SGOV": 3, "SPSB": 3},
    "aggressive": {"SPMO": 20, "SCHF": 18, "IWM": 17, "VLUE": 17, "EMXC": 9, "IDV": 9, "BND": 5, "GLDM": 5},
}
NONE = {
    **NO_CRYPTO,
    "growth": {"SPMO": 17, "SCHF": 15, "VLUE": 14, "IWM": 12, "EMXC": 7.5, "IDV": 7.5, "BND": 6, "GLDM": 5, "SPTS": 4, "STIP": 4, "SGOV": 3, "SPSB": 3, "BITB": 2},
    "aggressive": {"SCHF": 18, "IWM": 17, "SPMO": 17, "VLUE": 17, "EMXC": 9, "IDV": 9, "BND": 5, "GLDM": 5, "BITB": 3},
}
ESG = {
    "conservative": {"EAGG": 20, "VGSH": 20, "SGOV": 15, "STIP": 15, "SUSB": 10, "EFIV": 6, "ESGD": 6, "SPLV": 6, "ESGE": 2},
    "moderately_conservative": {"EAGG": 15, "EFIV": 12, "SPTS": 12, "SGOV": 10, "STIP": 10, "ESGD": 8, "HDV": 8, "SUSB": 8, "GLDM": 5, "ESGE": 4, "IDV": 4, "VO": 4},
    "balanced": {"EFIV": 16, "ESGD": 12, "HDV": 12, "EAGG": 10, "SPTS": 8, "VO": 8, "STIP": 7, "ESGE": 6, "IDV": 6, "GLDM": 5, "SGOV": 5, "SUSB": 5},
    "growth": {"EFIV": 19, "ESGD": 15, "VLUE": 14, "IWM": 12, "ESGE": 7.5, "IDV": 7.5, "EAGG": 6, "GLDM": 5, "SPTS": 4, "STIP": 4, "SGOV": 3, "SUSB": 3},
    "aggressive": {"EFIV": 20, "ESGD": 18, "IWM": 17, "VLUE": 17, "ESGE": 9, "IDV": 9, "EAGG": 5, "GLDM": 5},
}
SHARIA = {
    "conservative": {"SPSK": 65, None: 15, "HLAL": 12, "UMMA": 8},
    "moderately_conservative": {"SPSK": 45, "HLAL": 24, "UMMA": 16, None: 15},
    "balanced": {"HLAL": 36, "SPSK": 30, "UMMA": 24, None: 10},
    "growth": {"HLAL": 45, "UMMA": 30, "SPSK": 17, None: 8},
    "aggressive": {"HLAL": 54, "UMMA": 36, None: 5, "SPSK": 5},
}  # fmt: skip


def golden(combo):
    if "sharia_only" in combo:
        return SHARIA
    if "esg_preference" in combo:
        return ESG
    return NO_CRYPTO if "no_crypto" in combo else NONE


def risk_weight(r) -> float:
    """Equity plus bitcoin: what the questionnaire's A/B/C equity shares correspond to."""
    return r.equity_weight() + sum(ln.weight for ln in r.lines if ln.filled_from == "crypto")


def run(profile, combo=(), currency="USD", universe=None, initial=10_000.0, monthly=0.0):
    return recommend(profile, combo, currency, initial, monthly, universe)


def without(*tickers_or_sleeves: str) -> Universe:
    """The real universe minus whole sleeves or single tickers."""
    drop = set(tickers_or_sleeves)
    kept = tuple(i for i in U.instruments if i["sleeve"] not in drop and i["ticker"] not in drop)
    return replace(U, instruments=kept)


def with_extra(*instruments: dict) -> Universe:
    return replace(U, instruments=U.instruments + instruments)


def fund(**over) -> dict:
    base = dict(BY_TICKER["IVV"])
    base.update(over)
    return base


# --- golden portfolios and invariants over all 5 profiles x 8 combos -------------------------


@pytest.mark.parametrize("profile,combo", ALL)
def test_golden_portfolios(profile, combo):
    assert run(profile, combo).holdings() == golden(combo)[profile]


@pytest.mark.parametrize("profile,combo", ALL)
@pytest.mark.parametrize("currency", CURRENCIES)
def test_weights_sum_to_100_and_amounts_follow_weights(profile, combo, currency):
    r = run(profile, combo, currency, initial=12_345.67, monthly=250.0)
    assert sum(ln.weight for ln in r.lines) == pytest.approx(100)
    for ln in r.lines:
        assert ln.initial_amount == round(12_345.67 * ln.weight / 100, 2)
        assert ln.monthly_amount == round(250.0 * ln.weight / 100, 2)


@pytest.mark.parametrize("profile,combo", ALL)
def test_no_held_instrument_breaks_an_exclusion(profile, combo):
    for ln in run(profile, combo).lines:
        if ln.ticker is None:
            continue
        inst = BY_TICKER[ln.ticker]
        if inst["crypto"]:
            assert ln.ticker in rec.SPOT_BITCOIN
            assert not set(combo) & rec.NO_CRYPTO_IF
        if "sharia_only" in combo:
            assert inst["sharia_compliant"]


@pytest.mark.parametrize("combo", COMBOS)
def test_risk_share_never_falls_as_profile_rises(combo):
    shares = [risk_weight(run(p, combo)) for p in PROFILES]
    assert shares == sorted(shares)
    assert shares[0] < shares[-1]


@pytest.mark.parametrize("profile", PROFILES)
def test_risk_totals_match_questionnaire_portfolios(profile):
    expected = dict(zip(PROFILES, (20, 40, 60, 75, 90), strict=True))
    assert risk_weight(run(profile)) == expected[profile]
    assert run(profile, ["no_crypto"]).equity_weight() == expected[profile]


@pytest.mark.parametrize("profile,combo", [(p, c) for p, c in ALL if "esg_preference" in c])
def test_esg_changes_tickers_never_weights(profile, combo):
    # Compared with the same customer without ESG but also without crypto (ESG drops the bitcoin slice).
    base = tuple(c for c in combo if c != "esg_preference") + ("no_crypto",)
    shape = lambda r: [(ln.sleeve, ln.weight, ln.filled_from) for ln in r.lines]  # noqa: E731
    assert shape(run(profile, combo)) == shape(run(profile, base))


@pytest.mark.parametrize("profile,combo", [(p, c) for p, c in ALL if "sharia_only" in c])
def test_sharia_never_raises_risk_share(profile, combo):
    base = tuple(c for c in combo if c != "sharia_only")
    assert risk_weight(run(profile, combo)) <= risk_weight(run(profile, base))


@pytest.mark.parametrize("profile", PROFILES)
@pytest.mark.parametrize("reason", ["no_crypto", "sharia_only", "esg_preference"])
def test_crypto_choices_move_bitcoin_into_us_equity(profile, reason):
    with_btc, without_btc = run(profile), run(profile, [reason])
    btc = with_btc.targets["crypto"]
    assert without_btc.targets["crypto"] == 0
    assert without_btc.targets["us_equity"] == with_btc.targets["us_equity"] + btc
    assert without_btc.crypto_moved_by == ((reason,) if btc else ())
    assert not any(ln.sleeve == "crypto" for ln in without_btc.lines)


@pytest.mark.parametrize("seed", range(5))
def test_universe_order_is_irrelevant(seed):
    shuffled = replace(U, instruments=tuple(random.Random(seed).sample(U.instruments, len(U.instruments))))
    for profile, combo in ALL:
        assert run(profile, combo, universe=shuffled).to_record() == run(profile, combo).to_record()


@pytest.mark.parametrize("profile,combo", ALL)
def test_deterministic_and_record_round_trips(profile, combo):
    r = run(profile, combo, "EUR", initial=50_000, monthly=1_000)
    rec1 = r.to_record()
    assert json.loads(json.dumps(rec1)) == rec1
    assert run(profile, combo, "EUR", initial=50_000, monthly=1_000).to_record() == rec1


# --- the record --------------------------------------------------------------------------


def test_record_shape():
    r = run("balanced", ["esg_preference", "none"], "GBP", initial=50_000, monthly=500).to_record()
    assert r["version"] == "recommendation_v2"
    assert r["scoring_version"] == "scoring_v2"
    assert r["profile"] == "balanced"
    assert r["inputs"] == {
        "exclusions": ["esg_preference"],
        "base_currency": "GBP",
        "initial_amount": 50_000,
        "monthly_contribution": 500,
        "risk_score": band_midpoint("balanced"),
        "limits": [],
    }
    assert r["universe"] == {"as_of": "2026-09-16", "sha256": U.sha256}
    assert list(r["targets"]) == list(rec.SLEEVES)
    assert r["targets"]["us_equity"] == 16
    assert r["fx_note"] == "fx_unhedged"
    assert r["targets_variant"] == "standard"
    assert r["crypto_moved_by"] == []
    assert r["market_data"] is None
    us = r["lines"][0]
    assert us["sleeve"] == "us_equity" and us["ticker"] == "EFIV"
    assert us["instrument"] == BY_TICKER["EFIV"]  # attributes copied, not referenced
    assert us["eligible_count"] == 22
    assert us["initial_amount"] == 8_000.0 and us["monthly_amount"] == 80.0


def test_copied_instrument_is_independent_of_universe():
    r = run("balanced")
    ticker = r.lines[0].ticker
    original_er = BY_TICKER[ticker]["expense_ratio_pct"]
    r.lines[0].instrument["expense_ratio_pct"] = 99
    assert BY_TICKER[ticker]["expense_ratio_pct"] == original_er


@pytest.mark.parametrize("currency,note", [("USD", "fx_none"), ("AED", "fx_pegged"), ("EUR", "fx_unhedged"), ("GBP", "fx_unhedged")])
def test_fx_note_by_base_currency_and_weights_unchanged(currency, note):
    r = run("growth", currency=currency)
    assert r.fx_note == note
    assert r.holdings() == NONE["growth"]


def test_scoring_version_is_recorded_as_given():
    assert run("balanced").scoring_version == "scoring_v2"  # the current scorer
    r = recommend("balanced", [], "USD", 1, 0, scoring_version="scoring_v1")
    assert r.to_record()["scoring_version"] == "scoring_v1"


def test_universe_is_loaded_and_hashed_once():
    assert rec.default_universe() is rec.default_universe()
    assert U.sha256 == hashlib.sha256(rec.UNIVERSE_PATH.read_bytes()).hexdigest()
    assert len(U.instruments) == 232


def test_targets_cover_exactly_the_scoring_profiles_and_sum_to_100():
    assert set(rec.TARGETS) == set(PROFILES)
    for row in rec.TARGETS.values():
        assert len(row) == len(rec.SLEEVES)
        assert sum(row) == pytest.approx(100)


def test_target_columns_move_one_way():
    cols = list(zip(*(rec.TARGETS[p] for p in PROFILES), strict=True))
    by = dict(zip(rec.SLEEVES, cols, strict=True))
    for s in ("aggregate_bonds", "inflation_linked", "cash"):
        assert list(by[s]) == sorted(by[s], reverse=True), s
    for s in ("us_equity", "intl_developed_equity", "em_equity", "gold"):
        assert list(by[s]) == sorted(by[s]), s


# --- notes on the golden sharia / esg portfolios ------------------------------------------


def test_sharia_notes():
    lines = {ln.sleeve: ln for ln in run("moderately_conservative", ["sharia_only"]).lines}
    assert lines["intl_developed_equity"].filled_from == "global_equity"
    assert lines["em_equity"].notes == ("fallback",)
    assert lines["aggregate_bonds"].filled_from == "sukuk"
    assert lines["inflation_linked"].ticker == "SPSK"
    assert lines["cash"].ticker is None and lines["cash"].notes == ("uninvested_cash",)
    assert lines["gold"].ticker is None
    assert lines["gold"].notes == ("moved_to_cash", "uninvested_cash")


def test_esg_marks_sleeves_with_no_esg_option():
    lines = {ln.sleeve: ln for ln in run("moderately_conservative", ["esg_preference"]).lines}
    assert {s for s, ln in lines.items() if "no_esg_option" in ln.notes} == {
        "us_value_equity",
        "us_mid_small_equity",
        "intl_developed_value",
        "treasuries",
        "inflation_linked",
        "cash",
        "gold",
    }
    sharia_esg = run("balanced", ["sharia_only", "esg_preference"]).lines
    assert all("no_esg_option" in ln.notes for ln in sharia_esg if ln.ticker)


# --- every fallback path, on a universe with sleeves emptied --------------------------------


@pytest.mark.parametrize("sleeve", ["intl_developed_equity", "em_equity"])
def test_empty_equity_sleeve_falls_back_to_global_equity(sleeve):
    ln = {x.sleeve: x for x in run("balanced", universe=without(sleeve)).lines}[sleeve]
    assert (ln.ticker, ln.filled_from, ln.notes) == ("VEU", "global_equity", ("fallback",))


@pytest.mark.parametrize("sleeve", ["aggregate_bonds", "inflation_linked"])
def test_empty_bond_sleeve_falls_back_to_sukuk(sleeve):
    ln = {x.sleeve: x for x in run("balanced", universe=without(sleeve)).lines}[sleeve]
    assert (ln.ticker, ln.filled_from, ln.notes) == ("SPSK", "sukuk", ("fallback",))


@pytest.mark.parametrize(
    "dropped,sleeve",
    [
        (("intl_developed_equity", "global_equity"), "intl_developed_equity"),
        (("em_equity", "global_equity"), "em_equity"),
        (("aggregate_bonds", "sukuk"), "aggregate_bonds"),
        (("inflation_linked", "sukuk"), "inflation_linked"),
        (("gold",), "gold"),
        (("us_equity",), "us_equity"),
    ],
)
def test_unfillable_sleeve_moves_to_the_cash_instrument(dropped, sleeve):
    r = run("growth", universe=without(*dropped))
    ln = {x.sleeve: x for x in r.lines}[sleeve]
    assert (ln.ticker, ln.filled_from, ln.notes) == ("SGOV", "cash", ("moved_to_cash",))
    assert r.equity_weight() <= run("growth").equity_weight()
    assert sum(x.weight for x in r.lines) == pytest.approx(100)


def test_empty_cash_sleeve_is_held_as_uninvested_cash():
    r = run("conservative", universe=without("cash", "gold"))
    ln = {x.sleeve: x for x in r.lines}["cash"]
    assert (ln.ticker, ln.instrument, ln.notes, ln.eligible_count) == (None, None, ("uninvested_cash",), 0)


def test_aggressive_moves_to_cash_even_with_zero_cash_target():
    r = run("aggressive", universe=without("gold"))
    assert r.holdings()["SGOV"] == 5


# --- eligibility filters and tie-breaks ---------------------------------------------------


def test_cash_credit_funds_are_never_cash():
    cheap_credit = fund(ticker="FLOT", sleeve="cash", category="Ultrashort Bond", region="us", expense_ratio_pct=0.0)
    u = replace(U, instruments=tuple(i for i in U.instruments if i["ticker"] != "FLOT") + (cheap_credit,))
    assert {x.sleeve: x for x in run("balanced", universe=u).lines}["cash"].ticker == "SGOV"


def metrics_with(**extra):
    return {**SNAPSHOT, **extra}


def test_young_funds_are_excluded():
    young = fund(ticker="ZZYNG", expense_ratio_pct=0.0, inception_date="2024-01-01")
    on_the_day = fund(ticker="ZZOLD", expense_ratio_pct=0.0, inception_date="2023-09-16")
    m = metrics_with(ZZYNG=SNAPSHOT["USMV"], ZZOLD=SNAPSHOT["USMV"])
    assert recommend("balanced", [], "USD", 10_000, 0, with_extra(young), metrics=m).lines[0].ticker == "USMV"
    assert recommend("balanced", [], "USD", 10_000, 0, with_extra(on_the_day), metrics=m).lines[0].ticker == "ZZOLD"


def test_small_funds_are_excluded_but_size_never_ranks():
    tiny = fund(ticker="ZZTNY", expense_ratio_pct=0.0, fund_net_assets_usd=99_999_999)
    huge = fund(ticker="ZZBIG", expense_ratio_pct=0.15, inception_date="2011-10-19", fund_net_assets_usd=10**15)
    m = metrics_with(ZZTNY=SNAPSHOT["USMV"], ZZBIG=SNAPSHOT["USMV"])
    assert recommend("balanced", [], "USD", 10_000, 0, with_extra(tiny), metrics=m).lines[0].ticker == "USMV"
    assert recommend("balanced", [], "USD", 10_000, 0, with_extra(huge), metrics=m).lines[0].ticker == "USMV"


def test_crypto_flag_excluded_without_customer_asking():
    stealth = fund(ticker="ZZCRY", expense_ratio_pct=0.0, crypto=True)
    m = metrics_with(ZZCRY=SNAPSHOT["USMV"])
    assert recommend("balanced", [], "USD", 10_000, 0, with_extra(stealth), metrics=m).lines[0].ticker == "USMV"


def test_non_core_category_or_region_excluded():
    growth_tilt = fund(ticker="ZZGRO", expense_ratio_pct=0.0, category="Large Growth")
    wrong_region = fund(ticker="ZZREG", expense_ratio_pct=0.0, region="global")
    non_usd = fund(ticker="ZZEUR", expense_ratio_pct=0.0, currency="EUR")
    m = metrics_with(ZZGRO=SNAPSHOT["USMV"], ZZREG=SNAPSHOT["USMV"], ZZEUR=SNAPSHOT["USMV"])
    assert recommend("balanced", [], "USD", 10_000, 0, with_extra(growth_tilt, wrong_region, non_usd), metrics=m).lines[0].ticker == "USMV"


def test_tie_breaks_fee_then_age_then_ticker():
    older = fund(ticker="ZZOLD", expense_ratio_pct=BY_TICKER["USMV"]["expense_ratio_pct"], inception_date="1990-01-01")
    same_day = fund(ticker="AAAA", expense_ratio_pct=BY_TICKER["USMV"]["expense_ratio_pct"], inception_date=BY_TICKER["USMV"]["inception_date"])
    m = metrics_with(ZZOLD=SNAPSHOT["USMV"], AAAA=SNAPSHOT["USMV"])
    assert recommend("balanced", [], "USD", 10_000, 0, with_extra(older), metrics=m).lines[0].ticker == "ZZOLD"
    assert recommend("balanced", [], "USD", 10_000, 0, with_extra(same_day), metrics=m).lines[0].ticker == "AAAA"


# --- input validation ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "args",
    [
        ("medium", [], "USD", 1, 0),
        ("balanced", ["no_tobacco"], "USD", 1, 0),
        ("balanced", [], "JPY", 1, 0),
        ("balanced", [], "USD", -1, 0),
        ("balanced", [], "USD", 1, -1),
    ],
)
def test_rejects_bad_inputs(args):
    with pytest.raises(ValueError):
        recommend(*args)


def test_none_exclusion_is_ignored():
    assert run("balanced", ["none"]).to_record() == run("balanced", []).to_record()


# --- capital preservation (short horizon / no loss) ----------------------------------------


@pytest.mark.parametrize("limit", ["short_horizon", "no_loss"])
def test_short_horizon_or_no_loss_gets_the_cash_heavy_mix(limit):
    r = recommend("conservative", [], "USD", 10_000, 0, limits=[limit, "sells_all"])
    assert r.targets_variant == "capital_preservation"
    assert r.holdings() == {"BND": 20, "SGOV": 20, "STIP": 20, "VGSH": 20, "SPSB": 10, "USMV": 4, "EFAV": 3, "SPLV": 2, "EEMV": 1}
    assert r.equity_weight() == 10
    assert r.to_record()["inputs"]["limits"] == sorted([limit, "sells_all"])


def test_other_limits_keep_the_standard_conservative_row():
    r = recommend("conservative", [], "USD", 1, 0, limits=["sells_all", "loss_up_to_5"])
    assert r.targets_variant == "standard"
    assert r.holdings() == NONE["conservative"]


def test_capital_preservation_only_applies_to_conservative():
    # A short-horizon limit always caps at Conservative, but the rule must not leak elsewhere.
    r = recommend("balanced", [], "USD", 1, 0, limits=["short_horizon"])
    assert r.targets_variant == "standard"


def test_capital_preservation_row_sums_to_100_and_is_safer_than_conservative():
    assert sum(rec.CAPITAL_PRESERVATION) == pytest.approx(100)
    cons = dict(zip(rec.SLEEVES, rec.TARGETS["conservative"], strict=True))
    cp = dict(zip(rec.SLEEVES, rec.CAPITAL_PRESERVATION, strict=True))
    assert cp["cash"] > cons["cash"]
    assert sum(cp[s] for s in rec.EQUITY_SLEEVES & set(cp)) < 20


def test_sharia_capital_preservation_holds_cash_uninvested():
    r = recommend("conservative", ["sharia_only"], "USD", 1, 0, limits=["short_horizon"])
    assert r.holdings() == {None: 20, "SPSK": 70, "HLAL": 6, "UMMA": 4}


# --- the bitcoin sleeve -------------------------------------------------------------------


def test_bitcoin_sleeve_follows_the_fee_rule():
    pool = sorted((i for i in U.instruments if rec.eligible(i, "crypto", U.as_of, frozenset())), key=rec.rank_key)
    assert [i["ticker"] for i in pool] == ["BITB", "ARKB", "IBIT", "FBTC"]


def test_bitcoin_sleeve_never_holds_futures_ether_or_crypto_equities():
    for t in ("BITO", "ETHA", "BLOK", "GBTC"):
        assert not rec.eligible(BY_TICKER[t], "crypto", U.as_of, frozenset()), t


def test_bitcoin_sleeve_is_exempt_from_the_track_record_rule():
    assert BY_TICKER["BITB"]["inception_date"] > "2023-09-16"
    assert {ln.sleeve: ln.ticker for ln in run("aggressive").lines}["crypto"] == "BITB"


def test_no_spot_bitcoin_fund_falls_back_to_us_equity_not_cash():
    r = run("aggressive", universe=without(*rec.SPOT_BITCOIN))
    ln = {x.sleeve: x for x in r.lines}["crypto"]
    assert (ln.ticker, ln.filled_from, ln.notes) == ("SPMO", "us_equity", ("fallback",))
    assert r.holdings()["SPMO"] == 20


# --- UCITS 20% single-fund cap, drawdown floors, and risk_score ranking --------------------


@pytest.mark.parametrize("profile,combo", [(p, c) for p, c in ALL if "sharia_only" not in c])
def test_ucits_single_fund_weight_cap_holds(profile, combo):
    for ticker, weight in run(profile, combo).holdings().items():
        if ticker is not None:
            assert weight <= rec.MAX_SINGLE_FUND_WEIGHT


def test_lowering_max_single_fund_weight_splits_sleeves_dynamically(monkeypatch):
    monkeypatch.setattr(rec, "MAX_SINGLE_FUND_WEIGHT", 10.0)
    r = run("conservative")
    assert sum(ln.weight for ln in r.lines) == pytest.approx(100)
    assert all(w <= 10.0 for w in r.holdings().values())
    assert r.holdings()["BND"] == 10.0 and r.holdings()["SPAB"] == 10.0


def test_drawdown_floors_strictest_wins_and_blocks_excessive_falls():
    assert rec._drawdown_floor(frozenset()) is None
    assert rec._drawdown_floor(frozenset({"prefers_portfolio_b"})) == -22.0
    assert rec._drawdown_floor(frozenset({"sells_all", "prefers_portfolio_b"})) == -20.0
    assert rec._drawdown_floor(frozenset({"prefers_portfolio_a", "sells_all"})) == -19.0

    # GLDM (-26.27%) breaches sells_all (-20%) and moves safely to cash (SGOV).
    r = recommend("moderately_conservative", [], "USD", 10_000, 0, limits=["sells_all"])
    gold = next(ln for ln in r.lines if ln.sleeve == "gold")
    assert gold.ticker == "SGOV" and gold.filled_from == "cash" and "moved_to_cash" in gold.notes

    # BITB (-53.33%) breaches prefers_portfolio_b (-22%) and falls back to us_equity.
    g = recommend("growth", [], "USD", 10_000, 0, limits=["prefers_portfolio_b"])
    btc = next(ln for ln in g.lines if ln.sleeve == "crypto")
    assert btc.filled_from == "us_equity" and btc.notes == ("fallback",)


def test_risk_score_shifts_equity_selection_and_validates_range():
    low = recommend("balanced", [], "USD", 10_000, 0, risk_score=15.0)
    high = recommend("balanced", [], "USD", 10_000, 0, risk_score=90.0)
    assert next(ln for ln in low.lines if ln.sleeve == "us_equity").ticker == "USMV"
    assert next(ln for ln in high.lines if ln.sleeve == "us_equity").ticker == "SPMO"
    with pytest.raises(ValueError):
        recommend("balanced", [], "USD", 10_000, 0, risk_score=-1.0)
    with pytest.raises(ValueError):
        recommend("balanced", [], "USD", 10_000, 0, risk_score=101.0)
