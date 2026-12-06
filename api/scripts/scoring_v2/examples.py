"""Score the 22 example customers from tests/test_scoring.py under scoring_v2 and flag v1 label changes.
Run from api/:  .venv/bin/python scripts/scoring_v2/examples.py
"""
import sys
from pathlib import Path
_api = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(_api), str(_api / "tests")]
from app.services import scoring as v1
from test_scoring import EXAMPLES, AS_OF
P, CW, TW = v1.POINTS, v1.CAPACITY_WEIGHTS, v1.TOLERANCE_WEIGHTS
NAMES = ["Cons","ModCons","Bal","Growth","Aggr"]; FULL = list(v1.PROFILES)
CUTS = (22.58, 36.66, 57.27, 74.38)
CONS, MODC, BAL, GRO, AGG = range(5)
def v2(a):
    age = AS_OF.year - a.year_of_birth
    C = (CW["horizon"]*P["horizon"][a.horizon] + CW["emergency_fund"]*P["emergency_fund"][a.emergency_fund]
         + CW["liquid_net_worth_share"]*P["liquid_net_worth_share"][a.liquid_net_worth_share]
         + CW["withdrawal_expected"]*P["withdrawal_expected"][a.withdrawal_expected]
         + CW["income_stability"]*P["income_stability"][a.income_stability] + CW["age"]*v1.age_points(age)
         + CW["contributes_monthly"]*(1.0 if a.monthly_contribution > 0 else 0.0))
    T = sum(w*P[q][getattr(a,q)] for q,w in TW.items())
    S = round(min(C,T) + 0.25*abs(C-T), 2)
    band = sum(S >= c for c in CUTS)
    caps = []
    if a.horizon=="lt_2y": caps.append((CONS,"horizon<2y"))
    if a.horizon=="2_5y": caps.append((BAL,"horizon 2-5y"))
    if a.withdrawal_expected=="yes": caps.append((BAL,"withdraw>25%"))
    if a.emergency_fund=="none": caps.append((BAL,"no emerg. fund"))
    if a.drawdown_reaction=="sell_all": caps.append((MODC,"sells all"))
    if a.drawdown_reaction=="sell_some": caps.append((GRO,"sells some"))
    if a.max_loss=="0": caps.append((CONS,"loss 0%"))
    if a.max_loss=="-5": caps.append((MODC,"loss -5%"))
    if a.max_loss=="-15": caps.append((BAL,"loss -15%"))
    if a.portfolio_preference=="A": caps.append((MODC,"picks A"))
    if a.portfolio_preference=="B": caps.append((GRO,"picks B"))
    if a.liquid_net_worth_share=="gt_50": caps.append((GRO,">50% net worth"))
    if a.experience=="none": caps.append((GRO,"no experience"))
    final = min([band]+[c for c,_ in caps])
    binding = [n for c,n in caps if c==final and c<band]
    return C,T,S,band,final,binding
print(f"{'#':>2} {'example':<36}{'v1 label':<9}{'C':>6}{'T':>6}{'S':>7} {'by S':<7}{'v2':<8}{'binding limit(s)'}")
for i,(name,a,exp) in enumerate(EXAMPLES,1):
    C,T,S,band,final,b = v2(a)
    lab = NAMES[FULL.index(exp)]
    mark = "" if NAMES[final]==lab else "  <- differs"
    print(f"{i:>2} {name:<36}{lab:<9}{C:>6.1f}{T:>6.1f}{S:>7.2f} {NAMES[band]:<7}{NAMES[final]:<8}{', '.join(b) or '-'}{mark}")
