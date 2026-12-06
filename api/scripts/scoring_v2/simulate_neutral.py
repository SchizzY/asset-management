"""scoring_v2 stress test: every answer combination equally likely (neutral population).

Exact enumeration, no sampling. Applies the signed-off v2 cut-offs and limits (CAP-15)
and prints the profile spread plus how often each limit fires, lowers and is the sole reason.
Run from api/:  .venv/bin/python scripts/scoring_v2/simulate_neutral.py
"""
import itertools
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # api/
import numpy as np
from app.services import scoring as v1
P, CW, TW = v1.POINTS, v1.CAPACITY_WEIGHTS, v1.TOLERANCE_WEIGHTS
NAMES = ["Conservative","Mod. conservative","Balanced","Growth","Aggressive"]
CONS, MODC, BAL, GRO, AGG = range(5)
TARGET = [15,20,30,20,15]
AGES = range(20, 76)

# ---- capacity side: every combination x age ----
cap_rows = []
for h,e,i,nw,wd,ct,age in itertools.product(P["horizon"],P["emergency_fund"],P["income_stability"],
        P["liquid_net_worth_share"],P["withdrawal_expected"],P["contributes_monthly"],AGES):
    C = (CW["horizon"]*P["horizon"][h] + CW["emergency_fund"]*P["emergency_fund"][e]
         + CW["liquid_net_worth_share"]*P["liquid_net_worth_share"][nw]
         + CW["withdrawal_expected"]*P["withdrawal_expected"][wd]
         + CW["income_stability"]*P["income_stability"][i] + CW["age"]*v1.age_points(age)
         + CW["contributes_monthly"]*P["contributes_monthly"][ct])
    caps = {"horizon_lt_2y": CONS if h=="lt_2y" else 4, "horizon_2_5y": BAL if h=="2_5y" else 4,
            "withdraw_25pct_3y": BAL if wd=="yes" else 4, "no_emergency_fund": BAL if e=="none" else 4,
            "net_worth_gt_50pct": GRO if nw=="gt_50" else 4}
    cap_rows.append((C, caps))
# ---- tolerance side ----
tol_rows = []
for g,dd,ml,pf,ex in itertools.product(P["primary_goal"],P["drawdown_reaction"],P["max_loss"],
        P["portfolio_preference"],P["experience"]):
    T = (TW["primary_goal"]*P["primary_goal"][g] + TW["drawdown_reaction"]*P["drawdown_reaction"][dd]
         + TW["max_loss"]*P["max_loss"][ml] + TW["portfolio_preference"]*P["portfolio_preference"][pf]
         + TW["experience"]*P["experience"][ex])
    caps = {"sell_all": MODC if dd=="sell_all" else 4, "sell_some": GRO if dd=="sell_some" else 4,
            "loss_0": CONS if ml=="0" else 4, "loss_5": MODC if ml=="-5" else 4, "loss_15": BAL if ml=="-15" else 4,
            "portfolio_A": MODC if pf=="A" else 4, "portfolio_B": GRO if pf=="B" else 4,
            "no_experience": GRO if ex=="none" else 4}
    tol_rows.append((T, caps))

C = np.array([r[0] for r in cap_rows]); T = np.array([r[0] for r in tol_rows])
cap_names = list(cap_rows[0][1]); tol_names = list(tol_rows[0][1])
CC = np.array([[r[1][k] for k in cap_names] for r in cap_rows], dtype=np.int8)
TC = np.array([[r[1][k] for k in tol_names] for r in tol_rows], dtype=np.int8)
N = len(C)*len(T)
print(f"population: {len(C):,} capacity combos x {len(T)} tolerance combos = {N:,} customers (every one equally likely)\n")

S = np.round(np.minimum.outer(C,T) + 0.25*np.abs(np.subtract.outer(C,T)), 2).ravel()
cuts = np.array([22.58, 36.66, 57.27, 74.38])  # fixed: calibrated on consistent customers (lambda=0.7)
band = np.searchsorted(cuts, S, side="right").astype(np.int8)
print("v1 for comparison: C/T/S cut-offs 28 / 59 / 84 / 92 (power mean capacity)")
print(f"v2 cut-offs on S:  {' / '.join(f'{c:.2f}' for c in cuts)}")
print(f"S range: {S.min():.2f} .. {S.max():.2f}, median {np.median(S):.2f}\n")

capmin_c = CC.min(axis=1); capmin_t = TC.min(axis=1)
ceiling = np.minimum.outer(capmin_c, capmin_t).ravel()
final = np.minimum(band, ceiling)
print(f"{'profile':<20}{'target':>8}{'by S':>9}{'final':>9}")
for p in range(5):
    print(f"{NAMES[p]:<20}{TARGET[p]:>7}%{100*np.mean(band==p):>8.1f}%{100*np.mean(final==p):>8.1f}%")
print(f"\nlowered by at least one limit: {100*np.mean(final<band):.1f}%")
moves = final < band
print(f"average drop when lowered: {np.mean(band[moves]-final[moves]):.2f} profiles\n")

print(f"{'limit':<22}{'caps at':<19}{'fires':>7}{'lowers':>8}{'sole reason':>13}")
allcap = [(n, CC[:,j], 'c') for j,n in enumerate(cap_names)] + [(n, TC[:,j], 't') for j,n in enumerate(tol_names)]
full = {}
for n,col,side in allcap:
    full[n] = (np.repeat(col, len(T)) if side=='c' else np.tile(col, len(C)))
for n,col,side in allcap:
    v = full[n]; cap = int(v.min())
    fires = v < 4
    lowers = fires & (v < band)
    # sole reason: this limit lowers AND every other limit's ceiling is >= band (others wouldn't lower)
    others = np.full(N, 4, dtype=np.int8)
    for m in full:
        if m != n: others = np.minimum(others, full[m])
    sole = lowers & (others >= band)
    print(f"{n:<22}{NAMES[cap]:<19}{100*fires.mean():>6.1f}%{100*lowers.mean():>7.1f}%{100*sole.mean():>12.1f}%")
