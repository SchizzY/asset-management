# Risk scoring — `scoring_v1`

> **Superseded for new assessments by [`scoring_v2`](scoring_v2.md).** v1 is kept unchanged so assessments
> already scored with it can be explained and re-scored exactly.

Code: [`api/app/services/scoring.py`](../api/app/services/scoring.py). Tests: [`api/tests/test_scoring.py`](../api/tests/test_scoring.py).
Agreed on 2026-12-03. Changing any number below means a new version (`scoring_v2`), never an edit of v1:
every stored assessment records the version that produced it.

## How a profile is reached

1. **Points.** Each answer gets 0 (safest) to 1 (riskiest). Uneven spacing reflects the real gap between options.
2. **Capacity C (0–100)** — weighted power mean (p = 0.5) of Section A, so one weak answer pulls it down.
3. **Tolerance T (0–100)** — weighted average of Section B.
4. **Combined S = min(C, T) + 0.25 · |C − T|**, rounded to 2 dp. The weaker side dominates.
5. **Band** S into a profile using the cut-offs.
6. **Hard limits** cap the profile. The strictest wins; a limit can never raise a profile.

## Weights and points

| Capacity | Weight | Points (safest → riskiest) |
|---|---|---|
| Horizon | 30 | <2y 0 · 2–5y .35 · 5–10y .75 · 10y+ 1 |
| Emergency fund | 15 | none 0 · <3m .4 · 3–6m .8 · 6m+ 1 |
| Share of liquid net worth | 15 | >50% .1 · 25–50% .45 · 10–25% .8 · <10% 1 |
| Withdrawal within 3 years | 15 | yes 0 · no 1 |
| Income stability | 12 | none earned .2 · self-employed .55 · variable .6 · salaried 1 |
| Age (at submission) | 8 | 1 at ≤30, falling linearly to 0 at 75 |
| Contributes monthly | 5 | no 0 · yes 1 |

| Tolerance | Weight | Points |
|---|---|---|
| Reaction to a 20% fall | 30 | sell all 0 · sell some .35 · hold .75 · buy more 1 |
| Max one-year loss | 25 | 0% 0 · −5% .25 · −15% .65 · −30%+ 1 |
| Portfolio A/B/C | 20 | A .15 · B .55 · C 1 |
| Goal | 15 | preservation 0 · income .3 · balanced .65 · aggressive 1 |
| Experience | 10 | none .2 · funds .6 · stocks/ETFs 1 · derivatives 1 |

## Cut-offs

| Conservative | Moderately conservative | Balanced | Growth | Aggressive |
|---|---|---|---|---|
| S < 28 | 28 – 59 | 59 – 84 | 84 – 92 | ≥ 92 |

Fitted so 22 hand-labelled example customers land where an adviser would put them (all 22 do; they are the
`EXAMPLES` in the tests).

## Hard limits

| Limit | Caps at |
|---|---|
| Horizon under 2 years | Conservative |
| Can't accept any loss | Conservative |
| Would sell everything after a 20% fall | Moderately conservative |
| Wouldn't buy more after a 20% fall | Growth (Aggressive needs "buy more") |

## What is recorded

`Result.to_record()`: version, final profile, C, T, S, profile by score alone, every limit that fired, the
binding limit (if it lowered the profile), per-question answer/points/weight, cut-offs, age and the date used.

POST /assessments scores on the server's UTC date (never a client-supplied date) and writes the answers,
`profile`, `scoring_version` and this record (`scoring` JSONB) in one INSERT; `created_at` is the same instant,
so `scoring.as_of` equals its UTC date. A database check (migration 0002) rejects any new row missing the score
or whose `profile`/`scoring_version` columns disagree with the record. To explain a stored assessment, re-run
`score(Answers.from_inputs(row.inputs), as_of, get_version(row.scoring_version))`: it must reproduce
`row.scoring` exactly (tested against the real database). `explain(record)` turns a stored record into the
reasons returned to the customer.

## Guarantees (tested exhaustively)

- A riskier answer, a younger age or contributing monthly never lowers C or T (all 1,024 capacity combinations × 10 ages; all 768 tolerance combinations).
- S is monotonic in C and T and always lies between them; bands are monotonic.
- Limits only lower a profile, and loosen (never tighten) as answers get riskier.
- Every profile is reachable; output is deterministic.

## How the numbers were chosen

A simulation compared equal weights, doubled weights, these weights, these plus the weakest-link mean, and a
contradiction penalty, against the 22 examples and 20,000 simulated customers with correlated answers. The
penalty was rejected because a safer answer could raise the profile in 15 cases. Simulated mix with v1:
Conservative 34% · Moderately conservative 34% · Balanced 27% · Growth 4% · Aggressive 1%.
