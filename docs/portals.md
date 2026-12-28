# Portals

| Portal | Method | Browser |
|---|---|---|
| homegate | scrapes the result pages | headful Chrome (DataDome) |
| flatfox | public JSON API | no |
| tutti | GraphQL API of the web app | no |

The browser is launched only if a configured search needs it.

## homegate

Do not run homegate scrapes back to back. Doing so has triggered manipulated prices, see [Data quality](data-quality.md).

## flatfox

- Municipality polygons from `data/geo/` are queried as map pins. The bounding box is split as a quadtree, because the API returns at most 400 pins per call.
- Pins outside the polygon are dropped, and details are fetched 100 at a time.
- Searching the whole polygon means `flatfox-lugano` also covers quarters such as Pregassona, Viganello and Breganzona, which homegate's `luogo-lugano` search misses.

## tutti

- Fetches tutti's own ads in Ticino once per run and offer type, then keeps those inside each search's municipality polygons. Homegate ads that tutti re-publishes are skipped.
- Most rentals there are from private landlords and are on no other portal we scrape.
- Ads are free text with few fields. The adapter (`flatprice/portals/tutti.py`) reads utilities, balcony, elevator, parking, pets, furnished, floor and lease takeovers from the ad text.
- Reposts of the same flat are collapsed.
- Ads whose map point is not the flat's are dropped. An ad without a street address sits at the centroid of the postcode the seller picked, which for agencies is often their office's.

## Duplicates across portals

One flat is often on several portals (Flatfox syndicates many homegate ads). `flatprice/dedup.py` collapses listings before cleaning and modelling if one of these holds:

- a listing's `alt_ids` names another stored listing (Flatfox's `smg_id` is the homegate id),
- for cross-portal pairs without ids: they are less than 40 m apart, have the same rooms, m² within ±5% (or both missing) and gross rent within ±3%, or
- at any distance (portals use different fallback points): same rooms, m² and price, plus the same distinctive title or numbered street, and each ad has only one such partner, or
- also within one portal: the ads were recognised as the same flat (`flatprice/analysis/identity.py`) and have the same price, rooms and m², no conflicting floor, and the same floor, title or street.

In the price comparison, one copy's rent may also match the other's *net* rent: some portals show the net rent as the only figure. The kept row then takes gross and net from the copy that states both.

The kept row is the active one with the most complete data (ties: homegate, flatfox, tutti, then key). It carries `sources` (every ad with its portal, link and rent), `n_sources`, the earliest `first_seen` and the longest `days_on_market`.

The site shows one badge per portal, lists every ad with its price on the page of the flat ("cheaper on flatfox"), and has a portal filter.

## Adding a portal

1. Create `flatprice/portals/<name>.py` with a class that implements `Portal` (`flatprice/portals/base.py`):
   - `needs_browser`: `True` to get the shared Playwright page, `False` for HTTP-only adapters (they get `page=None`; see `flatfox.py`).
   - `build_url(spec)` translates a `SearchSpec` into the portal's search URL.
   - `scrape(page, spec, cfg)` paginates and yields canonical `Listing` objects.
   - Raise `BlockedError` when anti-bot protection blocks the page.
   - If the portal knows the flat's id on another portal, set `Listing.alt_ids = {"<portal>": "<id>"}` so dedup can link them.
2. Register the class in `flatprice/portals/registry.py`.
3. Add searches with `portal: <name>` in `config.yaml`.
4. Add a normalizer test with a saved payload fixture in `tests/fixtures/`.

HTTP-only adapters subclass `PoliteClient` (`portals/http.py`: pacing, retries, block detection). They can use `municipality_regions` and `passes_filters` (`portals/common.py`) to search by municipality polygon and filter client-side.
