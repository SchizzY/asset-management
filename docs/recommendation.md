# Portfolio recommendation — `recommendation_v1`

Code: [`api/app/services/recommendation.py`](../api/app/services/recommendation.py). Tests: [`api/tests/test_recommendation.py`](../api/tests/test_recommendation.py).
Printout of every portfolio: `api/.venv/bin/python api/scripts/simulate_recommendation.py` (calls the real module).
Accepted 2026-12-04 (walked through with the owner; replaces the 2026-12-03 one-click acceptance). Any change to a number, filter or tie-break below means a new version
(`recommendation_v2`), never an edit of v1. Every stored assessment records the version that produced it.

## How a recommendation is reached

1. **Profile → target weights** from a fixed table (below). No optimiser, no market data.
2. **Each sleeve gets one instrument**: filter the universe to eligible funds, apply the customer's
   exclusions, rank, take the top one.
3. **If a sleeve has no eligible instrument**, use its declared fallback sleeve. If that is empty too, the
   weight moves to the cash sleeve (its fund, or plain cash if there is none). A gap never moves weight into equity, so it never makes a portfolio riskier.
4. **Notional = weight × initial amount**, in the customer's base currency (no FX conversion needed).
5. **Market data** (price, 1y/3y return, volatility, max drawdown) is fetched for the 3–8 chosen tickers
   only, each time a result is opened, and shown alongside. It never changes the weights or the picks.

## Target weights (percent)

| Profile | US equity | Developed ex-US | Emerging | Core bonds | Inflation-linked | Cash | Gold | Bitcoin | **Equity + bitcoin** |
|---|---|---|---|---|---|---|---|---|---|
| Conservative | 12 | 6 | 2 | 50 | 15 | 15 | 0 | 0 | **20** |
| Moderately conservative | 24 | 12 | 4 | 35 | 10 | 10 | 5 | 0 | **40** |
| Balanced | 36 | 18 | 6 | 23 | 7 | 5 | 5 | 0 | **60** |
| Growth | 43 | 22.5 | 7.5 | 13 | 4 | 3 | 5 | 2 | **75** |
| Aggressive | 51 | 27 | 9 | 5 | 0 | 0 | 5 | 3 | **90** |
| *Conservative, short horizon / no loss* | 6 | 3 | 1 | 30 | 10 | 50 | 0 | 0 | **10** |

- **Short horizon / no loss.** A Conservative customer whose scoring record shows the `short_horizon`
  (money needed within 2 years) or `no_loss` limit gets the last row: half cash, 10% shares. 20% in shares
  is too much for money needed within 2 years. The record stores `targets_variant: "capital_preservation"`
  and the limits it was given.
- **Bitcoin** (Growth 2%, Aggressive 3%) is taken out of US equity, so equity plus bitcoin still matches
  portfolios A/B/C. "No crypto", Sharia (no crypto fund is Sharia) and ESG (bitcoin's energy use) each move
  it back into US equity; the record stores which in `crypto_moved_by`.

Why these numbers:

- **The equity totals are anchored to the questionnaire.** Portfolios A/B/C are 20/80, 60/40 and 90/10
  stock-bond blends, so Conservative = A (20), Balanced = B (60), Aggressive = C (90). A customer who
  picked C and lands in Aggressive gets the mix they were shown. Moderately conservative (40) and Growth
  (75) sit halfway between their neighbours.
- **Equity split 60 / 30 / 10** (US / developed ex-US / emerging) in every profile. That is roughly global
  market-cap weight, rounded. Keeping it fixed means the profile changes how much equity you hold,
  not which equity.
- **Non-equity** is about 3:1 core bonds to inflation-linked, plus cash that falls from 15% to 0% as
  the profile rises. Conservative customers include people who need the money in under 2 years (a hard
  limit in scoring), so they get the most cash.
- **Gold is 5%** from Moderately conservative up, as a diversifier. It is 0 for Conservative because
  its 1-year volatility (about 29% in the snapshot) is higher than equities'.
- **Every column only moves one way** as the profile rises (tested in the simulation): equity up; bonds
  and cash down.

**Sleeves left out of v1, with the reason.** Sector equity: concentrated bets. Corporate, high-yield and
EM bonds: core bonds already hold investment-grade credit, and the rest adds risk the profile doesn't
ask for. Separate treasuries: already inside core bonds. Municipal bonds: their only advantage is a US
tax break, which a USD/AED/EUR/GBP customer base mostly can't use. Real estate: REITs are already inside the
equity index funds. Commodities: roll costs, ETNs (DJP) carry issuer credit risk, some issue K-1s (DBC,
GSG). Multi-asset (AOA/AOK/AOM/AOR): these are allocations themselves, so they would put an allocation
inside our allocation; NTSX also uses leverage. Alternatives: ER 0.78–1.40% and hard to explain. Crypto:
see Exclusions. Sukuk is used only as the Sharia fallback.

## Instrument selection

**Eligible** means all of the following:

| Filter | Rule | Why |
|---|---|---|
| Sleeve | `sleeve` matches | |
| Core exposure | `category` in the sleeve's allowed set, and `region` where it matters (table below) | Drops single-country, style, sector and core-plus funds from a "broad" sleeve |
| Cash is cash | Cash sleeve excludes FLOT, FLRN, ICSH, JPST, MINT | They hold corporate credit (floating-rate notes, active ultra-short). Otherwise ICSH (cheapest) would be "cash" |
| Track record | inception ≥ 3 years before universe `as_of` | The 3-year metrics we display are real only for funds with three years of history |
| Minimum size | `fund_net_assets_usd` ≥ $100m | Closure-risk floor. Doesn't bind today (smallest fund is SPRE at $0.21bn) |
| Currency | `currency == "USD"` | All 232 pass; the filter is a guard |
| Crypto | crypto funds only in the bitcoin sleeve, and there only the spot bitcoin ETFs IBIT, FBTC, ARKB, BITB | The universe labels spot bitcoin, futures (BITO), ether (ETHA) and crypto equities (BLOK) the same way. The bitcoin sleeve is **exempt from the 3-year rule**: every spot ETF launched in January 2024; the only older one is GBTC at 1.50% |
| Sharia | `sharia_compliant == true` if the customer chose it | Hard filter |

| Sleeve | Allowed categories | Region |
|---|---|---|
| US equity | Large Blend | us |
| Developed ex-US | Foreign Large Blend | developed_ex_us |
| Emerging | Diversified Emerging Mkts | emerging |
| Core bonds | Intermediate Core Bond | us |
| Inflation-linked | Inflation-Protected Bond, Short-Term Inflation-Protected Bond | — |
| Cash | Ultrashort Bond (minus the credit funds above) | — |
| Gold | Commodities Focused | — |
| *Fallback:* global equity | Foreign Large Blend / Growth / Value | — |
| *Fallback:* sukuk | Global Bond | — |

**Ranking** (lowest first): `expense_ratio_pct`, then `inception_date` (longer record wins), then
`ticker` (so file order can never matter; shuffling the universe is tested).

`fund_net_assets_usd` is **not** a ranking key. Per `field_notes`, Vanguard reports the whole fund across
share classes (VTI shows $2.34tn, VXUS $666bn), so ranking by size would quietly favour Vanguard for a
reason that has nothing to do with the ETF itself. Size is only used as a floor, and every Vanguard fund
clears the floor whichever way its size is counted.

**One instrument per sleeve.** Each sleeve is already a diversified index fund. A second fund with the
same exposure adds cost and confusion, not diversification. A portfolio has 5–7 funds.

Funnel with no exclusions (from the simulation):

```
us_equity               57 -> 22 eligible; ranked: IVV(0.03), SPTM(0.03), VTI(0.03), ITOT(0.03), VV(0.03), SCHB(0.03) …
intl_developed_equity   21 ->  8 eligible; ranked: SPDW(0.03), VEA(0.03), SCHF(0.03), IDEV(0.04), IEFA(0.07), EFAV(0.2) …
em_equity               16 ->  8 eligible; ranked: VWO(0.06), SCHE(0.06), SPEM(0.07), IEMG(0.09), EEMV(0.25), ESGE(0.25) …
aggregate_bonds         10 ->  5 eligible; ranked: AGG(0.03), BND(0.03), SPAB(0.03), SCHZ(0.03), EAGG(0.1)
inflation_linked         5 ->  5 eligible; ranked: SCHP(0.03), STIP(0.03), VTIP(0.03), TIP(0.18), LTPZ(0.2)
cash                    10 ->  4 eligible; ranked: SGOV(0.09), BIL(0.1353), SHV(0.15), USFR(0.15)
gold                     4 ->  4 eligible; ranked: GLDM(0.1), SGOL(0.17), IAU(0.25), GLD(0.4)
global_equity            8 ->  5 eligible; ranked: VEU(0.04), VXUS(0.05), IXUS(0.07), VSGX(0.1), UMMA(0.65)
sukuk                    1 ->  1 eligible; ranked: SPSK(0.5)
```

Many top picks tie at 0.03%, so the inception tie-break decides them: IVV over VTI, SPDW over VEA,
AGG over BND. The result is defensible but arbitrary. See decision 4.

## Exclusions

| Choice | Effect |
|---|---|
| **No crypto** | Growth and Aggressive: the bitcoin slice moves into US equity. Other profiles hold no crypto anyway. Tell the customer: "Your portfolio holds no crypto." |
| **Sharia-compliant only** | Hard filter on `sharia_compliant`. Fallbacks below. |
| **ESG preference** | A *preference*, not a filter. In each sleeve the cheapest eligible ESG-flagged fund wins if one exists; otherwise the normal pick, labelled "no ESG option in this part of the portfolio". **Weights never change** (tested). |
| Sharia + ESG | Sharia is applied first. No fund in the universe is both, so the result is the Sharia portfolio with every line labelled "no ESG option". |

**When a sleeve can't be filled.** This only happens with Sharia today:

| Sleeve | Sharia result | Customer explanation |
|---|---|---|
| Developed ex-US + Emerging | Both → **UMMA** (via global equity fallback) | "There is no Sharia-compliant emerging-markets fund in our range, so your international share is in one global Islamic index fund." |
| Core bonds + inflation-linked | Both → **SPSK** (sukuk fallback) | "Conventional bonds pay interest. Your income share is in sukuk, the Islamic equivalent." |
| Cash | **Held as uninvested cash** (no fund) | "No Sharia-compliant cash fund is available, so this part stays as cash and earns no return." |
| Gold | **Moved to cash** | "Gold funds in our range aren't certified Sharia-compliant, so this part stays as cash." |

These rules come from one principle. Unfillable weight moves within its asset class first, so the
risk level is kept. If it can't, it goes to cash. Weight never moves *up* into equity (tested:
Sharia never raises the equity share).

## Base currency

All 232 instruments are US-listed and priced in USD. v1 **does not change the allocation by currency**.
The universe has no EUR-, GBP- or AED-hedged funds to switch to, and an ad-hoc de-risking factor would
be a number we can't justify.

- Weights and notionals are shown in the customer's base currency (weight × the amount they entered).
  No FX rate is needed, so a submission makes no FX data call.
- **USD:** no note.
- **AED:** "The dirham is pegged to the US dollar, so currency moves have little effect today."
- **EUR / GBP:** "These funds are priced in US dollars. Your returns in EUR/GBP will also rise and fall with
  the exchange rate, which adds risk even to the cash and bond parts." For a Conservative EUR/GBP
  customer, currency swings (roughly 7–10% a year) are bigger than the portfolio's own estimated
  volatility (about 5%). The UI should say so plainly. See decision 6.
- The record stores `base_currency` and the note code shown (`fx_none | fx_pegged | fx_unhedged`).

## Simulated portfolios

5 profiles (+ the short-horizon variant) × 8 exclusion combos, all printed by the script. Sharia + ESG
gives the same portfolio as Sharia. BITB has no 3-year figures, so `dd3y` slightly understates it.
Stats are naive weighted averages from `snapshot.json` (volatility and 3-year drawdown, with no
correlation, so they overstate risk). Use them as a sanity check only.

```
== Portfolios (CASH* = held as cash, no fund; stats are naive weighted averages) ==

-- exclusions: none
  Cons     eq=  20% btc=0%  ER=0.040%  vol~ 5.3%  dd3y~  -6.4%  | AGG 50 · SCHP 15 · SGOV 15 · IVV 12 · SPDW 6 · VWO 2
  ModCons  eq=  40% btc=0%  ER=0.041%  vol~ 9.0%  dd3y~ -10.2%  | AGG 35 · IVV 24 · SPDW 12 · SCHP 10 · SGOV 10 · GLDM 5 · VWO 4
  Bal      eq=  60% btc=0%  ER=0.038%  vol~11.3%  dd3y~ -12.9%  | IVV 36 · AGG 23 · SPDW 18 · SCHP 7 · VWO 6 · GLDM 5 · SGOV 5
  Growth   eq=  73% btc=2%  ER=0.041%  vol~13.7%  dd3y~ -15.6%  | IVV 43 · SPDW 22.5 · AGG 13 · VWO 7.5 · GLDM 5 · SCHP 4 · SGOV 3 · BITB 2
  Aggr     eq=  87% btc=3%  ER=0.041%  vol~15.8%  dd3y~ -17.9%  | IVV 51 · SPDW 27 · VWO 9 · AGG 5 · GLDM 5 · BITB 3
  Cons<2y  eq=  10% btc=0%  ER=0.060%  vol~ 3.0%  dd3y~  -3.5%  | SGOV 50 · AGG 30 · SCHP 10 · IVV 6 · SPDW 3 · VWO 1

-- exclusions: no_crypto
  Cons     eq=  20% btc=0%  ER=0.040%  vol~ 5.3%  dd3y~  -6.4%  | AGG 50 · SCHP 15 · SGOV 15 · IVV 12 · SPDW 6 · VWO 2
  ModCons  eq=  40% btc=0%  ER=0.041%  vol~ 9.0%  dd3y~ -10.2%  | AGG 35 · IVV 24 · SPDW 12 · SCHP 10 · SGOV 10 · GLDM 5 · VWO 4
  Bal      eq=  60% btc=0%  ER=0.038%  vol~11.3%  dd3y~ -12.9%  | IVV 36 · AGG 23 · SPDW 18 · SCHP 7 · VWO 6 · GLDM 5 · SGOV 5
  Growth   eq=  75% btc=0%  ER=0.038%  vol~13.1%  dd3y~ -14.9%  | IVV 45 · SPDW 22.5 · AGG 13 · VWO 7.5 · GLDM 5 · SCHP 4 · SGOV 3
  Aggr     eq=  90% btc=0%  ER=0.036%  vol~14.8%  dd3y~ -16.9%  | IVV 54 · SPDW 27 · VWO 9 · AGG 5 · GLDM 5
  Cons<2y  eq=  10% btc=0%  ER=0.060%  vol~ 3.0%  dd3y~  -3.5%  | SGOV 50 · AGG 30 · SCHP 10 · IVV 6 · SPDW 3 · VWO 1

-- exclusions: esg_preference
  Cons     eq=  20% btc=0%  ER=0.096%  vol~ 5.5%  dd3y~  -6.6%  | EAGG 50 · SCHP 15 · SGOV 15 · ESGV 12 · ESGD 6 · ESGE 2
  ModCons  eq=  40% btc=0%  ER=0.108%  vol~ 9.5%  dd3y~ -10.6%  | EAGG 35 · ESGV 24 · ESGD 12 · SCHP 10 · SGOV 10 · GLDM 5 · ESGE 4
  Bal      eq=  60% btc=0%  ER=0.118%  vol~12.1%  dd3y~ -13.5%  | ESGV 36 · EAGG 23 · ESGD 18 · SCHP 7 · ESGE 6 · GLDM 5 · SGOV 5
  Growth   eq=  75% btc=0%  ER=0.126%  vol~14.0%  dd3y~ -15.7%  | ESGV 45 · ESGD 22.5 · EAGG 13 · ESGE 7.5 · GLDM 5 · SCHP 4 · SGOV 3
  Aggr     eq=  90% btc=0%  ER=0.135%  vol~16.0%  dd3y~ -17.8%  | ESGV 54 · ESGD 27 · ESGE 9 · EAGG 5 · GLDM 5
  Cons<2y  eq=  10% btc=0%  ER=0.092%  vol~ 3.1%  dd3y~  -3.7%  | SGOV 50 · EAGG 30 · SCHP 10 · ESGV 6 · ESGD 3 · ESGE 1

-- exclusions: sharia_only
  Cons     eq=  20% btc=0%  ER=0.437%  vol~ 6.0%  dd3y~  -6.1%  | SPSK 65 · CASH* 15 · HLAL 12 · UMMA 8
  ModCons  eq=  40% btc=0%  ER=0.449%  vol~ 9.2%  dd3y~  -9.6%  | SPSK 45 · HLAL 24 · UMMA 16 · CASH* 15
  Bal      eq=  60% btc=0%  ER=0.486%  vol~12.5%  dd3y~ -13.2%  | HLAL 36 · SPSK 30 · UMMA 24 · CASH* 10
  Growth   eq=  75% btc=0%  ER=0.505%  vol~14.9%  dd3y~ -15.9%  | HLAL 45 · UMMA 30 · SPSK 17 · CASH* 8
  Aggr     eq=  90% btc=0%  ER=0.529%  vol~17.4%  dd3y~ -18.6%  | HLAL 54 · UMMA 36 · CASH* 5 · SPSK 5
  Cons<2y  eq=  10% btc=0%  ER=0.256%  vol~ 3.3%  dd3y~  -3.3%  | CASH* 50 · SPSK 40 · HLAL 6 · UMMA 4

-- exclusions: sharia_only+esg_preference
  Cons     eq=  20% btc=0%  ER=0.437%  vol~ 6.0%  dd3y~  -6.1%  | SPSK 65 · CASH* 15 · HLAL 12 · UMMA 8
  ModCons  eq=  40% btc=0%  ER=0.449%  vol~ 9.2%  dd3y~  -9.6%  | SPSK 45 · HLAL 24 · UMMA 16 · CASH* 15
  Bal      eq=  60% btc=0%  ER=0.486%  vol~12.5%  dd3y~ -13.2%  | HLAL 36 · SPSK 30 · UMMA 24 · CASH* 10
  Growth   eq=  75% btc=0%  ER=0.505%  vol~14.9%  dd3y~ -15.9%  | HLAL 45 · UMMA 30 · SPSK 17 · CASH* 8
  Aggr     eq=  90% btc=0%  ER=0.529%  vol~17.4%  dd3y~ -18.6%  | HLAL 54 · UMMA 36 · CASH* 5 · SPSK 5
  Cons<2y  eq=  10% btc=0%  ER=0.256%  vol~ 3.3%  dd3y~  -3.3%  | CASH* 50 · SPSK 40 · HLAL 6 · UMMA 4

-- exclusions: no_crypto+esg_preference
  Cons     eq=  20% btc=0%  ER=0.096%  vol~ 5.5%  dd3y~  -6.6%  | EAGG 50 · SCHP 15 · SGOV 15 · ESGV 12 · ESGD 6 · ESGE 2
  ModCons  eq=  40% btc=0%  ER=0.108%  vol~ 9.5%  dd3y~ -10.6%  | EAGG 35 · ESGV 24 · ESGD 12 · SCHP 10 · SGOV 10 · GLDM 5 · ESGE 4
  Bal      eq=  60% btc=0%  ER=0.118%  vol~12.1%  dd3y~ -13.5%  | ESGV 36 · EAGG 23 · ESGD 18 · SCHP 7 · ESGE 6 · GLDM 5 · SGOV 5
  Growth   eq=  75% btc=0%  ER=0.126%  vol~14.0%  dd3y~ -15.7%  | ESGV 45 · ESGD 22.5 · EAGG 13 · ESGE 7.5 · GLDM 5 · SCHP 4 · SGOV 3
  Aggr     eq=  90% btc=0%  ER=0.135%  vol~16.0%  dd3y~ -17.8%  | ESGV 54 · ESGD 27 · ESGE 9 · EAGG 5 · GLDM 5
  Cons<2y  eq=  10% btc=0%  ER=0.092%  vol~ 3.1%  dd3y~  -3.7%  | SGOV 50 · EAGG 30 · SCHP 10 · ESGV 6 · ESGD 3 · ESGE 1

-- exclusions: no_crypto+sharia_only
  Cons     eq=  20% btc=0%  ER=0.437%  vol~ 6.0%  dd3y~  -6.1%  | SPSK 65 · CASH* 15 · HLAL 12 · UMMA 8
  ModCons  eq=  40% btc=0%  ER=0.449%  vol~ 9.2%  dd3y~  -9.6%  | SPSK 45 · HLAL 24 · UMMA 16 · CASH* 15
  Bal      eq=  60% btc=0%  ER=0.486%  vol~12.5%  dd3y~ -13.2%  | HLAL 36 · SPSK 30 · UMMA 24 · CASH* 10
  Growth   eq=  75% btc=0%  ER=0.505%  vol~14.9%  dd3y~ -15.9%  | HLAL 45 · UMMA 30 · SPSK 17 · CASH* 8
  Aggr     eq=  90% btc=0%  ER=0.529%  vol~17.4%  dd3y~ -18.6%  | HLAL 54 · UMMA 36 · CASH* 5 · SPSK 5
  Cons<2y  eq=  10% btc=0%  ER=0.256%  vol~ 3.3%  dd3y~  -3.3%  | CASH* 50 · SPSK 40 · HLAL 6 · UMMA 4

-- exclusions: no_crypto+sharia_only+esg_preference
  Cons     eq=  20% btc=0%  ER=0.437%  vol~ 6.0%  dd3y~  -6.1%  | SPSK 65 · CASH* 15 · HLAL 12 · UMMA 8
  ModCons  eq=  40% btc=0%  ER=0.449%  vol~ 9.2%  dd3y~  -9.6%  | SPSK 45 · HLAL 24 · UMMA 16 · CASH* 15
  Bal      eq=  60% btc=0%  ER=0.486%  vol~12.5%  dd3y~ -13.2%  | HLAL 36 · SPSK 30 · UMMA 24 · CASH* 10
  Growth   eq=  75% btc=0%  ER=0.505%  vol~14.9%  dd3y~ -15.9%  | HLAL 45 · UMMA 30 · SPSK 17 · CASH* 8
  Aggr     eq=  90% btc=0%  ER=0.529%  vol~17.4%  dd3y~ -18.6%  | HLAL 54 · UMMA 36 · CASH* 5 · SPSK 5
  Cons<2y  eq=  10% btc=0%  ER=0.256%  vol~ 3.3%  dd3y~  -3.3%  | CASH* 50 · SPSK 40 · HLAL 6 · UMMA 4

== Sleeves that did not fill normally ==
esg_preference                           inflation_linked       SCHP   no_esg_option                  [Cons,ModCons,Bal,Growth,Cons<2y]
esg_preference                           cash                   SGOV   no_esg_option                  [Cons,ModCons,Bal,Growth,Cons<2y]
esg_preference                           gold                   GLDM   no_esg_option                  [ModCons,Bal,Growth,Aggr]
sharia_only                              intl_developed_equity  UMMA   fallback                       [Cons,ModCons,Bal,Growth,Aggr,Cons<2y]
sharia_only                              em_equity              UMMA   fallback                       [Cons,ModCons,Bal,Growth,Aggr,Cons<2y]
sharia_only                              aggregate_bonds        SPSK   fallback                       [Cons,ModCons,Bal,Growth,Aggr,Cons<2y]
sharia_only                              inflation_linked       SPSK   fallback                       [Cons,ModCons,Bal,Growth,Cons<2y]
sharia_only                              cash                   CASH*  uninvested_cash                [Cons,ModCons,Bal,Growth,Cons<2y]
sharia_only                              gold                   CASH*  moved_to_cash,uninvested_cash  [ModCons,Bal,Growth,Aggr]
sharia_only+esg_preference               us_equity              HLAL   no_esg_option                  [Cons,ModCons,Bal,Growth,Aggr,Cons<2y]
sharia_only+esg_preference               intl_developed_equity  UMMA   fallback,no_esg_option         [Cons,ModCons,Bal,Growth,Aggr,Cons<2y]
sharia_only+esg_preference               em_equity              UMMA   fallback,no_esg_option         [Cons,ModCons,Bal,Growth,Aggr,Cons<2y]
sharia_only+esg_preference               aggregate_bonds        SPSK   fallback,no_esg_option         [Cons,ModCons,Bal,Growth,Aggr,Cons<2y]
sharia_only+esg_preference               inflation_linked       SPSK   fallback,no_esg_option         [Cons,ModCons,Bal,Growth,Cons<2y]
sharia_only+esg_preference               cash                   CASH*  uninvested_cash                [Cons,ModCons,Bal,Growth,Cons<2y]
sharia_only+esg_preference               gold                   CASH*  moved_to_cash,uninvested_cash  [ModCons,Bal,Growth,Aggr]
no_crypto+esg_preference                 inflation_linked       SCHP   no_esg_option                  [Cons,ModCons,Bal,Growth,Cons<2y]
no_crypto+esg_preference                 cash                   SGOV   no_esg_option                  [Cons,ModCons,Bal,Growth,Cons<2y]
no_crypto+esg_preference                 gold                   GLDM   no_esg_option                  [ModCons,Bal,Growth,Aggr]
no_crypto+sharia_only                    intl_developed_equity  UMMA   fallback                       [Cons,ModCons,Bal,Growth,Aggr,Cons<2y]
no_crypto+sharia_only                    em_equity              UMMA   fallback                       [Cons,ModCons,Bal,Growth,Aggr,Cons<2y]
no_crypto+sharia_only                    aggregate_bonds        SPSK   fallback                       [Cons,ModCons,Bal,Growth,Aggr,Cons<2y]
no_crypto+sharia_only                    inflation_linked       SPSK   fallback                       [Cons,ModCons,Bal,Growth,Cons<2y]
no_crypto+sharia_only                    cash                   CASH*  uninvested_cash                [Cons,ModCons,Bal,Growth,Cons<2y]
no_crypto+sharia_only                    gold                   CASH*  moved_to_cash,uninvested_cash  [ModCons,Bal,Growth,Aggr]
no_crypto+sharia_only+esg_preference     us_equity              HLAL   no_esg_option                  [Cons,ModCons,Bal,Growth,Aggr,Cons<2y]
no_crypto+sharia_only+esg_preference     intl_developed_equity  UMMA   fallback,no_esg_option         [Cons,ModCons,Bal,Growth,Aggr,Cons<2y]
no_crypto+sharia_only+esg_preference     em_equity              UMMA   fallback,no_esg_option         [Cons,ModCons,Bal,Growth,Aggr,Cons<2y]
no_crypto+sharia_only+esg_preference     aggregate_bonds        SPSK   fallback,no_esg_option         [Cons,ModCons,Bal,Growth,Aggr,Cons<2y]
no_crypto+sharia_only+esg_preference     inflation_linked       SPSK   fallback,no_esg_option         [Cons,ModCons,Bal,Growth,Cons<2y]
no_crypto+sharia_only+esg_preference     cash                   CASH*  uninvested_cash                [Cons,ModCons,Bal,Growth,Cons<2y]
no_crypto+sharia_only+esg_preference     gold                   CASH*  moved_to_cash,uninvested_cash  [ModCons,Bal,Growth,Aggr]
```

What this shows:

- **ESG costs about 2.5–3.5× the fees** (0.04% → 0.10–0.14%). Small in absolute terms, but worth showing.
- **Sharia costs about 11–15× the fees** (0.44–0.53%). It also concentrates: **SPSK is 65% of a
  Conservative Sharia portfolio**, a $0.66bn fund with a 0.50% ER and the only sukuk fund in the universe.
  See decision 3.
- The volatility and drawdown estimates rise steadily with the profile. The brief's 20/80 and 90/10
  anchors show −19% and −32% worst falls over 10 years. Our 3-year snapshot figures are smaller because
  2023–26 was a calmer window. The two aren't comparable and shouldn't be shown side by side.

## Versioning and what is stored

The recommendation is part of the one immutable assessment record, next to `scoring.to_record()`:

```jsonc
"recommendation": {
  "version": "recommendation_v1",
  "scoring_version": "scoring_v1",           // the profile it was built from
  "profile": "balanced",
  "inputs": { "exclusions": ["esg_preference"], "base_currency": "GBP",
              "initial_amount": 50000, "monthly_contribution": 500 },
  "universe": { "as_of": "2026-09-16", "sha256": "c4fcae6f…" },
  "targets": { "us_equity": 36, "intl_developed_equity": 18, … },   // the table row used
  "lines": [
    { "sleeve": "us_equity", "weight": 36, "ticker": "ESGV", "filled_from": "us_equity",
      "notes": [], "eligible_count": 22, "initial_amount": 18000.0, "monthly_amount": 180.0,
      "instrument": { "name": "…", "expense_ratio_pct": 0.09, "inception_date": "…", "esg": true, … } },
    { "sleeve": "cash", "weight": 5, "ticker": "SGOV", "notes": ["no_esg_option"], … }
  ],
  "fx_note": "fx_unhedged",
  "market_data": null   // always null in the record: prices are fetched when the result is opened
}
```

- The **universe hash** pins the exact file. Copying the chosen instruments' attributes into the record means
  the record explains itself even after the universe file is replaced.
- **Market data is not stored.** The record keeps the scores and limits (in the scoring record next to
  it), the target allocation, each line's fund and weight, the chosen funds' attributes, the universe hash
  and the scorer and recommender versions. Prices and the 1y/3y return, volatility and drawdown are fetched
  each time the result is opened: live from yfinance where possible, `snapshot.json` otherwise. The page
  labels their source and date, so figures shown are as of viewing time, not as of submission. They never
  change the profile, weights or funds.
- Note codes drive the customer copy: `fallback` (see `filled_from`), `moved_to_cash`,
  `uninvested_cash` (no fund, held as plain cash; e.g. Sharia gold is `moved_to_cash` + `uninvested_cash`),
  `no_esg_option`. If an LLM writes any copy, it can only rephrase these
  codes; it doesn't decide anything.
- Re-running v1 on the same universe file gives the same output. A **different** output means the
  universe file changed (the hash shows it) or the code changed without a version bump (a bug).

## Universe findings (brief Q5)

How each finding is handled in v1 is in brackets.

1. **Cash sleeve isn't all cash.** FLOT, FLRN (floating-rate *corporate* notes), ICSH, JPST, MINT (active
   ultra-short credit) and NEAR (category "Short-Term Bond") are in `cash`. Ranking by fee alone would
   make ICSH "cash". *[Excluded from cash by name; only T-bill/Treasury funds are eligible: SGOV, BIL, SHV, USFR.]*
2. **No Sharia cash, gold, inflation-linked, developed-only or EM fund.** Sharia covers 7 tickers in
   total: HLAL, SPUS, UMMA, SPWO, SPTE, SPRE, SPSK. SPWO and SPTE are under 3 years old. *[Fallbacks
   and cash, as above.]*
3. **Gold is never flagged Sharia** (GLD, GLDM, IAU, SGOL), though physically backed gold is often treated
   as permissible. *[We follow the flag. We don't override source data.]*
4. **One sukuk fund** (SPSK, $0.66bn, 0.50%). It carries the whole fixed-income share for Sharia customers.
   *[Decision 3.]*
5. **Labels don't match the data.** SPRE "S&P Global REIT Sharia" and SPTE "Global Technology" are tagged
   region `us`. UMMA is region `global` but category "Foreign Large Growth" (ex-US). IEF (7–10 year
   Treasuries) is category "Long Government". SCHY (international dividend, region `global_ex_us`) sits
   in the developed-markets sleeve. *[Filters key on category+region, so SPRE/SPTE/SCHY never win. UMMA
   is used only as the ex-US fallback, consistent with its category.]*
6. **3-year metrics for funds under 3 years old.** The snapshot reports `return_3y_annualised_pct` for
   IBIT, FBTC, ARKB, BITB, SPWO, SPTE (all launched 2023-11 or later). ETHA has null 3-year return but a
   "3y" drawdown. SPRE's 1-year and 3-year returns are identical (6.40), which looks like a data error.
   *[Track-record filter of ≥ 3 years keeps all of these out.]*
7. **Share-class AUM** (VTI $2.34tn, VXUS $666bn, BND $399bn are whole-fund figures). *[Not used for ranking.]*
8. **Distribution yield isn't comparable.** BITO 38.16% (futures roll distributions), KWEB 8.01%, TIPS
   5–7% (inflation accrual). *[Yield isn't used for selection. Don't show it as "income" without a caveat.]*
9. **Suspicious near-duplicate fund sizes:** GOVT $41.822bn vs IEF $41.824bn; SCHP $16.081bn vs STIP
   $16.079bn. *[Not used for ranking, and above the floor either way. Worth asking Asset Management.]*
10. **Odd names:** several Vanguard funds are named "Vanguard Morningstar …" (VTI, VB, VO, VTV, VUG,
    VV…). These may be index renames; we display the name as given.
11. **Everything is US-domiciled.** In practice, EU and UK retail investors generally can't buy US ETFs
    (no PRIIPs KID), and non-US investors face US dividend withholding and possibly US estate tax.
    *[Out of scope for an exercise; noted in the disclaimer.]*
12. **Small/expensive corners:** GBTC 1.50%, BTAL 1.40%, DBC is a K-1 commodity pool, DJP is an ETN
    (issuer credit risk), NTSX is levered 90/60. *[All in sleeves v1 doesn't use.]*

## Tests (`api/tests/test_recommendation.py`)

- **Golden portfolios** for all 5 profiles × 8 exclusion combos (the tables above).
- **Over every profile × combo:**
  - weights sum to 100 (in every base currency), and amounts follow the weights;
  - no held fund breaks an exclusion;
  - equity + bitcoin share never falls as the profile rises, and matches 20/40/60/75/90;
  - ESG never changes sleeve weights (beyond dropping bitcoin);
  - Sharia never raises the equity + bitcoin share;
  - "no crypto", Sharia and ESG each move bitcoin into US equity;
  - the output is deterministic, and the record round-trips through JSON unchanged.
- **Universe order:** 5 shuffled copies of the universe give identical records.
- **Fallback paths:** a universe with sleeves emptied exercises each one:
  - global equity;
  - sukuk;
  - moved to the cash fund (for each sleeve, including Aggressive, whose cash target is 0);
  - plain uninvested cash.
- **Each eligibility filter and tie-break**, using synthetic funds: credit funds in the cash sleeve, the
  3-year boundary day, the size floor, size never used for ranking, a stray crypto flag, wrong
  category/region/currency, and fee → age → ticker.
- **Short horizon / no loss:** the cash-heavy row applies only to Conservative with those limits.
- **Bitcoin sleeve:** fee rule picks BITB; futures, ether, crypto equities and GBTC never qualify; the
  3-year exemption; no spot ETF falls back to US equity, never cash.
- **Input validation**, and the universe is loaded and hashed once.

## Decisions (walked through with the owner 2026-12-04)

1. **Target table** above: equity + bitcoin 20/40/60/75/90, 60/30/10 regional split, gold 5% from
   Moderately conservative up, cash 15 → 0. **Plus** the cash-heavy row for Conservative customers capped
   by the short-horizon or no-loss limit.
2. **Bitcoin 2% (Growth) / 3% (Aggressive)**, taken from US equity. Spot bitcoin ETFs only, ranked by the
   normal rule (BITB, 0.20%), exempt from the 3-year rule. Removed by "no crypto", Sharia or ESG.
3. **SPSK concentration is disclosed, not capped** (65% of a Conservative Sharia portfolio). The README flags
   the universe gap.
4. **Tie-breaks fee → oldest → ticker** stand: IVV over VTI, SPDW over VEA, AGG over BND.
5. **ESG is a preference, not a filter**, and an ESG customer gets no bitcoin.
6. **Currency:** no allocation change for EUR/GBP, only disclosure, shown prominently to Conservative and
   Moderately conservative EUR/GBP customers. The README flags that there are no hedged funds.
7. **Sharia cash and gold are held as plain uninvested cash**, explained. The README flags both gaps.
