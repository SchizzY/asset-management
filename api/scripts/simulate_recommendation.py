"""Print recommendation_v1 over all 5 profiles (+ the short-horizon variant) x 8 exclusion combos (docs/recommendation.md).

Calls the real api/app/services/recommendation.py, so the printout can't drift from the code. Run from the
repo root:

    api/.venv/bin/python api/scripts/simulate_recommendation.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

API = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API))

from app.services import recommendation as rec  # noqa: E402
from app.services.scoring import PROFILES  # noqa: E402

SHORT = dict(zip(PROFILES, ("Cons", "ModCons", "Bal", "Growth", "Aggr"), strict=True))
# Each profile, plus Conservative capped by a short-horizon limit (the cash-heavy variant).
CASES = [(p, (), SHORT[p]) for p in PROFILES] + [("conservative", ("short_horizon",), "Cons<2y")]
COMBOS = [
    (), ("no_crypto",), ("esg_preference",), ("sharia_only",),
    ("sharia_only", "esg_preference"), ("no_crypto", "esg_preference"),
    ("no_crypto", "sharia_only"), ("no_crypto", "sharia_only", "esg_preference"),
]  # fmt: skip


def main() -> None:
    u = rec.default_universe()
    by_ticker = {i["ticker"]: i for i in u.instruments}
    snapshot = json.loads((API.parent / "snapshot.json").read_text())
    prices = {p["ticker"]: p for p in snapshot["prices"]}
    print(f"{rec.VERSION}  universe as_of={u.as_of} sha256={u.sha256[:12]}  "
          f"snapshot as_of={snapshot['as_of']}\n")

    print("== Eligibility funnel per sleeve (no exclusions) ==")
    for s in (*rec.SLEEVES, "global_equity", "sukuk"):
        in_sleeve = [i for i in u.instruments if i["sleeve"] == s]
        ok = sorted((i for i in in_sleeve if rec.eligible(i, s, u.as_of, frozenset())), key=rec.rank_key)
        print(f"{s:22} {len(in_sleeve):>3} -> {len(ok):>2} eligible; ranked: "
              + ", ".join(f"{i['ticker']}({i['expense_ratio_pct']:g})" for i in ok[:6])
              + (" …" if len(ok) > 6 else ""))

    print("\n== Portfolios (CASH* = held as cash, no fund; stats are naive weighted averages) ==")
    edges: dict[tuple, list[str]] = {}
    for combo in COMBOS:
        print(f"\n-- exclusions: {'+'.join(combo) or 'none'}")
        for p, limits, label in CASES:
            r = rec.recommend(p, combo, "USD", 100, 0, limits=limits)
            held = r.holdings()
            w = lambda f: sum(v * (f(t) or 0) for t, v in held.items() if t) / 100  # noqa: E731
            er = w(lambda t: by_ticker[t]["expense_ratio_pct"])
            vol = w(lambda t: prices[t]["volatility_1y_pct"])
            dd = w(lambda t: prices[t]["max_drawdown_3y_pct"])
            body = " · ".join(f"{t or 'CASH*'} {v:g}" for t, v in
                              sorted(held.items(), key=lambda kv: (-kv[1], kv[0] or "")))
            btc = sum(ln.weight for ln in r.lines if ln.filled_from == "crypto")
            print(f"  {label:8} eq={r.equity_weight():>4g}% btc={btc:g}%  ER={er:.3f}%  vol~{vol:4.1f}%  "
                  f"dd3y~{dd:6.1f}%  | {body}")
            for ln in r.lines:
                if ln.notes:
                    key = ("+".join(combo) or "none", ln.sleeve, ln.ticker or "CASH*", ",".join(ln.notes))
                    edges.setdefault(key, []).append(label)

    print("\n== Sleeves that did not fill normally ==")
    for (label, sleeve, ticker, notes), profs in edges.items():
        print(f"{label:40} {sleeve:22} {ticker:6} {notes:30} [{','.join(profs)}]")


if __name__ == "__main__":
    main()
