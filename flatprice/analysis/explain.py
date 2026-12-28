"""Why a price can or cannot be trusted: open questions ("checks") and supporting facts ("pros").

The verdict (flatprice.analysis.score) is a pure price signal: how far the asking
price is from the fair price. It cannot tell a bargain from a wrong size, a flat
filed under the wrong town or a net rent shown as gross. The codes below say so,
per listing. A check is something to clear up before believing the price; it is
not a statement that the ad is wrong. `n_checks` feeds the "evidence" component
of the score.

Nothing here depends on the viewer (tax profile, weights), so the site ships the
lists and does not recompute them. Every input column is optional: without it
(or with a missing value) the codes that need it are simply not given, neither
as a check nor as a pro.

Notation: price P, fair price F, z = ln(P / F) / price_sigma_log (score.py).
"At least 10% above the price" means estimate >= 1.10 * P; "at least 10% below"
means a ratio <= 0.90.

Checks (CHECKS, in this order)
  costs_unclear      rent only: price_basis "unknown", i.e. the ad gives one figure
                     and it may be the net rent
  loc_approx         the map point is a town / postcode centre, not the address
  place_conflict     the ad names another municipality than the assigned one
  place_remote       in Val Colla: too few ads there, so it is priced like nearer villages
  no_size            living space missing
  rooms_conflict     stated rooms and title differ
  size_dependent     cheap (z <= -Z_GOOD), but the estimate that ignores the stated
                     m2 (fair_price_no_size) is less than 10% above the price
  wording_dependent  the same with fair_price_plain_words, the estimate without the
                     advertiser's luxury / lakefront / pool words
  comps_spread       the comparables disagree: comps_spread in the top third
  methods_disagree   |ln(hedonic_price / comps_price)| in the top fifth
  unusual            few flats like it to learn from: size in the top 2.5%, 6.5+ rooms,
                     or fewer than 3 comparables
  building_low       2+ other flats in the building, on average 10%+ below the
                     model: the building is cheap, not (only) this flat
  too_cheap          z < -2.5: more often an error or a condition than a bargain
  takeover           lease takeover: the landlord must accept you, dates are fixed
  investment         sales advertised as an investment or as let
  needs_work         the title says to renovate, or basement / attic room
  relisted           3+ earlier ads of this flat on the same portal

Pros (PROS)
  both_below      regression and comparables are both at least 10% above the price
  below_building  the flat is at least 10% further below the model than the other
                  flats of its building are on average
  price_cut       the price was cut by 3% or more
  costs_known     rent only: gross and net rent are both given
  exact_address   the map point is the flat's own

The relative thresholds are quantiles over the reference listings (regular,
scorable) of the offer type, because the same spread is ordinary for sales and
unusual for rentals. They are returned so that the site can state them.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

Z_GOOD = 0.6745  # half of the listings lie within +-Z_GOOD (score.verdict_for)
Z_TOO_CHEAP = -2.5
MARGIN = 0.10  # "at least 10%" in the rules above
SPREAD_QUANTILE = 2 / 3
METHODS_QUANTILE = 0.80
UNUSUAL_SIZE_QUANTILE = 0.975
UNUSUAL_ROOMS = 6.5
UNUSUAL_MIN_COMPS = 3
BUILDING_MIN_N = 2
PRICE_CUT_PCT = 3.0
RELISTED_MIN = 3
FEW_CHECKS = 1  # "few open questions" (mirrored in web/deal.js)

CHECKS = (
    "costs_unclear", "loc_approx", "place_conflict", "place_remote", "no_size", "rooms_conflict",
    "size_dependent", "wording_dependent", "comps_spread", "methods_disagree", "unusual", "building_low", "too_cheap", "takeover",
    "investment", "needs_work", "relisted",
)
PROS = ("both_below", "below_building", "price_cut", "costs_known", "exact_address")

# Title words (lower-cased; Italian / German / English).
# "anlage" alone is left out: "Wohnanlage" is a residential complex.
INVESTMENT_RE = (
    r"\ba reddito|da reddito|affittat[oaie]\b|\blocat[oaie]\b|vermietet|rendite|investiment|kapitalanlage|"
    r"\binvestment|\brented\b"
)
NEEDS_WORK_RE = (
    r"da ristruttur|da rinnovar|da riattare|da risanare|da rimodernare|renovationsbed|renovierungsbed|sanierungsbed|"
    r"to renovate|needs renovation|seminterrat|sottotetto|mansard|souterrain|basement"
)


def numeric(df: pd.DataFrame, name: str) -> pd.Series:
    """Column as floats; all NaN when it is absent."""
    if name in df.columns:
        return pd.to_numeric(df[name], errors="coerce").astype(float)
    return pd.Series(np.nan, index=df.index)


def _is(df: pd.DataFrame, name: str, value) -> pd.Series:
    """True where the column holds `value`; False for anything else, missing included."""
    if name not in df.columns:
        return pd.Series(False, index=df.index)
    return df[name].map(lambda v: bool(pd.notna(v) and v == value)).astype(bool)


def _lower(df: pd.DataFrame, name: str) -> pd.Series:
    """Text column in lower case; "" where it is missing."""
    if name not in df.columns:
        return pd.Series("", index=df.index, dtype=object)
    return df[name].map(lambda v: v.lower() if isinstance(v, str) else "").astype(str)


def _title_has(df: pd.DataFrame, pattern: str) -> pd.Series:
    return _lower(df, "title").str.contains(pattern, regex=True)


def _quantile(values: pd.Series, reference: pd.Series, q: float) -> float | None:
    v = values[reference & np.isfinite(values)]
    return float(v.quantile(q)) if len(v) else None


def _above(values: pd.Series, limit: float | None) -> pd.Series:
    """True where a value exceeds `limit`; nowhere without one."""
    return values > (np.inf if limit is None else limit)


def _lists(flags: dict[str, pd.Series], order: tuple[str, ...], index: pd.Index) -> pd.Series:
    """One list of codes per row, in the order of `order`."""
    codes = [c for c in order if c in flags]
    if not codes:
        return pd.Series([[] for _ in index], index=index, dtype=object)
    hit = np.column_stack([flags[c].to_numpy(bool) for c in codes])
    return pd.Series([[c for c, h in zip(codes, row) if h] for row in hit], index=index, dtype=object)


def explain(df: pd.DataFrame, offer_type: str, reference: pd.Series) -> tuple[pd.DataFrame, dict]:
    """Add checks, pros (lists of codes) and n_checks. Expects deal_z and log_ratio
    from score.deal_fields; `reference` marks the rows the relative thresholds
    are taken from. Returns (df, thresholds)."""
    df = df.copy()
    rent = offer_type == "rent"
    price = numeric(df, "price").where(lambda s: s > 0)
    z = numeric(df, "deal_z")
    cheap = z <= -Z_GOOD
    hedonic = numeric(df, "hedonic_price").where(lambda s: s > 0)
    comps = numeric(df, "comps_price").where(lambda s: s > 0)
    spread = numeric(df, "comps_spread")
    gap = np.log(hedonic / comps).abs()
    spread_max = _quantile(spread, reference, SPREAD_QUANTILE)
    gap_max = _quantile(gap, reference, METHODS_QUANTILE)
    size = numeric(df, "living_space_m2")
    size_max = _quantile(size, reference, UNUSUAL_SIZE_QUANTILE)
    building_n = numeric(df, "building_n")
    building_dev = numeric(df, "building_dev_log")
    below = np.log(1 - MARGIN)
    high = (1 + MARGIN) * price  # an estimate from here on is "at least 10% above the price"

    checks = {
        "loc_approx": _is(df, "loc_approx", True),
        "place_conflict": _lower(df, "place_conflict").str.strip() != "",
        "place_remote": _is(df, "place_remote", True),
        "no_size": size.isna() & ("living_space_m2" in df.columns),
        "rooms_conflict": _is(df, "rooms_conflict", True),
        "size_dependent": cheap & (numeric(df, "fair_price_no_size") < high),
        "wording_dependent": cheap & (numeric(df, "fair_price_plain_words") < high),
        "comps_spread": _above(spread, spread_max),
        "methods_disagree": _above(gap, gap_max),
        "unusual": _above(size, size_max) | (numeric(df, "rooms") >= UNUSUAL_ROOMS)
        | (numeric(df, "n_comps") < UNUSUAL_MIN_COMPS),
        "building_low": (building_n >= BUILDING_MIN_N) & (building_dev <= below),
        "too_cheap": z < Z_TOO_CHEAP,
        "takeover": _is(df, "listing_kind", "takeover"),
        "needs_work": _title_has(df, NEEDS_WORK_RE),
        "relisted": numeric(df, "n_relists") >= RELISTED_MIN,
    }
    pros = {
        "both_below": (hedonic >= high) & (comps >= high),
        "below_building": (building_n >= 1) & (numeric(df, "log_ratio") - building_dev <= below),
        "price_cut": numeric(df, "price_drop_pct") >= PRICE_CUT_PCT,
        "exact_address": _is(df, "loc_approx", False),
    }
    if rent:
        checks["costs_unclear"] = _is(df, "price_basis", "unknown")
        pros["costs_known"] = _is(df, "price_basis", "split")
    else:
        checks["investment"] = _title_has(df, INVESTMENT_RE)

    df["checks"] = _lists(checks, CHECKS, df.index)
    df["pros"] = _lists(pros, PROS, df.index)
    df["n_checks"] = df["checks"].map(len).astype(int)
    return df, {"comps_spread_max": spread_max, "methods_gap_max": gap_max, "size_max": size_max,
                "few_checks": FEW_CHECKS, "margin": MARGIN, "too_cheap_z": Z_TOO_CHEAP}
