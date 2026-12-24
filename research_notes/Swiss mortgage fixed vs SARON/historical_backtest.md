# Historical backtest: Swiss fixed-rate mortgages (2/5/10y rolled) vs money-market mortgage (3M CHF LIBOR → SARON), 1989–2026

All numbers in this file come from scripts run on SNB data downloaded on 2026-12-18. Nothing was hand-entered. File locations:

- Scripts: `/private/tmp/claude-501/s/940418170562/scratchpad/scripts/load.py` (parses the SNB cubes), `/private/tmp/claude-501/s/940418170562/scratchpad/scripts/backtest.py` (backtest; arguments are `margin tag mmsource spreadcal`), `/private/tmp/claude-501/s/940418170562/scratchpad/scripts/scenarios.py` (named start dates and CHF 800k figures), `/private/tmp/claude-501/s/940418170562/scratchpad/scripts/charts.py` (SVG charts; matplotlib is not installed, so the SVG is written by hand)
- Raw data: `/private/tmp/claude-501/s/940418170562/scratchpad/data/` (`zikrepro.csv`, `zimoma.csv`, `rendoblim.csv`, plus the dimension JSON files)
- Outputs: `/private/tmp/claude-501/s/940418170562/scratchpad/out/`
  - `monthly_raw.csv`: SNB series merged by month
  - `monthly_model_<tag>.csv`: the rate paths used in each run
  - `backtest_<tag>_H{5,10,15}.csv`: average rate of every strategy for every monthly start date
  - `summary_<tag>.csv`: win rates, means and worst cases
  - `scenarios_base.csv`: named start dates
  - `chart_rates.svg`, `chart_h5_diff.svg`, `chart_h10_diff.svg`
  - Run tags: `base` (margin 1.0), `m08`, `m12`, `m15` (margins 0.8, 1.2, 1.5), `snbmm` (actual SNB money-market mortgage rates where they exist), `spreadall` (alternative calibration of the fixed-rate proxy)
- To reproduce: `cd /private/tmp/claude-501/s/940418170562/scratchpad/scripts && python3 -I backtest.py 1.0 base model posrate && python3 -I scenarios.py && python3 -I charts.py`

## Data sources and coverage (what was downloaded, what was proxied)

### Takeaway
The SNB data portal has everything except fixed-rate mortgage rates before December 2007. It has fixed 2/5/10y mortgage rates on new business from 2007-12 to 2026-10, the variable mortgage rate from 1976, 3M CHF LIBOR from 1989 to 2021-12, SARON from 1999 to 2026-11, and the actual average rates on LIBOR- and SARON-linked mortgages. For fixed rates before 2007-12 I used a proxy: the Confederation bond yield of the same maturity plus a spread calibrated on the SNB data. The proxy tracks the actual series to within about 0.1–0.2 pp when rates are positive.

### Cited Findings
- SNB cube `zikrepro` (interest rates on new business by product, monthly, published 2026-12-01) has these series. Mean values (D0=`M`) were used.
  - Fixed-rate mortgages, maturities 1–15y: 2007-12 to 2026-10, 227 months. Codes `20` = 2y, `50` = 5y, `10` = 10y.
  - Variable mortgages (`MV`): 1976-07 to 2026-10.
  - LIBOR-linked mortgages (3y term, 3M LIBOR, code `31`): 2007-12 to 2021-06.
  - SARON-linked mortgages (`SARJ03`, `SARJ05`, `SARJOBD`): 2021-01 to 2026-10.
  - Source: [SNB data portal API, cube zikrepro](https://data.snb.ch/api/cube/zikrepro/data/csv/en); dimensions at [zikrepro dimensions](https://data.snb.ch/api/cube/zikrepro/dimensions/en).
- SNB cube `zimoma` (money-market rates, monthly averages): 3M CHF LIBOR (`3M0`) from 1989-01 to 2021-12; SARON from 1999-06 to 2026-11 — [SNB cube zimoma](https://data.snb.ch/api/cube/zimoma/data/csv/en).
- SNB cube `rendoblim` (Confederation bond spot yields, 1–30y, monthly): 1988-01 to 2025-07. The cube was last published 2025-09 — [SNB cube rendoblim](https://data.snb.ch/api/cube/rendoblim/data/csv/en).
- There is no `zikreproa` cube (HTTP 404). I found no SNB cube with fixed-rate mortgage rates before 2007-12. CHF swap rates were not found on the SNB portal, so they were not used.
- Recent levels from the SNB data, for context:
  - SARON has been slightly negative since mid-2025, about −0.03 to −0.08% (2025-06 to 2026-11).
  - The SNB average rate on unlimited-term SARON mortgages was 1.13–1.21% over 2025-08 to 2026-10.
  - The SNB average 10y fixed rate was 2.09% in 2026-10; the 5y was 1.91% and the 2y 1.67% — [SNB zikrepro](https://data.snb.ch/api/cube/zikrepro/data/csv/en), [SNB zimoma](https://data.snb.ch/api/cube/zimoma/data/csv/en).

### Inferences
- How the pre-2007-12 fixed-rate proxy was built: Fk = Confederation k-year yield + median(SNB Fk − yield). The median was taken over 2008-01..2014-12 and 2022-01..2025-07, the positive-rate periods. The spreads came out at 2y +1.34, 5y +1.42 and 10y +1.52 pp.
- How well the proxy matches the actual SNB series:
  - Mean absolute error: 2008–14 is 0.15 / 0.09 / 0.12 pp (2y/5y/10y); 2022–25 is about 0.2 pp.
  - In the negative-rate years 2015–21 the proxy is 0.3–0.5 pp too low. Mortgage rates did not follow bond yields below zero.
  - At the splice (2007-11 → 2007-12) the series join without a visible jump: proxy F5 3.96% → actual 3.99%.
  - All pre-2008 results therefore depend on a model of fixed rates and are not observed rates.
- With the alternative calibration (`spreadall`, spreads taken over 2008–2025: 1.59 / 1.54 / 1.64), fixed rates before 2008 come out higher, which favours SARON/LIBOR slightly more. I report the more conservative `posrate` calibration as the base case.

### Gaps
- I found no published series of observed Swiss fixed-rate mortgage rates for 1989–2007. The proxy fills this gap.
- I did not get CHF swap rates (no free source found in the SNB portal; FRED was not needed because the SNB has 3M LIBOR). Swaps would make a better proxy for bank funding than Confederation yields.
- SARON compounded 3M from SIX was not downloaded. I used the SNB monthly average of overnight SARON instead; see the assumptions section.

## Modelling assumptions (margins, floors, frictions)

### Takeaway
The money-market mortgage is modelled as max(index, 0) + 1.00 pp. The index is 3M CHF LIBOR until 2021-12 and SARON from 2022-01. The 1.00 pp margin and the 0% floor are both what the SNB transaction data show. Fixed rates are the SNB averages on new business. The comparison is like for like: both sides are average market rates, not best-negotiated rates.

### Cited Findings
- The 0% floor is visible in SNB data on LIBOR mortgages. In 2015–2020, 3M LIBOR averaged −0.71 to −0.78%.
  - The average LIBOR-mortgage rate minus max(LIBOR, 0) stayed at 1.0–1.16 pp.
  - Measured against the raw LIBOR, the spread would have jumped to 1.7–1.9 pp.
  - So banks charged a floored index plus a roughly 1.0–1.1 pp margin. (Computed from [SNB zikrepro](https://data.snb.ch/api/cube/zikrepro/data/csv/en) and [zimoma](https://data.snb.ch/api/cube/zimoma/data/csv/en).)
- SARON mortgage margins observed in SNB data: the unlimited-term SARON mortgage minus max(SARON, 0) averaged 1.05 (2021), 0.96 (2022), 0.98 (2023), 1.10 (2024), 1.14 (2025) and 1.17 (2026) pp. The 3y-term SARON product was about 0.9–1.1 pp (same SNB data).
- ZKB states that the SARON rate is at least 0% plus the individual margin. Swiss Life states a 0% floor on negative compounded SARON. Comparis says that with negative SARON banks charge at least the agreed margin — [ZKB Rollover-Hypothek](https://www.zkb.ch/de/private/hypotheken-immobilien/hypotheken-zinsen/rollover-hypothek.html), [Swiss Life factsheet](https://Swisslife.ch/content/dam/ch/dokumente/de/private/produkte_p/factsheet_saron_hypothek_de.pdf), [Comparis glossary](https://www.comparis.ch/hypotheken/info/glossar/saron-hypothek) (via search summary).
- VZ says the SARON margin is "in der Regel um die 1 Prozent" (usually around 1%) and that most banks apply a 0% base when SARON is negative (31 Jul 2025) — [VZ: Festhypothek oder Saron](https://www.vermoegenszentrum.ch/wissen/festhypothek-oder-saron).
- The broker Resolve gives an average SARON margin of 0.90% (Q3 2025). The same source quotes 10y fixed at 1.5–1.7% — [Blick, 20.10.2025](https://www.blick.ch/wirtschaft/null-zinsen-sei-dank-so-viel-sparen-hausbesitzer-heute-mit-einer-saron-hypothek-id21341846.html). In Nov 2025, Resolve quoted SARON offers at 0.9–1.2% all-in — [Blick/cash, 28.11.2025](https://www.blick.ch/wirtschaft/zehntausende-franken-zu-viel-bezahlt-so-haben-sich-viele-hausbesitzer-bei-der-hypothek-verrannt-id21467443.html).

### Inferences: the full list of assumptions
1. **Money-market rate.** In month m the rate is max(I_m, 0) + margin. I_m is the monthly average 3M CHF LIBOR through 2021-12 and the monthly average SARON overnight from 2022-01.
   - Real LIBOR mortgages reset quarterly to the fixing at the start of the period. Real SARON mortgages pay compounded SARON in arrears with the floor applied per period.
   - Using monthly averages ignores these timing details. Over 5–15-year averages the effect is negligible.
   - The splice from LIBOR to SARON assumes no switching cost. The official LIBOR→SARON spread adjustment (about 0.0031% for 3M) is ignored.
2. **Margin.** The base case is 1.00 pp. This is in line with SNB data (1.0–1.16), VZ (~1%) and Resolve (0.9%). Sensitivities: 0.8, 1.2 and 1.5 pp.
   - The `snbmm` variant uses the actual SNB LIBOR-mortgage series (2007-12..2021-06) and the SARON 3y-term series (2022-01+). It uses the model elsewhere.
3. **Fixed rates.** The rate is locked at the SNB average in the start month and held for the full term. At maturity it is rolled at that month's SNB average for the same term.
   - There is no forward premium for locking early, no rate shopping, and no switching fees.
   - When the horizon is not a multiple of the term, the last lock is used only until the horizon ends. Example: a 10y fixed in a 15-year horizon means 10y, then a new 10y lock of which 5 years are counted.
4. **Before 2007-12** fixed rates use the proxy described in the data section.
5. **Pre-1999 periods are hypothetical.** LIBOR mortgages were not widely sold in Switzerland until around 1999; the old administered variable mortgage (`MV`) was the floating product. `MV` is reported for reference in the backtest CSVs.
6. **Loan.** Constant CHF 800,000, interest only. There is no amortisation of the second tranche, no tax deduction of interest, no imputed rental value, no early-repayment penalties, and no discounting. The CHF figures are total nominal interest.
7. **Strategies.**
   - MM: 100% money-market.
   - F2, F5, F10: 100% fixed at that term, rolled.
   - MIX_MM_F10: 50% MM and 50% F10. MIX_MM_F5: 50% MM and 50% F5.
   - LADDER: 1/3 each in F2, F5 and F10, each rolled at its own maturity.
8. **Sample.** Every month from 1989-01 is a start date, up to the last month for which the full horizon ends by 2026-10. Overlapping windows mean the number of truly independent outcomes is small: about 7 non-overlapping 5-year windows and about 3 ten-year windows. Read the win rates with that in mind.

### Gaps
- Individual offers vary widely. Best-in-market fixed rates are often 0.2–0.5 pp below the SNB average, and SARON margins vary too. The averages are a fair like-for-like comparison but do not show what a skilled negotiator would pay.
- Early-exit penalties and the option value of switching (for example from SARON to fixed when rates rise) are not modelled.

## Backtest results: win rates, mean/median savings, worst cases (5, 10, 15-year horizons)

### Takeaway
Base case (margin 1.0 pp):
- **Win rates.** The rolling money-market mortgage was cheaper than a 5y or 10y fixed in 87–100% of start months. Against a 2y fixed it won 93–100% of the time.
- **Size of the advantage.** The mean saving grows with the fixed term: about +0.5–0.6 pp a year against 2y fixed, about +1.1–1.3 pp against 5y and about +1.7–2.3 pp against 10y. On CHF 800k over 10 years that is about CHF 44k, 98k and 187k.
- **When it lost.** The money-market mortgage lost clearly only for starts in 1989–1990 (inverted curve, LIBOR at 8–10%) and in 2018-10..2021-11 (rates locked at record lows just before the 2022 hikes).
- **Margin sensitivity.** Most of the advantage over 5y and 10y fixed holds up to a 1.5 pp margin. The advantage over 2y fixed mostly disappears at a 1.2–1.5 pp margin.

### Results table — base case (margin 1.0 pp; proxy fixed rates before 2007-12)
Saving = average fixed (or mixed) rate minus average MM rate over the horizon, in pp per year. Positive means MM was cheaper. "CHF 800k" = mean saving × 800k × horizon years, rounded. Source: `/private/tmp/claude-501/s/940418170562/scratchpad/out/summary_base.csv`.

| Horizon | Start dates | MM vs | MM win-rate | Mean saving pp | Median pp | Worst for MM pp (start) | Best for MM pp | Mean CHF (800k) |
|---|---|---|---|---|---|---|---|---|
| 5y | 1989-01..2021-11 (n=395) | F2 | 93% | +0.50 | +0.42 | −1.28 (1989-03) | +2.11 | 20k |
| 5y | | F5 | 87% | +1.12 | +0.98 | −2.37 (1989-01) | +3.78 | 45k |
| 5y | | F10 | 89% | +1.65 | +1.75 | −2.40 (1989-01) | +4.10 | 66k |
| 5y | | 50% MM/50% F10 | 89% | +0.82 | +0.88 | −1.20 (1989-01) | +2.05 | 33k |
| 5y | | 50% MM/50% F5 | 87% | +0.56 | +0.49 | −1.18 (1989-01) | +1.89 | 22k |
| 5y | | Ladder F2/F5/F10 | 88% | +1.09 | +1.04 | −2.00 (1989-01) | +3.23 | 43k |
| 10y | 1989-01..2016-11 (n=335) | F2 | 98% | +0.55 | +0.50 | −0.07 (2014-02) | +1.61 | 44k |
| 10y | | F5 | 91% | +1.23 | +1.30 | −0.28 (1989-01) | +2.99 | 98k |
| 10y | | F10 | 100% | +2.34 | +2.47 | +0.08 (1989-01) | +4.54 | 187k |
| 10y | | 50% MM/50% F10 | 100% | +1.17 | +1.23 | +0.04 (1989-01) | +2.27 | 94k |
| 10y | | 50% MM/50% F5 | 91% | +0.62 | +0.65 | −0.14 (1989-01) | +1.49 | 49k |
| 10y | | Ladder | 100% | +1.37 | +1.43 | −0.02 (1989-01) | +2.83 | 110k |
| 15y | 1989-01..2011-11 (n=275) | F2 | 100% | +0.57 | +0.56 | +0.06 (2010-02) | +1.44 | 68k |
| 15y | | F5 | 100% | +1.30 | +1.33 | −0.03 (1989-01) | +2.22 | 156k |
| 15y | | F10 | 100% | +2.27 | +2.31 | +0.49 (1989-01) | +3.95 | 272k |
| 15y | | 50% MM/50% F10 | 100% | +1.13 | +1.16 | +0.24 (1989-01) | +1.98 | 136k |
| 15y | | 50% MM/50% F5 | 100% | +0.65 | +0.67 | −0.02 (1989-01) | +1.11 | 78k |
| 15y | | Ladder | 100% | +1.38 | +1.38 | +0.25 (1989-01) | +2.54 | 165k |

**SNB-observed fixed rates only (start ≥ 2007-12, no proxy):**

| Horizon | Start dates | vs F2 win / mean | vs F5 win / mean | vs F10 win / mean | vs 50/50 MM-F10 win / mean | Worst for MM vs F5 |
|---|---|---|---|---|---|---|
| 5y | 2007-12..2021-11 (n=168) | 92% / +0.21 | 77% / +0.56 | 82% / +1.10 | 82% / +0.55 | −0.55 pp (2021-08) |
| 10y | 2007-12..2016-11 (n=108) | 93% / +0.19 | 74% / +0.53 | 100% / +1.58 | 100% / +0.79 | −0.18 pp (2016-08) |
| 15y | 2007-12..2011-11 (n=48) | 100% / +0.23 | 100% / +0.59 | 100% / +1.59 | 100% / +0.79 | +0.14 pp (2011-11) |

**Average annual rate paid, mean over all start dates (base):**

| Horizon | MM | F2 | F5 | F10 | 50/50 MM-F10 | 50/50 MM-F5 | Ladder | Old variable (MV) |
|---|---|---|---|---|---|---|---|---|
| 5y | 2.50 | 3.00 | 3.62 | 4.15 | 3.33 | 3.06 | 3.59 | 3.64 |
| 10y | 2.29 | 2.83 | 3.52 | 4.63 | 3.46 | 2.90 | 3.66 | 3.49 |
| 15y | 2.23 | 2.80 | 3.52 | 4.49 | 3.36 | 2.87 | 3.60 | 3.41 |

How often each pure strategy was the cheapest: over 5y, MM 87%, F5 11%, F10 2%. Over 10y, MM 89%, F5 9%, F2 2%. Over 15y, MM 100%.

**Start months in which MM cost more (base):**
- 5y horizon: vs F2 in 1989-01..1990-01 and 2019-05..2020-07. vs F5 in 1989-01..1990-01 and 2018-10..2021-11. vs F10 and vs 50/50 MM-F10 in 1989-01..1990-01 and 2019-05..2021-11.
- 10y horizon: vs F2 in 2013-10..2014-05. vs F5 in 1989-01 and 2014-08..2016-11. Never vs F10 or vs 50/50 MM-F10.

### Sensitivity (win rate / mean saving pp, all start dates)

| Variant | 5y vs F2 | 5y vs F5 | 5y vs F10 | 10y vs F2 | 10y vs F5 | 10y vs F10 | 15y vs F5 | 15y vs F10 |
|---|---|---|---|---|---|---|---|---|
| Margin 0.8 | 95% / +0.70 | 88% / +1.32 | 90% / +1.85 | 100% / +0.75 | 100% / +1.43 | 100% / +2.54 | 100% / +1.50 | 100% / +2.47 |
| **Margin 1.0 (base)** | 93% / +0.50 | 87% / +1.12 | 89% / +1.65 | 98% / +0.55 | 91% / +1.23 | 100% / +2.34 | 100% / +1.30 | 100% / +2.27 |
| Margin 1.2 | 70% / +0.30 | 82% / +0.92 | 88% / +1.45 | 78% / +0.35 | 89% / +1.03 | 100% / +2.14 | 98% / +1.10 | 100% / +2.07 |
| Margin 1.5 | 44% / −0.00 | 69% / +0.62 | 86% / +1.15 | 50% / +0.05 | 81% / +0.73 | 96% / +1.84 | 89% / +0.80 | 100% / +1.77 |
| Actual SNB MM-mortgage rates where available | 93% / +0.47 | 87% / +1.09 | 89% / +1.62 | 96% / +0.51 | 91% / +1.20 | 100% / +2.30 | 100% / +1.26 | 100% / +2.23 |
| Proxy spread calibrated on 2008–25 | 93% / +0.62 | 87% / +1.19 | 89% / +1.71 | 98% / +0.68 | 91% / +1.30 | 100% / +2.42 | 100% / +1.37 | 100% / +2.35 |

### Inferences
- **Term premium.** The fixed-rate penalty rises steadily with the fixed term. This matches a term premium (plus bank hedging and option costs) that borrowers paid on average.
- **Effect of the 1989–2021 rate path.** Rates fell over most of 1989–2021, and that drove much of the result. A sample dominated by falling rates flatters floating-rate borrowing, so the win rates are not a forecast.
- **Rolling 2y fixed.** Rolling 2y fixed is close to MM: about 0.2 pp a year apart on SNB-only data. It loses to MM mainly by the margin difference.
- **Hedging value of mixes.** The 50/50 MM-F10 mix halves the worst case relative to 100% MM. Its worst 5-year shortfall is −1.20 pp against −2.40 pp for pure MM (both for the 1989 start). Over 10–15 years it was still never worse than MM.
- **The real risk window.** The main risk for MM in the data is 5-year windows that start at a rate peak or with an inverted curve (1989–90). The other risk window is when fixed rates near 1% could be locked just before a hiking cycle (2019–2021). Over 10+ years, no start date since 1989 made MM more expensive than a 10y fixed.

### Gaps
- The sample has no prolonged 1970s-style rising-rate decade. The results say nothing about such a regime.
- The win rates come from overlapping windows and are not independent observations.

## Specific scenarios (CHF 800,000 mortgage, total nominal interest)

### Takeaway
- **2008 start.** A borrower who took 10y fixed in January 2008 (4.17%) paid about CHF 334k over 10 years. SARON/LIBOR would have cost about CHF 106k, a difference of about CHF 228k.
- **2015 start.** Over 2015–2024, MM (CHF 103k) beat 10y fixed (134k) but lost slightly to rolled 5y fixed (93k), because the 5y roll in 2020 locked about 1.1%.
- **2021 start.** Borrowers who fixed for 5–10y in 2021 at 1.07–1.27% won. MM cost about CHF 64–66k over 5 years against CHF 42–51k fixed.
- **2022 start.** For starts from mid-2022 onward, MM again beat every fixed strategy to Oct 2026, because SARON went back to zero in 2025.

### Cited Findings (computed: `/private/tmp/claude-501/s/940418170562/scratchpad/out/scenarios_base.csv`, base case; rates from [SNB zikrepro](https://data.snb.ch/api/cube/zikrepro/data/csv/en), [SNB zimoma](https://data.snb.ch/api/cube/zimoma/data/csv/en))

| Start | Horizon | Rate at start MM / F2 / F5 / F10 | Avg % MM / F2 / F5 / F10 | Total interest CHF (800k): MM | F2 | F5 | F10 | 50/50 MM-F10 | Ladder |
|---|---|---|---|---|---|---|---|---|---|
| 1989-01* | 5y | 6.88 / 6.48 / 6.07 / 6.04 | 8.44 / 7.20 / 6.07 / 6.04 | 338k | 288k | 243k | 241k | 290k | 257k |
| 1989-01* | 10y | | 5.96 / 6.11 / 5.67 / 6.04 | 476k | 489k | 454k | 483k | 480k | 475k |
| 1990-06* | 10y | 10.00 / 8.33 / 7.67 / 7.67 | 5.09 / 6.13 / 6.74 / 7.67 | 408k | 490k | 539k | 613k | 510k | 547k |
| 1999-06* | 10y | 2.22 / 3.27 / 3.82 / 4.46 | 2.65 / 3.24 / 3.80 / 4.46 | 212k | 259k | 304k | 357k | 284k | 307k |
| 2007-06* | 10y | 3.70 / 4.25 / 4.42 / 4.71 | 1.49 / 2.02 / 2.95 / 4.71 | 119k | 161k | 236k | 377k | 248k | 258k |
| 2008-01 | 5y | 3.65 / 3.47 / 3.72 / 4.17 | 1.64 / 2.33 / 3.72 / 4.17 | 66k | 93k | 149k | 167k | 116k | 136k |
| 2008-01 | 10y | | 1.32 / 1.77 / 2.70 / 4.17 | 106k | 142k | 216k | 334k | 220k | 231k |
| 2008-01 | 15y | | 1.23 / 1.53 / 2.24 / 3.37 | 148k | 184k | 269k | 404k | 276k | 286k |
| 2012-01 | 10y | 1.07 / 1.25 / 1.57 / 2.28 | 1.01 / 1.16 / 1.40 / 2.28 | 81k | 92k | 112k | 182k | 132k | 129k |
| 2015-01 | 5y | 1.00 / 1.14 / 1.24 / 1.67 | 1.00 / 1.11 / 1.24 / 1.67 | 40k | 44k | 50k | 67k | 54k | 54k |
| 2015-01 | 10y | | 1.29 / 1.37 / 1.16 / 1.67 | 103k | 110k | 93k | 134k | 118k | 112k |
| 2019-01 | 5y | 1.00 / 1.07 / 1.16 / 1.58 | 1.34 / 1.34 / 1.16 / 1.58 | 54k | 54k | 46k | 63k | 58k | 54k |
| 2019-01 | to 2026-10 (7.8y) | | 1.39 / 1.52 / 1.56 / 1.58 | 87k | 95k | 98k | 99k | 93k | 97k |
| 2021-01 | 5y | 1.00 / 1.01 / 1.07 / 1.25 | 1.61 / 1.71 / 1.07 / 1.25 | 64k | 68k | 43k | 50k | 57k | 54k |
| 2021-08 | 5y | 1.00 / 1.00 / 1.06 / 1.27 | 1.61 / 1.82 / 1.06 / 1.27 | 64k | 73k | 42k | 51k | 58k | 55k |
| 2022-01 | to 2026-10 (4.8y) | 1.00 / 1.05 / 1.22 / 1.55 | 1.63 / 1.61 / 1.22 / 1.55 | 63k | 62k | 47k | 60k | 62k | 56k |
| 2022-06 | to 2026-10 (4.4y) | 1.00 / 2.05 / 2.49 / 3.01 | 1.69 / 2.02 / 2.49 / 3.01 | 60k | 71k | 88k | 106k | 83k | 88k |
| 2023-01 | to 2026-10 (3.8y) | 1.95 / 2.54 / 2.66 / 2.90 | 1.74 / 2.01 / 2.66 / 2.90 | 54k | 62k | 81k | 89k | 72k | 77k |

*Fixed rates for these starts come from the proxy (start before 2007-12). Starts before about 1999 are hypothetical for LIBOR mortgages.

### Inferences
- **1989 (worst case for MM).** The curve was inverted and 3M LIBOR reached about 9–10% in 1990. Over 5 years, MM cost about CHF 95k more than 5y or 10y fixed on CHF 800k. Over 10 years the gap fell to about CHF 22k against F5, and MM beat F10 by about CHF 7k.
- **1990 peak (June 1990).** MM was cheaper over 10 years (CHF 408k against 613k for F10), because rates fell steeply afterwards.
- **2007/2008.** Locking long rates just before the GFC and the zero-rate era was the most expensive decision in the sample, at about CHF 200–260k extra over 10–15 years on CHF 800k.
- **2019–2021.** The 2022 hiking cycle is the only period with SNB-observed data in which locking fixed paid off clearly. For an Aug 2021 start, MM cost about CHF 22k more over 5 years than 5y fixed and about CHF 13k more than 10y fixed. The effect was short-lived: SARON was back near 0% by mid-2025.
- **Starting a SARON mortgage in 2022 (Jan).** Through Oct 2026 it cost about the same as rolling 2y fixed (CHF 63k against 62k). It lost to a 5y fixed locked in Jan 2022 at 1.22% (CHF 47k). From mid-2022, when fixed rates had already jumped, SARON was the cheapest option to date.

### Gaps
- 2022+ starts do not yet have a complete 5- or 10-year horizon. They are reported to Oct 2026 only, and their final outcome depends on SARON from 2027 on.
- Scenario CHF figures use SNB averages. Real borrowers' rates differ by bank and negotiation.

## Academic and industry evidence on long-run fixed vs variable in Switzerland

### Takeaway
Swiss advisers (VZ VermögensZentrum in particular) report the same result as this backtest: over the last roughly 30 years, money-market mortgages were cheaper than fixed mortgages over practically every ten-year period. Banks (UBS) and brokers (MoneyPark) stress that this depends on the path of rates and that fixed can win at times, as in 2022–23. The academic literature on Switzerland looks at why households and banks choose fixed or floating, not at realised costs.

### Cited Findings
- **VZ VermögensZentrum (updated 7 Oct 2025).**
  - Over ten-year periods since 1993, fixed mortgages were the most expensive option in almost all cases and money-market mortgages the cheapest. SARON/LIBOR mortgages were "praktisch immer günstiger" (practically always cheaper) over the last 30 years.
  - Example: a CHF 500k 10y fixed taken in 2014 cost CHF 84,000 in interest over 10 years; a money-market mortgage cost CHF 49,000, a saving of CHF 35,000.
  - The underlying table and its methodology were not visible in the fetched text.
  - [VZ: Fest- oder Saron-Hypothek: Was ist besser?](https://www.vermoegenszentrum.ch/wissen/presseartikel/fest-oder-saron-hypothek-was-ist-besser)
- **VZ historical cost comparison (undated).** CHF 500k over 2016–2025: 10y fixed CHF 92,000; money-market CHF 58,000; two consecutive 5y fixed CHF 57,000. Rates and margins are not stated — [VZ: Historischer Kostenvergleich von Hypotheken](https://www.vermoegenszentrum.ch/vergleiche/historischer-kostenvergleich-von-hypotheken).
  - Cross-check against this backtest (`backtest_base_H10.csv`). For a 2016-01 start over 10 years: MM 1.30%, rolled 5y 1.16%, 10y 1.80%. On CHF 500k that is about 65k, 58k and 90k. The ranking matches VZ (5y roll ≈ MM < 10y).
  - For VZ's 2014 example, this backtest gives MM 1.17% against 10y 2.62% (2014-01 start): about CHF 59k against 131k on 500k. VZ reports 49k against 84k.
  - VZ's levels are lower, which suggests VZ uses best-offer rather than SNB-average rates. The direction is the same, but the size of the gap differs.
- **VZ (31 Jul 2025).** The SARON margin is usually about 1%. 10y fixed costs about 2% at most providers. Over ten-year periods SARON cost "fast immer deutlich weniger" (almost always clearly less) — [VZ: Festhypothek oder Saron](https://www.vermoegenszentrum.ch/wissen/festhypothek-oder-saron).
- **VZ: banks push fixed.** VZ argues that banks mainly recommend fixed mortgages and that the strategy matters more than the exact rate — [VZ: Darum empfehlen Banken vor allem Festhypotheken](https://www.vermoegenszentrum.ch/wissen/darum-empfehlen-banken-vor-allem-festhypotheken); [VZ analysis: Hypothekarstrategie](https://www.vermoegenszentrum.ch/boersen-und-maerkte/vz-analysen/die-hypothekarstrategie-ist-wichtiger-als-der-perfekte-zins) (titles from search results; full text not fetched).
- **UBS (scenario analysis, not a backtest).** CHF 1m over 10 years: in the base scenario SARON costs about CHF 160k and 10y fixed about 158k. In a high-rate scenario SARON costs 255k against 158k; in a low-rate scenario SARON costs 94k. A Nov 2025 UBS piece sees long fixed as likely cheaper over the term in the current environment — [UBS: SARON or fixed-rate mortgage](https://www.ubs.com/ch/de/services/guide/mortgages-and-financing/articles/saron-or-fixed-rate-mortgage.html) (figures via search summary; not fetched in full).
- **MoneyPark.**
  - At one point (date unclear, probably 2023) the best fixed offers at every term were below the best SARON offers: 10y fixed 2.27% against SARON 2.35% — [finews: Saron-Hypotheken brennen nun in der Tasche](https://www.finews.ch/news/banken/59320-hypotheken-saron-teuer-moneypark).
  - In 2026, SARON's share of the volume MoneyPark brokered rose to 24% in H1 2026, from 22% in H2 2025 (search summary of [plattformj, 5 Aug 2026](https://www.plattformj.ch/artikel/245509/); not fetched in full).
  - A June 2016 MoneyPark note discussed the flat yield curve — [MoneyPark PDF 2016](https://www.moneypark.ch/content/dam/os/ch/mp/documents/mortgages/de/2016-06-10-flache-zinskurve.pdf).
- **Resolve (broker, Q3 2025).** SARON average margin 0.90%; 10y fixed 1.66%. On CHF 900k, SARON saved about CHF 7,000 a year, or about CHF 70,000 over 10 years if the SNB policy rate stays at 0% — [Blick 20.10.2025](https://www.blick.ch/wirtschaft/null-zinsen-sei-dank-so-viel-sparen-hausbesitzer-heute-mit-einer-saron-hypothek-id21341846.html).
- **Blick/cash, Nov 2025.**
  - A 10y fixed taken at 2.5–3% costs about CHF 18,000 a year more on CHF 1m than SARON or a short fixed.
  - The SNB policy rate was above 2% for fewer than 60 months in the past 26 years.
  - Early-exit penalties on a 10y fixed can reach CHF 175–200k.
  - [Blick 28.11.2025](https://www.blick.ch/wirtschaft/zehntausende-franken-zu-viel-bezahlt-so-haben-sich-viele-hausbesitzer-bei-der-hypothek-verrannt-id21467443.html)
- **Academic: Basten, Guin & Koch, "How Do Banks and Households Manage Interest Rate Risk? Evidence from the Swiss Mortgage Market"** (CESifo WP 6649, 2017; BoE Staff WP 733, 2018). Using Swiss mortgage requests with responses from several banks, they find that fixation periods are not set by households alone. Banks' offers depend on bank and household characteristics and on the interbank market environment — [BoE WP](https://www.bankofengland.co.uk/working-paper/2018/how-do-banks-and-households-manage-interest-rate-risk); [CESifo](https://www.cesifo.org/en/publications/2017/working-paper/how-do-banks-and-households-manage-interest-rate-risk-evidence).
- **Academic: Brown & Guin (Swiss Journal of Economics and Statistics, 2015).** Individual interest-rate expectations hardly affect Swiss mortgage contract choice. Affordability concerns weigh more than risk concerns — [Springer](https://link.springer.com/article/10.1007/BF03399414) (via search summary; abstract only).

### Inferences
- **Agreement with VZ.** Using independent SNB data, this backtest broadly reproduces VZ's finding. Since 1993, MM beat 10y fixed in 100% of 10-year windows and beat 5y fixed in about 91%.
  - Neither VZ nor I found 10-year windows since 1993 in which MM lost by much. In this backtest the 10-year losses against F5 are at most 0.28 pp a year: 2014-08..2016-11 starts, and the 1989 start before VZ's window.
- **What the bank sources argue.** UBS and MoneyPark do not dispute the past. They argue the starting configuration matters: when SARON plus margin is close to fixed rates (2023–24, or late 2026 with 10y at about 2.1% against SARON mortgages at about 1.2%), the expected saving is smaller and the risk asymmetric.
- **Why borrowers fix anyway.** The academic work suggests Swiss borrowers' preference for fixed rates reflects affordability and risk aversion, plus bank supply behaviour, more than expected cost. This is consistent with borrowers paying a persistent term premium.

### Gaps
- I could not find VZ's full table of 10-year windows since 1993, MoneyPark's or HypoPlus's own long-run backtests, or any peer-reviewed Swiss paper that measures realised fixed-vs-floating costs. Comparis pages found were outdated (2022 rates).
- The 50-year claim that "10y fixed cost 1 pp more than money-market", attributed to hypotheke.ch in one search summary, could not be verified. It is excluded.
