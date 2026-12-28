# Model and score

For each flat: estimate a fair price, compare it with the asking price, then list what speaks for and against believing the gap.

This page describes rentals first. [Flats for sale](#flats-for-sale) lists the differences.

## Which listings count

Data is repaired before anything is modelled ([Data quality](data-quality.md#repairs-before-the-model)). Every listing then gets a `listing_kind` from its title, street and category:

- `regular`: trains the model and is scored.
- `takeover` (lease takeover, *subentrante*): not used for training, but scored against the regular listings and labelled.
- `short_term` (also sublets), `room`, `abroad`, `wanted`, `not_flat`, and for sales `encumbered` and `building`: labelled, with no verdict and no score.

## Fair rent

`flatprice/analysis/fair_price.py` fits a ridge regression on log(rent) with these inputs:

- size (the price per m² may change below 50, above 110 and above 160 m²) and rooms
- distance to the centre and to the lake, and how the lake effect changes with size
- furnished, balcony, parking, elevator, ground or high floor, age bucket, utilities stated
- title words: lake, terrace/attic, renovated/new, garden, luxury, lakefront, pool
- area effects shrunk towards the overall mean

Every estimate is **out-of-fold** (5-fold CV, all ads of one flat in the same fold), so a listing never helps price itself. It is the average over five ways of splitting the listings into folds: with a single split, about one verdict in ten depended on the split. Now it is about one in twenty. The fold comes from a hash of the flat's id, so one new ad does not reshuffle the others.

An address matched in the wrong town (more than 0.5 km outside the one town the ad names) is moved to the named town before anything is estimated, and its location counts as approximate. Listings without m² use a simpler model and are marked `≈` (low confidence).

Comparables (the 8 most similar nearby listings, resized to the flat) are shown as evidence. They are not part of the estimate, because they do not measurably improve it.

## Uncertainty

The gap between asking price and fair price mixes two things: a real discount, and everything the ad data does not show (condition, view, noise, the building). Prices alone cannot tell them apart.

- `price_sigma_log`: the typical gap for a listing like this one. On average it equals the cross-validated error, about 0.22 for rentals and 0.28 for sales with m².
- For rentals it grows with the fair price and is larger when the ad does not say whether utilities are included (`fit_margin`). With one error for all, the 80% range held only 62% of the dearest fifth of the rentals, which therefore got too many extreme verdicts; now it holds 74%. For sales no such pattern was found, so they share one error per model.
- `price_lo` – `price_hi` = fair × e^(±1.28 · `price_sigma_log`): the range 8 in 10 listings fall in.
- `DEAL_SHARE` = 0.5: the part of the gap taken as the flat's own. This is an assumption, based on similar flats in the same building; anything from 0.3 to 0.7 is plausible. It sets the shrinkage `shrink_k` and so the CHF saving, not the verdict. A listing with a larger error than usual gets no larger deal: the excess counts as error.

## Verdict

The verdict compares the plain asking price with the two ranges the Estimate tab shows:

| Shown as | Id | Asking price |
|---|---|---|
| Very low price | `great` | below the range of 8 in 10 listings |
| Low price | `good` | below the range of half the listings |
| Fair price | `fair` | inside it |
| Pricey | `pricey` | above the range of half the listings |
| Overpriced | `over` | above the range of 8 in 10 listings |

A listing in Lugano with no address that names no quarter (`place_unknown`) is at most `good`: priced at an average place, a flat in an outlying village looks cheap for that reason alone. The same limit holds in Val Colla (`place_remote`), where too few flats are advertised to learn the prices.

It is a statement about the price only. **A very low price is not a proven bargain**: wrong data and poor flats collect at the cheap end too. The open questions below are there for that. Tax never changes a verdict.

- `cheaper_than`: share of regular listings that ask more, relative to their own estimate.
- `deal_pct` = rent / fair − 1.
- `saving_adj` = fair × (1 − e^(k · ln(rent / fair))) − tax delta: the CHF saving, with the uncertain part of the gap shrunk and the tax added in full.

## Open questions

`flatprice/analysis/explain.py` gives each listing a list of `checks` (what to clear up first) and `pros` (what supports the price). More checks go with a slightly larger error, mostly because of `costs_unclear`; the effect is small.

| Check | Meaning |
|---|---|
| `costs_unclear` | The ad gives one rent figure; utilities may come on top (typically about 13%). |
| `loc_approx` | The map point is a town or postcode centre, not the address. |
| `place_conflict` | The ad names another municipality. |
| `place_remote` | In Val Colla: too few ads there, so it is priced like villages closer to Lugano. |
| `no_size`, `rooms_conflict` | Size missing; room count and title disagree. |
| `size_dependent` | The discount disappears without the stated m². |
| `wording_dependent` | The discount disappears without the ad's luxury, lakefront or pool words. |
| `comps_spread`, `methods_disagree`, `unusual` | Comparables disagree; model and comparables disagree; few flats like it. |
| `building_low` | The whole building is priced low. |
| `too_cheap` | So cheap that an error is more likely than a bargain. |
| `takeover`, `investment`, `needs_work`, `relisted` | Terms, condition or history to ask about. |

Pros: `both_below` (model and comparables agree), `below_building`, `price_cut`, `costs_known`, `exact_address`.

## Tax

In Ticino, income and wealth tax equal the cantonal base tax × (cantonal coefficient + the municipality's *moltiplicatore*).

`tax_delta_month` is your monthly tax difference compared with a reference municipality (Lugano by default). For rentals, `effective_price` = rent + tax delta.

`ti_2026.json` corrects three errors in the federal tax administration's data (Lugano's multiplier, one income bracket, the personal tax); its `notes` give the sources. `scripts/fetch_tax.py` applies the same corrections and has to be reviewed for a new year.

### Adding a canton

Add `flatprice/tax/data/<canton>_<year>.json`, using the same schema as `ti_*.json`, and the municipality polygons to `data/geo/`. The JS mirror (`web/tax.js`) reads the same JSON.

## Score

The score (0–100) sorts the list. It is a weighted mix of percentiles; the weights are in `config.yaml` (`scoring` for rentals, `scoring_buy` for sales) and can be changed on the site.

| Component | Default weight | Signal |
|---|---|---|
| *Value* | 0.90 | shrunk discount on the plain price |
| *Evidence* | 0.10 | fewer open questions (a tie-breaker) |
| *Tax*, *Price drop*, *Time on market*, *Yield* (sales) | 0 | off by default |

Tax is off because its percentile pushed ordinary flats in low-tax towns above real discounts. Time on market is off because older ads were not better deals. A component that is the same for every listing is dropped and the other weights are renormalised.

When you change your tax profile or the weights, the site recomputes the tax, effective rent, saving and score in the browser. `web/score.js` and `web/deal.js` mirror `flatprice/analysis/score.py`, and `tests/js/parity.test.mjs` checks that they agree.

## Flats for sale

The same pipeline runs a second time on sale listings only. Rentals and sales are never mixed: not in dedup, the model or the comparables.

Both share one asking-price field, `price` (rentals: gross rent, CHF/month; sales: price, CHF), so the store, data-quality rules and dedup treat them alike. `listings.offer_type` tells them apart. Everything that differs (plausibility bounds, scam threshold, whether the tax is added to the price, data file, default weights) is one `OfferProfile` in `flatprice/offers.py`, mirrored for the site in `web/offers.js`.

- **Fair price**: the average of the regression above and a small gradient boosting model (`flatprice/analysis/boost.py`), both fit on log(price) of the sale listings. Cleaning uses price bounds (CHF 50k–30M, CHF 1,500–40,000/m²) and at most 10 rooms. When only the price per m² is implausible, the price is treated as suspect and the listing is not scored. Ads for bare ownership, usufruct, life annuities or auctions are tagged `encumbered`, whole houses and blocks `building`; both are kept out of training and scoring.
- **Estimated rent and yield**: the rent model, fit on the active rentals, predicts each flat's monthly gross rent (`est_rent_month`). `gross_yield_pct` = 12 × estimated rent / price. The rent **includes utilities**, as rentals are advertised that way; on net rents the yields are about one eighth lower.
- **Tax**: a monthly tax delta cannot be added to a price, so savings leave it out. It is shown on its own and can be weighted through the *Tax* component. Owner-specific taxes (imputed rental value, mortgage interest, property tax) are not modelled.
- **Score**: an extra *Yield* component (higher gross yield is better), off by default because it mostly repeats *Value*. Savings are one-off CHF amounts.
- **Site**: sales are in `data_buy.json`, next to `data.json`. An offer type with no usable listings gets no data file, and the Rent / Buy switch is hidden.

## Estimate tab

On `estimate.html` you describe a flat that is not listed (location by address search or a tap on the map, m², rooms, floor, year, features) and get what the model expects it to rent or sell for.

It shows:

- the fair price
- the market range for flats like this one: 50% and 80% of exp(log fair ± z·√(σ² + τ²)), for rentals with the error of a flat at that price
- the comparables and the municipality's tax delta
- for a sale, the estimated rent and gross yield

How it works:

- `flatprice/analysis/estimate.py` packs the fitted model into a small *model card* shipped in `data.json` / `data_buy.json`: coefficients of the m² and rooms-only classes, the boosted trees (sales), error σ, listing-level spread τ², how the error of rentals varies, comparables parameters and Lugano quarters.
- `web/estimate.js` reruns it in the browser: municipality, quarter and distances from the point, the regression, the trees for sales, and up to 8 nearby comparable listings resized to the flat.
- `estimate.py` is the reference implementation. `scripts/make_estimate_fixture.py` writes `tests/fixtures/estimate_parity.json`, which pytest and the JS tests both check, so the two cannot drift apart.
- Address search calls OpenStreetMap Nominatim from the visitor's browser, only when they press Find.

## Checking the model

`uv run python scripts/eval_model.py [--offer rent|buy]` prints the cross-validated error of the previous method, the shipped model and some variants, with paired 95% intervals. It also prints how often the 50% and 80% ranges hold, and a check that trains on earlier ads and scores later ones.

On the data of 2026-12-27 (rmse of log price, same rows and folds):

| | Previous model | Current model |
|---|---|---|
| Rent, with m² | 0.242 | 0.224 |
| Rent, without m² | 0.244 | 0.215 |
| Sale, with m² | 0.302 | 0.283 |
| Sale, without m² | 0.439 | 0.403 |

**What is not proven:** that a low price against the model means a real bargain. Cheap flats did leave the market somewhat faster over the first month, but low asking price alone explains that equally well. This needs more history to test.
