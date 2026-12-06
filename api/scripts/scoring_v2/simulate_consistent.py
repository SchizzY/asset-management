"""scoring_v2 main check: consistent customers (the population the cut-offs are calibrated on).

Each customer has a hidden capacity appetite and tolerance appetite (correlation RHO); each answer
follows its appetite with strength lambda, and every option is equally popular overall. Prints the
spread by score and after limits for lambda = 0.5 / 0.7 / 0.85, per-limit effect, and the
high-capacity / low-tolerance (interview Q4) customers.
Run from api/:  .venv/bin/python scripts/scoring_v2/simulate_consistent.py
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # api/
from statistics import NormalDist

import numpy as np
from app.services import scoring as v1
P, CW, TW = v1.POINTS, v1.CAPACITY_WEIGHTS, v1.TOLERANCE_WEIGHTS
NAMES = ["Conservative","Mod. conservative","Balanced","Growth","Aggressive"]
CONS, MODC, BAL, GRO, AGG = range(5)
CUTS = np.array([22.58, 36.66, 57.27, 74.38])   # from calibrate_cutoffs.py at lambda=0.7
N, RHO = 400_000, 0.5
nd = NormalDist()

def ordered(q):  # options safest -> riskiest
    return sorted(P[q], key=lambda o: P[q][o])

def answer(latent, lam, rng, q):
    opts = ordered(q); k = len(opts)
    y = lam*latent + np.sqrt(1-lam**2)*rng.standard_normal(latent.shape)
    th = np.array([nd.inv_cdf(i/k) for i in range(1, k)])   # equal marginal shares
    idx = np.searchsorted(th, y)
    return np.array(opts, dtype=object)[idx], idx

def run(lam, seed=7):
    rng = np.random.default_rng(seed)
    zc = rng.standard_normal(N)
    zt = RHO*zc + np.sqrt(1-RHO**2)*rng.standard_normal(N)
    A = {}
    for q in ["horizon","emergency_fund","income_stability","liquid_net_worth_share","withdrawal_expected","contributes_monthly"]:
        A[q] = answer(zc, lam, rng, q)[0]
    for q in ["primary_goal","drawdown_reaction","max_loss","portfolio_preference","experience"]:
        A[q] = answer(zt, lam, rng, q)[0]
    age = rng.integers(20, 76, N)
    pts = lambda q: np.vectorize(P[q].get)(A[q]).astype(float)
    agep = np.clip((75-age)/45, 0, 1)
    C = sum(CW[q]*pts(q) for q in ["horizon","emergency_fund","liquid_net_worth_share","withdrawal_expected","income_stability","contributes_monthly"]) + CW["age"]*agep
    T = sum(TW[q]*pts(q) for q in TW)
    S = np.round(np.minimum(C,T) + 0.25*np.abs(C-T), 2)
    band = np.searchsorted(CUTS, S, side="right")
    lim = {
        "horizon_lt_2y":     np.where(A["horizon"]=="lt_2y", CONS, 4),
        "horizon_2_5y":      np.where(A["horizon"]=="2_5y", BAL, 4),
        "withdraw_25pct_3y": np.where(A["withdrawal_expected"]=="yes", BAL, 4),
        "no_emergency_fund": np.where(A["emergency_fund"]=="none", BAL, 4),
        "sell_all":          np.where(A["drawdown_reaction"]=="sell_all", MODC, 4),
        "sell_some":         np.where(A["drawdown_reaction"]=="sell_some", GRO, 4),
        "loss_0":            np.where(A["max_loss"]=="0", CONS, 4),
        "loss_5":            np.where(A["max_loss"]=="-5", MODC, 4),
        "loss_15":           np.where(A["max_loss"]=="-15", BAL, 4),
        "portfolio_A":       np.where(A["portfolio_preference"]=="A", MODC, 4),
        "portfolio_B":       np.where(A["portfolio_preference"]=="B", GRO, 4),
        "net_worth_gt_50pct": np.where(A["liquid_net_worth_share"]=="gt_50", GRO, 4),
        "no_experience":     np.where(A["experience"]=="none", GRO, 4),
    }
    ceil = np.min(np.stack(list(lim.values())), axis=0)
    final = np.minimum(band, ceil)
    out = {"by_s": [100*np.mean(band==p) for p in range(5)], "final": [100*np.mean(final==p) for p in range(5)],
           "lowered": 100*np.mean(final<band), "drop": float(np.mean((band-final)[final<band])) if (final<band).any() else 0}
    per = {}
    for n,v in lim.items():
        others = np.min(np.stack([w for m,w in lim.items() if m!=n]), axis=0)
        lowers = v < band
        per[n] = (100*np.mean(lowers), 100*np.mean(lowers & (others>=band)))
    out["per"] = per
    # Q4-style customer share: capacity top third, tolerance bottom third
    hc_lt = (C >= np.percentile(C, 67)) & (T <= np.percentile(T, 33))
    out["q4"] = [100*np.mean(final[hc_lt]==p) for p in range(5)]
    return out

res = {lam: run(lam) for lam in (0.5, 0.7, 0.85)}
print(f"N={N:,} per run, capacity/tolerance appetite correlation rho={RHO}; cut-offs fixed at {' / '.join(map(str,CUTS))}\n")
print(f"{'profile':<20}" + "".join(f"{'λ='+str(l)+' by S':>14}{'final':>8}" for l in res))
for p in range(5):
    print(f"{NAMES[p]:<20}" + "".join(f"{r['by_s'][p]:>13.1f}%{r['final'][p]:>7.1f}%" for r in res.values()))
print(f"{'lowered by a limit':<20}" + "".join(f"{'':>14}{r['lowered']:>7.1f}%" for r in res.values()))
print(f"{'avg drop (profiles)':<20}" + "".join(f"{'':>14}{r['drop']:>8.2f}" for r in res.values()))
print("\nper limit: lowers the profile / sole reason")
print(f"{'limit':<20}" + "".join(f"{'λ='+str(l):>18}" for l in res))
for n in res[0.7]["per"]:
    print(f"{n:<20}" + "".join(f"{r['per'][n][0]:>9.1f}% /{r['per'][n][1]:>5.1f}%" for r in res.values()))
print("\nhigh capacity (top third) + low tolerance (bottom third) -> final profile")
for l,r in res.items():
    print(f"  λ={l}: " + "  ".join(f"{NAMES[p][:8]} {r['q4'][p]:.0f}%" for p in range(5)))
