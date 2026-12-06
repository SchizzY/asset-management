# Risk scoring — `scoring_v2` design

**Status:** signed off 2026-12-03 and **live**: new assessments are scored with v2 (`scoring.CURRENT`).
Code: [`api/app/services/scoring.py`](../api/app/services/scoring.py) (`V2`). Tests: [`api/tests/test_scoring_v2.py`](../api/tests/test_scoring_v2.py).
[`scoring_v1`](scoring.md) stays in the same module unchanged, so a stored assessment is always re-scored with
the version recorded on it (`scoring.get_version`, which refuses unknown versions).

Simulations: [`api/scripts/scoring_v2/`](../api/scripts/scoring_v2/) (run from `api/`, needs numpy).

## Why change v1

If every answer option is equally likely, v1 puts 71% of scores in Moderately conservative before any limit
applies. Growth gets 0.1% and Aggressive 0%. The power-mean capacity and high cut-offs (28 / 59 / 84 / 92)
pull almost everyone down.

## Decisions

Points and weights are **unchanged** from v1.

1. **Target spread.** Before hard limits, the score alone should split customers 15 / 20 / 30 / 20 / 15
   (Conservative / Moderately conservative / Balanced / Growth / Aggressive).
2. **Calibration population: consistent customers.**
   - Each customer has a hidden capacity appetite and a hidden tolerance appetite, correlated at ρ = 0.5.
   - Each answer follows its appetite with strength λ = 0.7.
   - Every option is equally popular overall.
   - A neutral population, where every answer is independent, is used only as a stress test. Calibrating on it
     produced a U-shape on realistic customers.
3. **Combining rule.**
   - Capacity C is a plain weighted average (p = 1, was a p = 0.5 power mean).
   - Tolerance T is a weighted average.
   - **S = min(C, T) + ¼·|C − T|**, which equals 0.75 · the weaker side + 0.25 · the stronger side.
4. **Cut-offs on S:** **22.58 / 36.66 / 57.27 / 74.38**. These are the 15th / 35th / 65th / 85th percentiles of S
   for consistent customers (`calibrate_cutoffs.py`, N = 400k, seed 7).
5. **Hard limits.** Each limit only lowers a profile, never raises one, and the strictest wins.

| Answer | Profile at most |
|---|---|
| Sells everything after a 20% fall | Moderately conservative |
| Sells some after a 20% fall | Growth |
| Max one-year loss 0% | Conservative |
| Max one-year loss −5% | Moderately conservative |
| Max one-year loss −15% | Balanced |
| Horizon under 2 years | Conservative |
| Horizon 2–5 years | Balanced |
| Withdraws more than 25% within 3 years | Balanced |
| No emergency fund | Balanced |
| No investment experience | Growth |
| More than 50% of liquid net worth invested here | Growth |
| Picks portfolio A | Moderately conservative |
| Picks portfolio B | Growth |

The loss ladder is tied to the historical falls in the brief (about −19%, −22% and −32%). A one-year loss is not
the same as a peak-to-trough fall, and the results page should say so.

## Simulated outcome (consistent customers, λ = 0.7)

| | Cons | ModCons | Bal | Growth | Aggr |
|---|---|---|---|---|---|
| By score | 15.0% | 20.0% | 30.0% | 20.0% | 15.0% |
| After limits | 41.9% | 27.6% | 21.0% | 3.9% | 5.6% |

- **Growth is thin by design.** The −15% → Balanced limit means that reaching Growth requires accepting a loss
  as large as Growth portfolios have actually had.
- Customers with high capacity but low tolerance (top third of C, bottom third of T) all end up Conservative or
  Moderately conservative.
- The figures hold up at λ = 0.5 and 0.85 (see `simulate_consistent.py`).

## Example customers

The 22 examples in `api/tests/test_scoring.py` keep v1 labels except:

- \#1 becomes Moderately conservative;
- \#15 becomes Growth (net-worth limit);
- \#17–20 become Aggressive.

\#16 stays Growth, but the reason is now the no-experience limit. See `examples.py`.

## Scripts

| Script | What it does |
|---|---|
| `calibrate_cutoffs.py` | Derives the cut-offs (λ = 0.5 / 0.7 / 0.85) |
| `simulate_consistent.py` | Spread before and after limits, the effect of each limit, high-capacity/low-tolerance customers |
| `simulate_neutral.py` | Stress test that enumerates all 44M answer combinations |
| `examples.py` | Scores the 22 example customers under v2 |

The scripts compute v2 independently of `api/app/services/scoring.py` (only the points and weights are shared), so they
double as a cross-check: `examples.py` agrees with `test_scoring_v2.py` on all 22 customers. The cut-off
constants are pinned in the tests; re-run `calibrate_cutoffs.py` to regenerate them.
