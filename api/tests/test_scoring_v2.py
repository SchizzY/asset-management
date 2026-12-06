"""scoring_v2, as signed off in docs/scoring_v2.md. v1 is pinned in test_scoring.py."""

import itertools
import json
from dataclasses import replace

import pytest

from app.services import scoring
from app.services.scoring import PROFILES, V2, Answers
from tests.test_scoring import AS_OF, EXAMPLES, HIGH_CAPACITY, ORDER, TOLERANCE_QS, answers


def score(a: Answers) -> scoring.Result:
    return scoring.score(a, AS_OF, V2)


# v1 labels, except where v2 deliberately moves a customer (docs/scoring_v2.md).
V2_CHANGES = {
    "Retiree drawing income soon": "moderately_conservative",
    "Keen, but most of net worth here": "growth",
    "Buys the dip, 5-10y, solid": "aggressive",
    "Aggressive goal, holds, -30, C": "aggressive",
    "Long horizon, keen, holds": "aggressive",
    "50, wealthy, holds, picks C": "aggressive",
}
V2_EXAMPLES = [(name, a, V2_CHANGES.get(name, v1)) for name, a, v1 in EXAMPLES]

BEST = answers(30, 3, 3, 3, 3, 1, 1, 3, 3, 3, 2, 3)

LIMITS = {  # code -> (answer that triggers it, highest profile allowed)
    "short_horizon": ({"horizon": "lt_2y"}, "conservative"),
    "no_loss": ({"max_loss": "0"}, "conservative"),
    "sells_all": ({"drawdown_reaction": "sell_all"}, "moderately_conservative"),
    "loss_up_to_5": ({"max_loss": "-5"}, "moderately_conservative"),
    "prefers_portfolio_a": ({"portfolio_preference": "A"}, "moderately_conservative"),
    "medium_horizon": ({"horizon": "2_5y"}, "balanced"),
    "withdrawal_soon": ({"withdrawal_expected": "yes"}, "balanced"),
    "no_emergency_fund": ({"emergency_fund": "none"}, "balanced"),
    "loss_up_to_15": ({"max_loss": "-15"}, "balanced"),
    "sells_some": ({"drawdown_reaction": "sell_some"}, "growth"),
    "no_experience": ({"experience": "none"}, "growth"),
    "concentrated": ({"liquid_net_worth_share": "gt_50"}, "growth"),
    "prefers_portfolio_b": ({"portfolio_preference": "B"}, "growth"),
}


def test_new_assessments_use_v2() -> None:
    assert scoring.CURRENT is V2
    assert scoring.VERSION == "scoring_v2"
    assert scoring.score(BEST, AS_OF).version == "scoring_v2"


def test_stored_versions_resolve_and_unknown_ones_are_refused() -> None:
    assert scoring.get_version("scoring_v1") is scoring.V1
    assert scoring.get_version("scoring_v2") is V2
    with pytest.raises(ValueError, match="unknown scoring version"):
        scoring.get_version("scoring_v3")


def test_signed_off_numbers_are_pinned() -> None:
    # docs/scoring_v2.md, signed off 2026-12-03. Changing any of these means scoring_v3.
    assert V2.cutoffs == (22.58, 36.66, 57.27, 74.38)
    assert V2.capacity_power == 1.0
    assert scoring.GAP_SHARE == 0.25


@pytest.mark.parametrize("name,a,expected", V2_EXAMPLES, ids=[e[0] for e in V2_EXAMPLES])
def test_example_customers(name, a, expected) -> None:
    assert score(a).profile == expected


def test_every_profile_reachable() -> None:
    assert {score(a).profile for _, a, _ in V2_EXAMPLES} == set(PROFILES)


@pytest.mark.parametrize("code", LIMITS)
def test_each_limit_fires_and_binds(code) -> None:
    change, max_profile = LIMITS[code]
    assert score(BEST).profile == "aggressive" and not score(BEST).limits
    r = score(replace(BEST, **change))
    assert [lim.code for lim in r.limits] == [code]
    assert r.limits[0].max_profile == max_profile
    assert r.binding_limit.code == code
    assert r.profile == max_profile


def test_holding_through_a_fall_is_not_capped() -> None:
    # v1 capped anyone who didn't buy more at Growth; v2 does not.
    r = score(replace(BEST, drawdown_reaction="hold"))
    assert r.profile == "aggressive"
    assert r.limits == ()


CAPACITY_LIMIT_QS = ["horizon", "emergency_fund", "liquid_net_worth_share", "withdrawal_expected"]


def test_limits_never_raise_and_loosen_with_riskier_answers() -> None:
    # Every tolerance combination x every option of the capacity questions that carry limits.
    def cap(a):
        lim = scoring.limits_for(a, V2)
        return PROFILES.index(lim[0].max_profile) if lim else len(PROFILES) - 1

    qs = TOLERANCE_QS + CAPACITY_LIMIT_QS
    seen_bands = set()
    for combo in itertools.product(*(range(len(ORDER[q])) for q in qs)):
        idx = dict(zip(qs, combo))
        a = replace(HIGH_CAPACITY, **{q: ORDER[q][i] for q, i in idx.items()})
        r = score(a)
        seen_bands.add(r.score_profile)
        assert PROFILES.index(r.profile) == min(cap(a), PROFILES.index(r.score_profile))
        for q in qs:
            if idx[q] + 1 < len(ORDER[q]):
                assert cap(replace(a, **{q: ORDER[q][idx[q] + 1]})) >= cap(a), (idx, q)
    assert seen_bands == set(PROFILES)


def test_high_capacity_low_tolerance_stays_cautious() -> None:
    # Interview Q4: plenty of money and time, but can't stomach losses.
    assert score(HIGH_CAPACITY).profile == "conservative"
    sells = dict((n, a) for n, a, _ in EXAMPLES)["High capacity, sells at the bottom"]
    assert score(sells).profile == "moderately_conservative"


def test_capacity_is_a_plain_weighted_average() -> None:
    a = EXAMPLES[9][1]
    items = scoring.capacity_breakdown(a, scoring.age_on(a.year_of_birth, AS_OF))
    expected = sum(c.weight * c.points for c in items)
    assert score(a).capacity == round(expected, 2)


def test_band_edges() -> None:
    assert [scoring.band(c, V2) for c in V2.cutoffs] == [1, 2, 3, 4]
    assert [scoring.band(round(c - 0.01, 2), V2) for c in V2.cutoffs] == [0, 1, 2, 3]


def test_explain_uses_v2_bands_and_refuses_unknown_versions() -> None:
    rec = score(EXAMPLES[1][1]).to_record()  # house deposit in 18 months
    first, capped = scoring.explain(rec)
    assert first.endswith("in the growth band (57.27 to under 74.38).")
    assert capped == "Capped at conservative: Money is needed within 2 years."
    with pytest.raises(ValueError, match="unknown scoring version"):
        scoring.explain({**rec, "version": "scoring_v9"})


def test_record_is_deterministic_and_round_trips() -> None:
    a = EXAMPLES[1][1]  # house deposit in 18 months
    rec = score(a).to_record()
    assert all(score(a).to_record() == rec for _ in range(3))
    assert json.loads(json.dumps(rec)) == rec
    assert rec["version"] == "scoring_v2"
    assert rec["cutoffs"] == list(V2.cutoffs)
    assert rec["binding_limit"]["code"] == "short_horizon"
