# Architecture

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

Everything after the store is portal-agnostic.

## Rentals and sales

The pipeline runs once for rentals and once for flats for sale (searches with `offer_type: buy`). The two are never mixed. The site has a Rent / Buy switch: `index.html` shows rentals, `index.html?mode=buy` shows sales. See [Flats for sale](model.md#flats-for-sale) for what differs.

## Page of one flat

Every published flat has a page to share, `flat/<rent|buy>/<key>.html`, e.g. `flat/buy/homegate-4003641104.html`. "Details" in the list and in the map popup opens it; the popup itself is a short summary (verdict, price against the estimate, score, key figures). The build writes them from `web/flat.html` (`flatprice/site/flat_pages.py`), with title, description and photo for link previews in chat apps.

- It shows the price on a scale with the estimate and the comparables, what the flat takes to rent or buy (`web/costs.js`, usual Swiss rules of thumb), median asking prices around it, a map, the ad's history, the score, the tax and other good deals nearby.
- Local medians and the other deals are computed by the build from the flats listed that day; places with fewer than 5 flats get no median.
- Figures use the default tax profile of `config.yaml`, not the viewer's, so everyone reads the same page and the link carries no personal data.
- A flat listed on several portals has a page under each ad's key.
- When a flat is delisted its page goes away with the next build, and the link shows `404.html`.

## Setup

Needs [uv](https://docs.astral.sh/uv/) and Google Chrome.

```bash
uv sync
uv run playwright install chrome   # if Google Chrome is not installed
```

Edit [config.yaml](../config.yaml) to change the searches, the default tax profile or the scoring weights.

## Commands

Scraping homegate opens a visible Chrome window.

```bash
uv run flatprice scrape                    # all searches
uv run flatprice scrape --portal flatfox   # one portal; flatfox and tutti need no browser
uv run flatprice analyze --top 20          # best rentals
uv run flatprice analyze --buy --top 20    # best flats for sale
uv run flatprice quality                   # recompute data-quality flags and report
uv run flatprice build                     # write dist/
uv run flatprice serve                     # http://127.0.0.1:8000
uv run flatprice run                       # scrape + build + vacuum (daily job)
```

To import old data (optional):

```bash
uv run flatprice seed old/homegate_listings.csv
uv run flatprice seed old/homegate_buy.csv   # sale ads; houses skipped, labels get a "buy-" prefix
```

`just` has shortcuts for most of these, e.g. `just scrape-buy`, `just site`, `just test`.

## Price history

Every scrape stores each flat's price. The site shows:

- days on market
- the signed price change since the flat was first seen (`price_change_pct`, "Listed" column), increases included
- a price-history step chart with a list of every price, on the page of the flat

`price_history` keeps only the change points and the latest sighting. Only price drops feed the optional *Price drop* weight of the score.

## Delisted flats

A flat is *active* only if the latest run of its search found it. Otherwise it is delisted at once, even when that search was blocked or failed midway.

- Delisted flats keep their row and history in the database, but are not modelled or published.
- Runs that failed entirely (zero listings) are ignored.
- A run that covers only some searches (`--portal`, `--search`) does not delist the others.

## Code layout

| Path | Role |
|---|---|
| `flatprice/portals/` | portal adapters (homegate, flatfox, tutti) and registry |
| `flatprice/portals/http.py` | polite client for HTTP-only portals |
| `flatprice/portals/common.py` | filters, municipality regions |
| `flatprice/portals/adtext.py` | facts read from free ad text |
| `flatprice/dedup.py` | collapses the same flat listed on several portals |
| `flatprice/browser.py` | shared headful Chrome session, proxy, debug captures |
| `flatprice/store.py` | SQLite history (schema v3: per-observation snapshot + quality flag) |
| `flatprice/quality.py` | data-quality rules against perturbed portal data |
| `flatprice/geo.py` | municipality (point-in-polygon), Lugano quarters, distances |
| `flatprice/offers.py` | what differs between rentals and sales |
| `flatprice/tax/` | tax engine, tariff and multiplier JSON |
| `flatprice/analysis/` | same-flat matching, cleaning, fair-price model, scoring, open questions, pipeline |
| `flatprice/site/build.py` | writes `dist/` |
| `flatprice/site/flat_pages.py` | writes the page of each flat |
| `web/` | static app (Leaflet + vanilla JS) |
| `web/i18n.js`, `web/locales/` | interface languages, see below |
| `old/` | original one-off scripts and data |

## Interface languages

`t("English text")` looks up the page language's dictionary. Dictionaries live in `web/locales/<code>/`: one file per page, plus `common.js` and `data.js`, loaded only when needed. Texts that differ between rentals and sales live in `text` in `web/offers.js`. `tests/js/i18n.test.mjs` fails on any text without a translation.
