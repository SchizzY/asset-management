"""Derive the scoring_v2 cut-offs: the 15th/35th/65th/85th percentiles of S for consistent customers.

The bell target 15/20/30/20/15 applies to the score alone (before limits), so limits play no part here.
Signed off at lambda=0.7 -> 22.58 / 36.66 / 57.27 / 74.38. lambda=0.5 and 0.85 are shown for sensitivity.
Run from api/:  .venv/bin/python scripts/scoring_v2/calibrate_cutoffs.py
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # api/
from statistics import NormalDist

import numpy as np
from app.services import scoring as v1
P, CW, TW = v1.POINTS, v1.CAPACITY_WEIGHTS, v1.TOLERANCE_WEIGHTS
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
    return S

for lam in (0.5, 0.7, 0.85):
    q = np.percentile(run(lam), [15,35,65,85])
    print(f"lambda={lam}: cut-offs at 15/35/65/85th pct of S = " + " / ".join(f"{x:.2f}" for x in q))
