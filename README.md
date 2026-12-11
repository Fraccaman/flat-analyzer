# flat-price

Daily flat-deal finder for Ticino, for rentals and for flats for sale. It scrapes flats from homegate.ch, flatfox.ch and tutti.ch, keeps their history in SQLite, scores each flat on how good a deal it is, and publishes an interactive static site (a map and a sortable list) to GitHub Pages. The score includes the tax effect of the municipality you would live in. A Rent / Buy switch in the header changes between rentals (`index.html`) and flats for sale (`index.html?mode=buy`).

## How it works

```
config.yaml searches ─► portals/<portal>.py ─► SQLite (runs, listings, observations)
                                                   │
                     dedup (same flat, many portals) ◄┤
                     geo (municipality, area) ◄────┤
                     tax engine (TI multipliers) ◄─┤
                     hedonic fair-rent model ◄─────┤
                     score (0–100) ◄───────────────┘
                                                   │
                                     dist/ (data.json + web app) ─► GitHub Pages
```

- **Portals**: *homegate* scrapes the result pages with a headful Chrome (DataDome). *flatfox* uses Flatfox's public JSON API over plain HTTP: municipality polygons from `data/geo/` are queried as map pins (the bbox is split as a quadtree because the API returns at most 400 pins per call), pins outside the polygon are dropped, and details are fetched 100 at a time. Because it searches the whole municipality polygon, `flatfox-lugano` also covers quarters such as Pregassona, Viganello and Breganzona that homegate's `luogo-lugano` search misses. *tutti* uses the GraphQL API of tutti.ch's web app over plain HTTP. It fetches tutti's own ads in Ticino once per run and offer type (homegate ads that tutti re-publishes are skipped) and keeps those inside each search's municipality polygons. Most rentals there are from private landlords and are on no other portal we scrape. Tutti ads are free text with few fields, so the adapter (`flatprice/portals/tutti.py`) reads utilities, balcony, elevator, parking, pets, furnished, floor and lease takeovers from the ad text. It collapses reposts of the same flat and drops ads whose point is not the flat's: an ad without a street address sits at the centroid of the postcode the seller picked, which for agencies is often their office's. The browser is only launched if a configured search needs it.
- **Cross-portal duplicates** (`flatprice/dedup.py`): one flat is often on several portals (Flatfox syndicates many homegate ads). Before cleaning and modelling, listings are collapsed if (a) a listing's `alt_ids` names another stored listing (Flatfox's `smg_id` is the homegate id), or (b) for cross-portal pairs without ids: < 40 m apart, same rooms, m² within ±5% (or both missing) and gross rent within ±3%. The kept row is the active one with the most complete data (ties: homegate, then flatfox, then tutti, then key). It carries `sources` (every ad with its portal, link and rent), `n_sources`, the earliest `first_seen` and the longest `days_on_market`. The site shows one badge per portal, lists every ad with its price in the popup ("cheaper on flatfox"), and has a portal filter.
- **Data quality** (`flatprice/quality.py`): homegate's anti-bot system (DataDome) has been seen serving perturbed data to a client it suspects is a bot. On 2026-11-21 one whole result page (Lugano page 7) and one whole search (Sorengo) came back with every listing changed: gross rent ×1.366 (rounded to CHF 10), one more room, m² inflated by 12–36%, the room count in the title bumped ("3.5 locali" → "4.5 locali"), and the net rent dropped. Flatfox's copies of the same ads kept the original values. Every observation now stores a snapshot (rent, rooms, m², title, result page) and a `flag` (NULL = trusted, else the reasons):
  - `ratio_1366`: rent vs the previous trusted observation ≈ a configured ratio (`quality.poison_ratios`, ±0.6% plus CHF 5 of rounding). On the inverse ratio the *earlier*, higher observations are flagged, because the perturbation has only ever inflated prices.
  - `rooms_jump`: rooms ±1 together with a rent change. `net_dropped`: the net rent disappeared while the rent rose.
  - `xportal_mismatch`: the Flatfox copy (`smg_id` = homegate id) observed within 3 days differs by more than 3% in rent, or in rooms. Flatfox is trusted and never flagged.
  - `page_poisoned`: a new listing with nothing to compare against, on a result page whose other observations are mostly flagged.

  Rules run after every scrape and on demand with `uv run flatprice quality` (`--show` lists the affected listings), which recomputes all flags, stores `runs.n_flagged` and prints counts by rule and by run. A flagged observation never overwrites the listing's fields. If more than `quality.max_flagged_share` (30%) of a run is flagged, the run's observations are kept (flagged), no listing fields are updated, and `flatprice scrape`/`run` exit with code 2, so the site is not rebuilt. `load_frame` takes current values from the latest trusted observation and computes `first_price`, price drop and days on market from trusted observations only. It also adds `price_observed`, `data_flag`, `n_flagged_obs`, `data_corrected` and `data_suspect`. In dedup a disagreeing homegate copy takes Flatfox's rent, rooms, m² and title (`data_corrected = "flatfox"`); both ads stay in `sources` with their own prices, and the flagged one is marked "price looks manipulated" (it is ignored for "cheaper on"). Rows whose data is only known from flagged observations (no trusted rent or size, no Flatfox twin) are `data_suspect`. They are kept out of training, comparables and scoring, but still listed with a "⚠ data may be wrong" badge and no verdict. The header shows how many prices were corrected. Do not run homegate scrapes back to back: the poisoning appeared on the second scrape in under 24 hours.
- **Fair rent** (`flatprice/analysis/fair_price.py`): a log-linear regression with these inputs: size, rooms, distance to the centre and to the lake, furnished/balcony/parking/elevator, title keywords (lake view, terrace/attic, renovated/new, garden), ground or high floor, utilities stated, age bucket, and area effects shrunk towards the overall mean. It is blended with a **comparables** estimate: the median size-adjusted rent of the 8 most similar nearby listings. Every listing's estimate is **out-of-fold** (5-fold CV), so a listing never helps price itself. Lease takeovers (*subentrante*) and short-term stays are tagged as `listing_kind`, kept out of training, and labelled in the UI. Listings without m² use a fallback model and are marked `≈` (low confidence).
- **Uncertainty**: `fair_sigma_log` is the typical error of log(fair rent) for that kind of estimate. It is about 0.11 for blended estimates with m² and about 0.25 without m². To get it, the CV error is split into a listing-level part τ² (the "true deal" spread) and an estimation-error part, by comparing the regression with the comparables (Grubbs' method-comparison estimator). The UI shows it as `fair ± CHF` and as a model range of fair × e^±σ.
- **Deal %**: the raw `deal_pct` = rent / fair − 1. Verdicts use the **shrunk** deal (empirical Bayes): `k = τ² / (τ² + σ²)` and `deal_pct_adj = exp(k · ln(rent / fair)) − 1`, where τ² = max(var(ln(rent / fair)) − mean(σ²), 0.0025). Uncertain estimates shrink towards 0, and confident ones barely move. `p_below_fair = Φ(−ln(rent / fair) / σ)` is the chance the rent is below the true fair rent.
- **Verdict** (on the shrunk deal including your tax, `deal_pct_adj_eff`): Great ≤ −20% *and* at least 80% chance below fair (otherwise Good); Good −20…−8%; Fair ±8%; Pricey +8…+20%; Overpriced > +20%. The headline saving is the shrunk one, fair × (1 − e^{k · ln(eff / fair)}). The tooltip shows the raw saving, the model range and the number of comparables.
- **Tax**: in Ticino, income and wealth tax equal the cantonal base tax × (cantonal coefficient + the municipality's *moltiplicatore*). `tax_delta_month` is your monthly tax difference compared with a reference municipality (Lugano by default). For rentals `effective_price` = rent + tax delta.
- **History**: every scrape stores each flat's price, so the site shows days on market, the signed price change since the flat was first seen (`price_change_pct`, "Listed" column; increases too) and, in the map popup, a price-history step chart with a list of every price. `price_history` keeps only the change points and the latest sighting. Only price drops feed the score (*Price drop*).
- **Delisted flats**: a flat is *active* only if the latest run of its search found it; otherwise it is delisted at once, also when that search was blocked or failed midway. Delisted flats keep their row and history in the database but are not modelled or published. Runs that failed entirely (zero listings) are ignored, and a run that covers only some searches (`--portal`, `--search`) does not delist the others.
- **Score**: a weighted mix of the components' percentiles. *Value* is the shrunk deal on the plain rent; the tax effect has its own *Tax* component, so it is not counted twice. A component that is the same for every listing (for example, price drops before any history exists) is dropped and the other weights are renormalised. The site recomputes the tax, effective rent, shrunk deal, chance below fair, verdict and score in the browser when you change your tax profile or the weights. `web/score.js` and `web/deal.js` mirror `flatprice/analysis/score.py`, and `tests/js/parity.test.mjs` checks that they agree.
- **Estimate tab** (`estimate.html`): describe a flat that is not listed (location by address search or a tap on the map, m², rooms, floor, year, features) and get what the model expects it to rent or sell for. `flatprice/analysis/estimate.py` packs the fitted model into a small *model card* shipped in `data.json` / `data_buy.json` (coefficients of the m² and rooms-only classes, error σ, listing-level spread τ², blend weight, comparables parameters, Lugano quarters). `web/estimate.js` reruns it in the browser: municipality, quarter and distances from the point, the hedonic regression, the median of up to 8 nearby comparable listings resized to the flat, and the blend. It shows the fair price with its model error (± σ) and the market range for flats like this one, 50% and 80% of exp(log fair ± z·√(σ² + τ²)), plus the comparables, the estimated rent and gross yield for a sale, and the tax delta of the municipality. `estimate.py` is the reference implementation; `scripts/make_estimate_fixture.py` writes `tests/fixtures/estimate_parity.json`, which pytest and the JS tests both check, so the two cannot drift apart. Address search calls OpenStreetMap Nominatim from the visitor's browser, only when they press Find.
- **Model check**: `uv run python scripts/eval_model.py` prints the cross-validated error of the old method and of each model variant.
- **Flats for sale** (searches with `offer_type: buy`): the same pipeline runs a second time on sale listings only, and rentals and sales are never mixed (not in dedup, the model or the comparables). Both offer types share one asking-price field, `price` (rentals: gross rent, CHF/month; sales: price, CHF), so the store, the data-quality rules and dedup treat them alike (`listings.offer_type` tells them apart). Everything that differs per offer type (plausibility bounds, scam threshold, whether the tax is added to the price, data file, default weights) is one `OfferProfile` in `flatprice/offers.py`, mirrored for the site in `web/offers.js`. Differences from rentals:
  - *Fair price*: the hedonic + comparables model above, fit on log(price) of the sale listings. Cleaning uses price bounds (CHF 50k–30M, CHF 1,500–40,000/m²) and at most 10 rooms. Ads for bare ownership, usufruct, life annuities or auctions are tagged `encumbered` and kept out of training.
  - *Estimated rent and yield*: the rent model, fit on the active rentals, predicts each flat's monthly gross rent (`est_rent_month`); `gross_yield_pct` = 12 × estimated rent / price.
  - *Tax*: a monthly tax delta cannot be added to a price, so the verdict compares the price with the fair price only. The tax still counts through the *Tax* component. Owner-specific taxes (imputed rental value, mortgage interest, property tax) are not modelled.
  - *Score*: weights from `scoring_buy` in `config.yaml`, with an extra *Yield* component (higher gross yield is better). Savings are one-off CHF amounts.
  - The site gets `data_buy.json` next to `data.json`. An offer type with no usable listings gets no data file, and the switch is hidden.

## Usage

```bash
uv sync
uv run playwright install chrome        # if Google Chrome is not installed
uv run flatprice seed old/homegate_listings.csv   # optional: import old data
uv run flatprice seed old/homegate_buy.csv        # optional: old sale ads (houses skipped, labels get a "buy-" prefix)
uv run flatprice scrape                 # opens a visible Chrome window (DataDome) for homegate
uv run flatprice scrape --portal flatfox   # only Flatfox searches: plain HTTP, no browser
uv run flatprice scrape --portal tutti     # only tutti.ch searches: plain HTTP, no browser
uv run flatprice analyze --top 20
uv run flatprice analyze --buy --top 20   # flats for sale
uv run flatprice quality                # recompute data-quality flags and report (perturbed homegate data)
uv run flatprice build && uv run flatprice serve   # http://127.0.0.1:8000
uv run flatprice run                    # scrape + build + vacuum (daily job)
```

The same tasks are in the `justfile` (`just` lists them), e.g. `just scrape-buy`, `just site`, `just test`. `just db-pull` downloads the production database from the `data` branch; `just db-push` uploads the local one there, and refuses if the `data` branch moved since the pull or if the code on `main` does not know the database's schema version yet.

Edit `config.yaml` to change the searches (`offer_type: buy` for flats for sale), the default tax profile, or the scoring weights (`scoring` for rentals, `scoring_buy` for sales).

## Daily GitHub Action

Two scheduled workflows share one database: `.github/workflows/daily-rent.yml` scrapes rentals at 05:00 UTC and `daily-buy.yml` scrapes flats for sale at 17:00 UTC. You can also start either one by hand. Both call the reusable `scrape.yml` and share the `data-db` concurrency group, so they never write the database at the same time. Each run:

1. Restores `flatprice.db` from the orphan `data` branch. The first run creates that branch.
2. Runs `xvfb-run uv run flatprice run --offer rent|buy`, which uses headful Chrome on a virtual display. Listings of the other offer type are untouched (delisting is per search).
3. Commits the database back to `data` and deploys `dist/` to GitHub Pages.

Setup: Settings → Pages → Source: **GitHub Actions**.

If any search fails, the run continues with the others. If zero listings are scraped, the job fails and the current site stays up. Screenshots of blocked pages are uploaded as the `debug-rent` / `debug-buy` artifact.

**If DataDome blocks GitHub's IPs**, you have two options:
- Add a `PROXY_URL` secret (`http://user:pass@host:port`, ideally a residential proxy). Only the browser (homegate) uses it; flatfox and tutti go direct (`FLATFOX_PROXY_URL` if flatfox ever needs one). To keep paid traffic low the browser loads no images and blocks fonts, media and trackers (`scrape.block_resources`, `blocked_url_patterns`) without disabling its HTTP cache, the Chrome profile (cookies + cache) is kept between CI runs, and after `scrape.max_blocked_searches` blocked searches in a row a portal's remaining searches are skipped. Each run logs the browser traffic per search and in total (`browser traffic X MB`).
- Set the repo variable `RUNNER=self-hosted` and register a self-hosted runner (any machine with Chrome).

## Adding a portal

1. Create `flatprice/portals/<name>.py` with a class that implements `Portal` (`flatprice/portals/base.py`):
   - `needs_browser`: `True` to get the shared Playwright page, `False` for HTTP-only adapters (they get `page=None`; see `flatfox.py`). HTTP-only adapters subclass `PoliteClient` (`portals/http.py`: pacing, retries, block detection) and can use `municipality_regions` / `passes_filters` (`portals/common.py`) to search by municipality polygon and filter client-side.
   - `build_url(spec)` translates a `SearchSpec` into the portal's search URL.
   - `scrape(page, spec, cfg)` paginates and yields canonical `Listing` objects.
   - Raise `BlockedError` when anti-bot protection blocks the page.
   - If the portal knows the flat's id on another portal, set `Listing.alt_ids = {"<portal>": "<id>"}` so dedup can link them.
2. Register the class in `flatprice/portals/registry.py`.
3. Add searches with `portal: <name>` in `config.yaml`.
4. Add a normalizer test with a saved payload fixture in `tests/fixtures/`.

Everything after the store is portal-agnostic.

## Adding a canton

Add `flatprice/tax/data/<canton>_<year>.json`, using the same schema as `ti_*.json`, and the municipality polygons to `data/geo/`. The JS mirror (`web/tax.js`) reads the same JSON.

## Layout

| Path | Role |
|---|---|
| `flatprice/portals/` | portal adapters (homegate, flatfox, tutti) + registry; `http.py` (polite client for HTTP-only portals), `common.py` (filters, municipality regions), `adtext.py` (facts read from free ad text) |
| `flatprice/dedup.py` | collapses the same flat listed on several portals |
| `flatprice/browser.py` | shared headful Chrome session, proxy, debug captures |
| `flatprice/store.py` | SQLite history (schema v3: per-observation snapshot + quality flag) |
| `flatprice/quality.py` | data-quality rules against perturbed portal data |
| `flatprice/geo.py` | municipality (point-in-polygon), Lugano quarters, distances |
| `flatprice/tax/` | tax engine + tariff/multiplier JSON |
| `flatprice/analysis/` | cleaning, fair-rent model, scoring, pipeline |
| `flatprice/site/build.py` | writes `dist/` |
| `web/` | static app (Leaflet + vanilla JS) |
| `web/i18n.js`, `web/locales/` | interface languages: `t("English text")` looks up the page language's dictionary (`locales/<code>/`, one file per page + `common.js` + `data.js`, loaded only when needed); per-offer texts live in `web/offers.js` `text`; `tests/js/i18n.test.mjs` fails on any text without a translation |
| `old/` | original one-off scripts and data |
