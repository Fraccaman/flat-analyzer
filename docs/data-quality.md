# Data quality

Homegate's anti-bot system (DataDome) has been seen serving manipulated data to clients it suspects are bots. `flatprice/quality.py` detects this and keeps the bad values out.

**Do not run homegate scrapes back to back.** The manipulation appeared on the second scrape in under 24 hours.

## What happened

On 2026-11-21 one whole result page (Lugano page 7) and one whole search (Sorengo) came back with every listing changed:

- gross rent ×1.366, rounded to CHF 10
- one more room, also in the title ("3.5 locali" → "4.5 locali")
- m² inflated by 12–36%
- net rent dropped

Flatfox's copies of the same ads kept the original values.

## Rules

Every observation stores a snapshot (rent, rooms, m², title, result page) and a `flag`: NULL means trusted, otherwise it holds the reasons.

| Flag | Meaning |
|---|---|
| `ratio_1366` | Rent vs the previous trusted observation is close to a configured ratio (`quality.poison_ratios`, ±0.6% plus CHF 5 of rounding). On the inverse ratio the *earlier*, higher observations are flagged, because the manipulation has only ever inflated prices. |
| `rooms_jump` | Rooms changed by ±1 together with a rent change. |
| `net_dropped` | The net rent disappeared while the rent rose. |
| `xportal_mismatch` | The Flatfox copy (`smg_id` = homegate id), observed within 3 days, differs by more than 3% in rent, or in rooms. Flatfox is trusted and never flagged. |
| `page_poisoned` | A new listing with nothing to compare against, on a result page whose other observations are mostly flagged. |

Rules run after every scrape. To recompute all flags on demand, run `uv run flatprice quality`: it stores `runs.n_flagged` and prints counts by rule and by run. Add `--show` to list the affected listings.

## What flags do

- **Listing fields**: a flagged observation never overwrites them.
- **Bad runs**: if more than `quality.max_flagged_share` (30%) of a run is flagged, its observations are kept (flagged) but no listing fields are updated. `flatprice scrape` and `run` exit with code 2, so the site is not rebuilt.
- **Current values**: `load_frame` takes them from the latest trusted observation, and computes `first_price`, price drop and days on market from trusted observations only. It also adds `price_observed`, `data_flag`, `n_flagged_obs`, `data_corrected` and `data_suspect`.
- **Listings also on Flatfox**: a disagreeing homegate copy takes Flatfox's rent, rooms, m² and title (`data_corrected = "flatfox"`). Both ads stay in `sources` with their own prices. The flagged one is marked "price looks manipulated" and ignored for "cheaper on".
- **Listings with no trusted data**: rows known only from flagged observations (no trusted rent or size, no Flatfox twin) are `data_suspect`. They are kept out of training, comparables and scoring, but still listed with a "⚠ data may be wrong" badge and no verdict.

The site header shows how many prices were corrected.

## Repairs before the model

Honest ads can mislead too. `flatprice/analysis/identity.py`, `flatprice/dedup.py` and `flatprice/geo.py` repair or label these cases before deduplication and modelling:

- **Net rent shown as gross**: when another copy of the ad states both, the listing takes its gross rent (`data_corrected = "gross_from_twin"`). A Flatfox copy never replaces a gross rent with a net one. Without such a copy, `price_basis` is `unknown` and the site says that utilities may come on top.
- **Room count**: taken from the title when it states exactly one ("3.5 locali").
- **Fallback map points**: ads without an address sit on a town or postcode centre. They are marked `loc_approx`; if the ad's locality names another municipality, that one is used for area and tax.
- **Reposts**: an ad that returns under a new id within 45 days keeps its first date (`n_relists`).
- **`flat_id`**: groups all ads of one flat, so that a flat's own copies never serve as its comparables or as its training data.
