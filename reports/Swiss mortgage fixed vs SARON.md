# Split the mortgage: SARON's historical edge has thinned

Over 37 years of SNB data, a rolling money-market mortgage (3M CHF LIBOR, then SARON, floored at 0% plus a 1.0 pp margin) beat a rolled 10-year fixed rate in **100% of 10-year windows** and a rolled 5-year fixed in **91%**. The average saving was about **2.3 pp a year against 10y fixed**, roughly CHF 187k of interest over a decade on CHF 800k. The margin by which SARON won in the past, however, does not carry over to December 2026. After the SNB held at 0% on 10 December, the best 10y fixed offers fell to **about 1.29% (insurers and pension funds) and 1.55% (banks)**. SARON mortgages cost **0.75–1.00%**, and every major forecaster expects the next SNB move to be a hike. At those prices, 10y fixed loses only if average SARON over the decade stays below about **0.55–0.60%**. UBS's own forecast path lands almost exactly on that line. Taxes push the same way. From **1 January 2029** owner-occupiers lose the mortgage-interest deduction along with the imputed rent (Eigenmietwert), so from then on the gross rate is the true cost, and paying down debt becomes a tax-free, risk-free return. For a Lugano owner-occupier the answer is to split the loan. Lock most of the long-term "permanent" debt in a cheap 10y fixed, at no more than about 1.35% from an insurer or platform. Keep a SARON tranche that can be repaid flexibly from 2029. Keep indirect amortisation through pillar 3a. Bring maintenance and energy work forward into 2027–28. Avoid fixed rates at bank list prices (about 1.85–2.07%) and avoid rolling 2y fixed. At those prices the history clearly favours SARON.

## SARON beat fixed in almost every decade since 1989

The backtest uses SNB averages on both sides, so it compares like with like:

- **Fixed rates:** observed fixed-rate mortgage rates on new business from December 2007 ([SNB zikrepro](https://data.snb.ch/api/cube/zikrepro/data/csv/en)). Before that, a proxy of the Confederation bond yield of the same maturity plus a calibrated spread ([SNB rendoblim](https://data.snb.ch/api/cube/rendoblim/data/csv/en)). The proxy tracks actual rates to within 0.1–0.2 pp when rates are positive.
- **Money-market mortgage:** max(index, 0) + 1.0 pp, with 3M LIBOR until 2021 and SARON after ([SNB zimoma](https://data.snb.ch/api/cube/zimoma/data/csv/en)).

Both the floor and the margin come from the data. In 2015–2020, LIBOR mortgages priced at **1.0–1.16 pp over the floored index**, and SARON mortgage margins have run 0.96–1.17 pp since 2021. Lenders confirm the zero floor, among them [ZKB](https://www.zkb.ch/de/private/hypotheken-immobilien/hypotheken-zinsen/rollover-hypothek.html) and [Swiss Life](https://Swisslife.ch/content/dam/ch/dokumente/de/private/produkte_p/factsheet_saron_hypothek_de.pdf).

| Horizon | MM vs 2y fixed | MM vs 5y fixed | MM vs 10y fixed | MM vs 50/50 MM + 10y |
|---|---|---|---|---|
| 5 years (n=395 start months) | wins 93%, +0.50 pp/yr | wins 87%, +1.12 pp/yr | wins 89%, +1.65 pp/yr | wins 89%, +0.82 pp/yr |
| 10 years (n=335) | wins 98%, +0.55 pp/yr | wins 91%, +1.23 pp/yr | wins **100%**, +2.34 pp/yr | wins 100%, +1.17 pp/yr |
| 15 years (n=275) | wins 100%, +0.57 pp/yr | wins 100%, +1.30 pp/yr | wins 100%, +2.27 pp/yr | wins 100%, +1.13 pp/yr |

*Base case, margin 1.0 pp, start months 1989-01 onward. Positive = money-market (MM) cheaper. Computed from SNB data.*

The advantage grows steadily with the length of the fix. That is what a persistent term premium looks like: on average, borrowers paid for certainty they did not end up needing.

The result survives most robustness checks:

- **Wider margins.** At a 1.5 pp margin, MM still beats 10y fixed in 96% of 10-year windows. The edge over a rolled 2y fixed disappears, though: the win rate falls to 50% and the mean saving to +0.05 pp.
- **Observed rates only.** Restricting to SNB-observed fixed rates (starts from December 2007, no proxy), MM beat 10y fixed in **100%** of 10-year windows by 1.58 pp a year, and beat 5y fixed in 74% by 0.53 pp.
- **Independent sources.** [VZ VermögensZentrum](https://www.vermoegenszentrum.ch/wissen/presseartikel/fest-oder-saron-hypothek-was-ist-besser) reports that money-market mortgages were "praktisch immer günstiger" over ten-year periods since 1993. Its CHF 500k comparison for 2016–2025 ranks the products the same way as this backtest: 10y fixed CHF 92k, MM CHF 58k, two 5y fixes CHF 57k ([VZ](https://www.vermoegenszentrum.ch/vergleiche/historischer-kostenvergleich-von-hypotheken)).

The academic work explains why borrowers keep paying the premium anyway. Swiss contract choice tracks affordability and risk aversion, and bank supply behaviour, far more than rate expectations ([Brown & Guin](https://link.springer.com/article/10.1007/BF03399414); [Basten, Guin & Koch](https://www.bankofengland.co.uk/working-paper/2018/how-do-banks-and-households-manage-interest-rate-risk)).

![10-year horizon: average fixed minus average money-market rate by start month](swiss-mortgage-fixed-vs-saron/chart_h10_diff.svg)

There are three honest caveats. First, 1989–2021 was mostly a falling-rate era, which flatters floating debt. Second, the overlapping windows reduce to only about three independent 10-year outcomes. Third, the sample contains no 1970s-style decade of rising rates. The win rates describe the past; they do not forecast the future.

## Fixed won only at an inverted peak or when locking at the floor

The losing start dates for MM fall into two windows, and both are informative for today.

**1989–90: inverted curve at the peak.** LIBOR hit 9–10% while fixed rates sat near 6%. A 5-year SARON-type borrower starting in January 1989 paid about **CHF 95k more** on CHF 800k than a 5y or 10y fixed. Over 10 years that gap almost disappeared. A June 1990 start (the exact peak) still came out far ahead with MM, at CHF 408k against CHF 613k for 10y fixed, because rates then fell.

**2019–2021: fixed rates locked near 1% just before the 2022 hikes.** These were the only SNB-observed starts where fixing clearly paid off. For an August 2021 start, MM cost about CHF 64k over five years, against CHF 42k for 5y fixed at 1.06% and CHF 51k for 10y fixed. Even this win was short-lived. SARON was back near zero by mid-2025, and every SARON start from mid-2022 onward has so far beaten every fixed strategy: a June 2022 start cost CHF 60k to October 2026, against CHF 106k for 10y fixed.

The worst decision in the sample went the other way. A borrower who locked 10y fixed at 4.17% in January 2008 paid about **CHF 334k against CHF 106k** for MM over the decade.

| Start | Horizon | MM | 2y rolled | 5y rolled | 10y fixed | 50/50 MM-10y |
|---|---|---|---|---|---|---|
| 1989-01* | 5y | 338k | 288k | 243k | 241k | 290k |
| 1990-06* | 10y | 408k | 490k | 539k | 613k | 510k |
| 2008-01 | 10y | 106k | 142k | 216k | 334k | 220k |
| 2015-01 | 10y | 103k | 110k | 93k | 134k | 118k |
| 2021-08 | 5y | 64k | 73k | 42k | 51k | 58k |
| 2022-06 | to Oct 2026 | 60k | 71k | 88k | 106k | 83k |

*Total nominal interest on CHF 800k, SNB-average rates ([SNB zikrepro](https://data.snb.ch/api/cube/zikrepro/data/csv/en), [zimoma](https://data.snb.ch/api/cube/zimoma/data/csv/en)). \*Fixed rates from the bond-yield proxy.*

The lesson for December 2026 matches the 2019–21 pattern: **fixed wins when it is locked close to the floor, right before a hiking cycle.** The 50/50 mix is the useful hedge. It halved MM's worst 5-year loss (−1.20 pp against −2.40 pp) and still never lost to pure 10y fixed over 10 or 15 years. Rolling 2y fixed is the weakest product. It cost about 0.2–0.5 pp a year more than MM and gave almost no protection, because it resets nearly as fast.

## December 2026: a 0.3–0.8 pp premium makes 10y fixed cheap insurance

**SNB policy and SARON.** The SNB held at 0% on 10 December 2026, the sixth hold in a row. It projects inflation of 0.9% for 2027 and 2028 and 1.1% for 2029 ([SNB](https://www.snb.ch/en/publications/communication/press-releases-restricted/pre_20261210); [cash.ch](https://www.cash.ch/news/top-news/festhypotheken-schweizerische-nationalbank-verteilt-weihnachtsgeschenk-an-immobilienbesitzer-993017)). SARON sits at about **−0.04%** ([UBS](https://www.ubs.com/ch/de/services/mortgages-and-financing/mortgages/interest-rates.html)). Because of the zero floor, borrowers pay the margin alone and get no benefit from slightly negative rates. Upward moves, on the other hand, pass through in full.

**Fixed rates after the decision.** SNB President Schlegel ruled out pre-emptive hikes, and the 10y swap fell from 0.71% to 0.51% in four trading days. The best 10y fixed reached **1.29%** via hypotheke.ch (pension funds and insurers), and one bank quoted **1.55%** on 15 December. At end-September, bank quotes had been 1.85–2.0% ([cash.ch 16.12.2026](https://www.cash.ch/news/top-news/festhypotheken-schweizerische-nationalbank-verteilt-weihnachtsgeschenk-an-immobilienbesitzer-993017)). Benchmark list rates remain far higher: Comparis put the 10y Richtsatz at 2.07% on 30 September against a best negotiated rate of 1.60% ([Comparis](https://www.comparis.ch/hypotheken/hypothekarzinsen/hypobarometer); search-snippet data, so treat it as indicative).

**The premium is now thin.** Historically a 10y fixed cost about 1 pp more than SARON. Comparis data cited by [Beobachter](https://www.beobachter.ch/geld/festhypothek-oder-saron-so-hat-sich-die-ausgangslage-geandert-891387) show the gap had narrowed to about 0.5 pp by late 2025. Today's best offers put it at about **0.3–0.55 pp**.

**Where forecasters stand.** All of them see the next move as up; they differ on how far:

| Forecaster | SNB path in 2027 |
|---|---|
| [Raiffeisen](https://www.raiffeisen.ch/casa/de/immobilienmarkt-schweiz/zinsprognosen.html) | 0–1 hikes |
| Market pricing | about a 50% chance of +25 bp in March |
| [UBS](https://www.ubs.com/ch/de/services/mortgages-and-financing/mortgages/interest-rates.html) | 0.50% by June |
| [PostFinance](https://www.postfinance.ch/content/dam/pfch/doc/460_479/460_369_09_26_de.pdf) | 0.50% during 2027 |
| [ZKB](https://www.zkb.ch/de/private/blog/private/anlegen/markt-trends/snb-vorerst-keine-zinserhoehung.html) | 0.75% by September |

UBS's base case has a 10-year SARON strategy only about **3% cheaper** than 10y fixed. PostFinance still calls SARON "die etwas günstigere Option". Raiffeisen's Alexander Koch calls 10y fixed at 1.29% "sehr interessant".

**Break-even.** The swap curve implies a 5y5y forward near 0.84% on UBS's pre-rally curve and about 0.55–0.6% after it. Take a 0.80% SARON margin: a 10y fixed at 1.29% beats SARON if average SARON over the decade exceeds about **0.5%**, and a fixed rate at 1.55% needs SARON above about 0.75%.

The table below runs the forecast paths through a CHF 800k loan for 2027–2036. It is my calculation and assumes a 0.80% SARON margin. The after-tax column uses a Lugano married couple's 36.2% marginal rate, with interest deductible only in 2027–28.

| Scenario for SARON (2027 → 2028–36) | SARON mortgage, gross / after tax | 10y fixed 1.29% | 10y fixed 1.55% | 50% SARON / 50% fixed 1.29% |
|---|---|---|---|---|
| Stays at 0% | 64k / 59k | 103k / 96k | 124k / 115k | 84k / 78k |
| Raiffeisen-like: 0% → 0.25% | 82k / 77k | 103k / 96k | 124k / 115k | 93k / 86k |
| UBS-like: ~0.4% → 0.55% | 107k / 99k | 103k / 96k | 124k / 115k | 105k / 98k |
| ZKB-like: ~0.5% → 0.75% | 122k / 114k | 103k / 96k | 124k / 115k | 113k / 105k |
| Stress: 0.5%, 1.25%, then 2.0% | 206k / 196k | 103k / 96k | 124k / 115k | 155k / 146k |

The table shows an asymmetry. Across the consensus range, SARON's best case saves about CHF 40k against a 1.29% fixed. A 2022-style repricing costs about CHF 100k. The SNB's resistance to negative rates and the zero floor cap the upside, while global yield pressure, a weaker franc (EUR/CHF about 0.92) and November CPI of 1.4% feed the downside.

Price is the decisive variable. At 1.29% the fixed rate is cheap insurance. At a bank's 1.85–2.07% list rate it is the expensive bet the backtest has punished for 37 years, and SARON wins in every scenario except the stress case. The post-decision rally ("Weihnachtsgeschenk") is the window to lock. A forward fixed mortgage can secure today's rate up to about 12 months ahead, for a surcharge that UBS confirms exists but does not quantify ([UBS](https://www.ubs.com/ch/de/services/mortgages-and-financing/mortgages/interest-rates.html)).

## The 2029 tax switch makes gross rates bite and rewards repayable tranches

**The reform.** Voters approved abolishing the Eigenmietwert on 28 September 2025 with **57.7%** yes ([SRF](https://www.srf.ch/news/schweiz/abstimmung-28-september-57-7-prozent-sagen-ja-zur-abschaffung-des-eigenmietwerts)). On 1 April 2026 the Federal Council set entry into force for **1 January 2029** ([admin.ch](https://www.admin.ch/de/newnsb/yGTqBPowRqyVh0zPokW-q)). Tax years 2027 and 2028 therefore stay fully under the old system: imputed rent is taxed, and interest and maintenance are deductible. Older documents that cite 2028 are out of date.

**What changes from 2029** ([HEV Q&A](https://www.hev-zuerich.ch/hubfs/Fragen%20und%20Antworten%20zur%20Abschaffung%20des%20Eigenmietwertes_HEV%20%20Schweiz_21.01.26.pdf); [Deloitte](https://www.deloitte.com/ch/de/services/deloitte-private/perspectives/abolition-of-imputed-rental-income.html)):

- **Imputed rent:** no longer taxed.
- **Maintenance and federal energy deductions:** abolished.
- **Private interest:** deductible only in proportion to rented Swiss property within total assets. A pure owner-occupier deducts **nothing**.
- **First buyers:** the exception. They get a capped deduction of CHF 10,000 (married) or CHF 5,000 (single) in year 1, falling by 10% a year to zero after ten years. Buyers within the ten years before 2029 keep the remaining years.
- **Wealth tax:** unchanged, and mortgages stay deductible from wealth.
- **Ordinance:** the implementing ordinance went to consultation on 18 November 2026 and closes on 4 March 2027 ([admin.ch](https://www.admin.ch/de/newnsb/cMRcBbv5OK0u)).

**Who gains.** In Ticino, imputed rent for a primary home is about 60–70% of market rent, by default 90% of the Ufficio di stima's valore di reddito. The flat maintenance deduction is 20% for buildings over ten years old ([ESTV Foglio cantonale TI](https://www.estv2.admin.ch/stp/kb/ti-it.pdf)). Abolition helps whenever interest is below imputed rent minus maintenance.

Take a married couple in Lugano with CHF 180k taxable income. Their marginal rate is 12.906% × (1 + 0.80 Lugano multiplier) + 13% federal ≈ **36.2%** ([ESTV TI](https://www.estv2.admin.ch/stp/kb/ti-it.pdf); [tio.ch](https://www.tio.ch/ticino/cronaca/1956967/preventivo-2027-in-rosso-ma-moltiplicatori-invariati); [ESTV federal tariff](https://www.ne.ch/sites/default/files/2026-03/SCCO_bareme_IFD_PP_2026.pdf)). Add an assumed imputed rent of CHF 20k on a CHF 1M flat with an CHF 800k mortgage, and the break-even rate is (20,000 − 4,000) / 800,000 = **2.0%**. At today's roughly 1.3%, abolition saves this household about CHF 2,000 a year.

That is consistent with the federal estimate: governments lose about CHF 1.8bn at 1.5% mortgage rates and gain revenue from about 3% ([ESTV](https://www.estv.admin.ch/de/systemwechsel-bei-der-wohneigentumsbesteuerung)). Ticino alone loses about CHF 100m a year ([tio.ch](https://www.tio.ch/ticino/attualita/1861188/valore-locativo-abolito-il-ticino-perderebbe-100-milioni-di-gettito)). Each CHF 1,000 of imputed rent above or below the assumed CHF 20k moves the break-even by about 0.1 pp, so check the real figure on the tax assessment.

**What the tax switch means for fixed versus SARON.** It does not make one product better in itself, because the deduction ends on 1 January 2029 whichever product you hold. What changes is the value of each rate difference and of flexibility:

- **Rate gaps cost more.** From 2029 a 1 pp gap costs the full CHF 8,000 a year on CHF 800k, instead of about CHF 5,100 after tax.
- **Repayment becomes a real alternative.** For a pure owner-occupier, repaying debt from 2029 earns the gross mortgage rate tax-free and risk-free.
- **Only some tranches can be repaid cheaply.** A 10y fixed locked now runs to 2036 and carries prepayment penalties, which the press reports can reach CHF 175–200k on large early exits ([Blick](https://www.blick.ch/wirtschaft/zehntausende-franken-zu-viel-bezahlt-so-haben-sich-viele-hausbesitzer-bei-der-hypothek-verrannt-id21467443.html)). A SARON tranche on a flexible framework can be repaid each quarter. UBS's SARON Flex, for example, allows quarterly extra repayments on 1 month's notice for an unstated surcharge ([UBS](https://www.ubs.com/ch/it/services/mortgages-and-financing/products/saron-mortgage.html?intCampID=SARONCTA)).

This gives the split structure a tax logic, not only a risk logic:

- **10y fixed tranche:** the debt you intend to keep long term. That is the first mortgage up to about two thirds of the property value, which never has to be amortised.
- **SARON tranche:** the debt you might pay down after 2029.

First buyers are a special case. Their deduction cap (for example CHF 7,000 in 2029 for a married couple who bought in 2026, worth about CHF 10k in total over 2029–35 at 36.2%) binds at almost any realistic rate. So the cap, not the product, sets the tax relief.

## Keep indirect 3a amortisation, front-load renovations, and weigh the wealth-tax drag

**Indirect amortisation through 3a.** The 3a deduction survives the reform. The 2026 limit is CHF 7,258 per person with a pension fund ([UBS](https://www.ubs.com/ch/de/services/pension/pillar-3/maximal-contribution.html)). From tax year 2026, gaps from 2025 onward can be filled retroactively, one small maximum per buy-back year, only after the current year's contribution is maxed ([Allianz](https://www.allianz.ch/de/privatkunden/ratgeber/vorsorge/saeule-3a-nachzahlen.html); [Zurich](https://www.zurich.ch/-/media/zurich-site/content/privatkunden/vorsorge-anlage/dokumente/factsheet-nachtraegliche-einkaeufe-3a/zurich-factsheet-nachtraegliche-einkaeufe-3a.pdf?sc_lang=de)).

In the Lugano example, the second tranche to amortise is CHF 133k over 15 years, or CHF 8,889 a year. That fits inside the couple's joint 3a room. Paid into a pledged 3a, indirect amortisation still beats direct repayment by about **CHF 18–47k** cumulatively. The figure depends on the mortgage rate (1.5–2.5%) and the 3a return (0–2%), and assumes a 5% withdrawal tax.

Almost all of that edge is the 3a deduction itself, about CHF 3,200 a year. The cost on the other side is non-deductible interest from 2029 on the unamortised balance: about CHF 1.0–1.7k a year. Pre-reform bank examples point the same way: [Helvetia](https://www.helvetia.com/ch/web/de/privatkunden/ratgeber/wohnen-freizeit/amortisation-hypothek-direkt-indirekt.html) about CHF 20k and [UBS](https://www.ubs.com/ch/de/services/guide/mortgages-and-financing/articles/mortgage-amortization.html) about CHF 22.5k in favour of indirect. The comparison becomes less clear for a household that maxes 3a anyway. For them the real question is whether *extra* cash should repay debt or be invested.

**Extra cash after 2029: repay or invest.** Repaying earns the gross mortgage rate, but it raises taxable net wealth. In Lugano the marginal wealth-tax rate is 2.5–3‰ (cantonal) × 1.8, or about **0.45–0.54% a year** on the repaid amount above the thresholds. That cuts a 1.3% repayment "yield" to roughly 0.8%.

That modest net return argues against heavy amortisation, especially given [VZ's](https://www.vermoegenszentrum.ch/wissen/eigenmietwert-faellt-weg-soll-ich-die-hypothek-amortisieren) warning: money tied up in the house cannot be drawn down in retirement, and a mortgage is hard to increase later. Repaying the SARON tranche makes sense mainly if SARON rises toward 1% or more, which pushes the all-in rate to about 1.8%+. At that point the SARON tranche works as a natural hedge: the borrower pays it down exactly when it gets expensive.

**Pension money.** Pension-fund buy-ins and a withdrawal for home ownership (WEF) work against each other:

- Buy-ins are deductible.
- A WEF withdrawal is taxed separately (in Ticino at the annuity-equivalent rate, minimum 3%) and reduces pension benefits.
- Buy-ins cannot be withdrawn as WEF for three years ([Raiffeisen WEF](https://www.raiffeisen.ch/rch/de/wissen/vorsorgen/wohneigentumsfoerderung/grundlagen.html); [ESTV TI](https://www.estv2.admin.ch/stp/kb/ti-it.pdf)).

**Timing for 2027–28.** These are the last two years in which maintenance is deductible for most owners. In those years:

- **Cluster maintenance.** Take actual costs in one year and the flat rate in the other.
- **Finish energy renovations by end-2028.** Federal energy deductions end, and Ticino has not said whether it will keep the cantonal deduction (cantons may keep it until 2050).
- **Use the renovation fund.** Condominium owners can vote higher renovation-fund contributions, and balances built before 2029 can be spent later with no new tax ([HEV Q&A](https://www.hev-zuerich.ch/hubfs/Fragen%20und%20Antworten%20zur%20Abschaffung%20des%20Eigenmietwertes_HEV%20%20Schweiz_21.01.26.pdf)).

**Open Ticino questions** ([ti.ch M8673](https://www3.ti.ch/COMUNICAZIONI/258982/M8673.pdf)):

- No Ticino bill on a second-home property tax or on keeping energy deductions has surfaced.
- The 2027–29 financial plan does not yet include the abolition.
- I found no current pricing from BancaStato or Raiffeisen Ticino. Lugano borrowers should benchmark local banks against national insurer and pension-fund platforms, which currently lead on long fixed terms.
- Individual taxation, accepted on 8 March 2026, will change marginal rates for two-earner couples once implemented. Treat the 36.2% figure as valid only for the next few years.

## Conclusion

The historical result does not tell you to choose SARON in every market. It tells you that the term premium is usually overpriced. December 2026 is one of the rare moments when it is not. Fixed rates have been bid down to within 0.3–0.5 pp of SARON costs at a policy rate that can only go sideways or up, which is the same configuration as 2019–21, the one period in which fixing clearly paid off. The 2029 tax switch adds a second, less obvious argument for splitting the loan. Once interest is no longer deductible, the most valuable feature of a SARON tranche is that it can be repaid exactly when SARON rises. A concrete structure for a Lugano owner-occupier with CHF 800k:

- **About 50–65% in 10y fixed**, only at ≤1.35–1.40%. Lock now or by forward contract while the post-SNB rally lasts, and size it to the debt you plan to keep permanently.
- **The rest in SARON** under a framework that allows repayments, used as the amortisation and repayment reserve from 2029.
- **3a contributions continue** as indirect amortisation.
- **Maintenance pulled into 2027–28.**

Three things would change this. If fixed offers drift back above about 1.7%, lean toward SARON. If inflation and the franc force the SNB well past 0.75%, the fixed tranche becomes the winning half. If you are a first buyer, the capped deduction makes the product choice tax-neutral, and the decision rests on rates and liquidity alone.

---
*Method notes: Backtest outputs (CSVs, scripts) were generated in a temporary session folder from SNB data downloaded 18 Dec 2026. Fixed rates before Dec 2007 use a bond-yield-plus-spread proxy, and pre-1999 money-market results are hypothetical, because LIBOR mortgages were rare then. The scenario table and the Lugano tax figures are my calculations from the cited inputs. Imputed rent (CHF 20k) and the 3a withdrawal tax (5%) are assumptions. Charts: [rates 1989–2026](swiss-mortgage-fixed-vs-saron/chart_rates.svg), [5-year differential](swiss-mortgage-fixed-vs-saron/chart_h5_diff.svg), [10-year differential](swiss-mortgage-fixed-vs-saron/chart_h10_diff.svg).*
