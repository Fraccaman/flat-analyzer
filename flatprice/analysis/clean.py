"""Cleaning of the Store frame before modelling.

Ported from old/analyze_flats.py `load()` (rent mode) with a few improvements:
categories normalisation, conservative removal of non-residential ads, and
size sanity driven by the CHF/m2 plausibility check.
"""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pandas as pd

from flatprice.dedup import to_bool
from flatprice.offers import profile

SIZE_BOUNDS = (12.0, 400.0)  # plausible living space, m2
LARGE_SIZE_MAX = 600.0  # accepted up to here when the price per m2 is plausible
# With this many m2 per room the size is credible, so an implausibly low price per m2
# points at the price (a flat for sale at CHF 150,000 with 4.5 rooms and 115 m2).
M2_PER_ROOM_BOUNDS = (12.0, 60.0)

FURNISHED_RE = r"arredat|ammobiliat|furnish|möbliert|moebliert|meubl"
UNFURNISHED_RE = (
    r"\b(?:non|not|nicht|senza)[\s-]+(?:completamente\s+)?(?:arredat|ammobiliat|furnish|möbliert|moebliert|meubl)\w*|"
    r"\bun(?:furnish|möbliert|moebliert)\w*"
)
FEATURE_COLS = ["is_furnished", "has_balcony", "has_parking", "has_elevator", "pets_allowed"]

# A listing is dropped only if it HAS categories and EVERY one of them looks
# non-residential (parking slots, garages, shops, offices, ...).
NON_RESIDENTIAL_RE = (
    r"PARK|GARAGE|COMMERCIAL|OFFICE|SHOP|RETAIL|INDUSTR|WAREHOUSE|STORAGE|"
    r"GASTRO|RESTAURANT|HOTEL|PLOT|LAND|AGRICULT|WORKSHOP|HOBBY|ADVERTIS|PRACTICE"
)


def _to_list(v: Any) -> list[str]:
    if v is None:
        return []
    if isinstance(v, float) and np.isnan(v):
        return []
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return []
        try:
            parsed = json.loads(s)
        except (ValueError, TypeError):
            parsed = s.split(",")
        v = parsed if isinstance(parsed, list) else [parsed]
    if isinstance(v, (list, tuple, set, np.ndarray, pd.Series)):
        return [str(x).strip().upper() for x in v if x is not None and str(x).strip()]
    return [str(v).strip().upper()]


def is_non_residential(categories: list[str]) -> bool:
    import re

    if not categories:
        return False
    return all(re.search(NON_RESIDENTIAL_RE, c) for c in categories)


def clean(df: pd.DataFrame, active_only: bool = True, offer_type: str = "rent") -> pd.DataFrame:
    """Return a cleaned copy of the Store frame.

    Price, price-per-m2 and rooms bounds come from the offer type's profile
    (flatprice.offers).

    - keeps only `active` rows (if `active_only` and the column exists)
    - price falls back to price_net when missing (`price_imputed` = True)
    - drops rows with price outside price_bounds
    - living_space_m2 outside SIZE_BOUNDS -> NaN (up to LARGE_SIZE_MAX is kept when
      the price per m2 is within rate_bounds); rooms outside rooms_bounds, or a
      price per room below room_rate_min -> NaN
    - chf_per_m2 = price / m2; if outside rate_bounds both chf_per_m2
      and living_space_m2 are set to NaN (the size is implausible for the rent).
      Exception, sales only: below rate_bounds with a normal size per room
      (M2_PER_ROOM_BOUNDS) the price is the suspect, so the size stays and the
      row is marked data_suspect (not trained on, not scored). Rentals are left
      out: there it is a room advertised with the whole flat's size.
    - utilities_pct = (gross - net) / gross * 100 where gross > net
    - m2_per_room, chf_per_room
    - feature booleans normalised (None -> False); is_furnished OR title regex,
      and False when the title only says "unfurnished" / "non arredato"
    - categories normalised to an upper-case list; non-residential ads dropped
    """
    df = df.copy()
    if df.empty:
        return df.reset_index(drop=True)

    if active_only and "active" in df.columns:
        df = df[df["active"].map(to_bool)]

    for col in ["price", "price_net", "rooms", "living_space_m2", "latitude", "longitude",
                "year_built", "days_on_market", "price_drop_pct"]:
        if col not in df.columns:
            df[col] = np.nan
        df[col] = pd.to_numeric(df[col], errors="coerce")

    # Gross rent is the reference price; fall back to net when gross is missing.
    df["price_imputed"] = df["price"].isna() & df["price_net"].notna()
    df.loc[df["price_imputed"], "price"] = df.loc[df["price_imputed"], "price_net"]
    prof = profile(offer_type)
    df = df[df["price"].between(*prof.price_bounds)]

    size = df["living_space_m2"]
    large_ok = size.between(SIZE_BOUNDS[1], LARGE_SIZE_MAX) & (df["price"] / size).between(*prof.rate_bounds)
    df.loc[~size.between(*SIZE_BOUNDS) & ~large_ok, "living_space_m2"] = np.nan
    df.loc[~df["rooms"].between(*prof.rooms_bounds), "rooms"] = np.nan
    df.loc[df["price"] / df["rooms"] < prof.room_rate_min, "rooms"] = np.nan

    df["chf_per_m2"] = df["price"] / df["living_space_m2"]
    bad_rate = df["chf_per_m2"].notna() & ~df["chf_per_m2"].between(*prof.rate_bounds)
    if prof.is_buy:
        price_suspect = (df["chf_per_m2"] < prof.rate_bounds[0]) \
            & (df["living_space_m2"] / df["rooms"]).between(*M2_PER_ROOM_BOUNDS)
        suspect = df["data_suspect"].map(to_bool) if "data_suspect" in df.columns else False
        df["data_suspect"] = (price_suspect | suspect).astype(bool)
        bad_rate &= ~price_suspect
    df.loc[bad_rate, ["chf_per_m2", "living_space_m2"]] = np.nan

    both = df["price_net"].notna() & (df["price"] > df["price_net"])
    df["utilities_pct"] = np.nan
    df.loc[both, "utilities_pct"] = (df["price"] - df["price_net"]) / df["price"] * 100

    df["m2_per_room"] = df["living_space_m2"] / df["rooms"]
    df["chf_per_room"] = df["price"] / df["rooms"]

    for col in FEATURE_COLS:
        if col not in df.columns:
            df[col] = False
        df[col] = df[col].map(to_bool).astype(bool)
    title = df["title"] if "title" in df.columns else pd.Series("", index=df.index)
    title = title.fillna("").astype(str).str.lower()
    unfurnished = title.str.contains(UNFURNISHED_RE, regex=True)
    says_furnished = title.str.replace(UNFURNISHED_RE, " ", regex=True).str.contains(FURNISHED_RE, regex=True)
    df["is_furnished"] = (df["is_furnished"] & ~unfurnished) | says_furnished

    cats = df["categories"] if "categories" in df.columns else pd.Series([[]] * len(df), index=df.index)
    df["categories"] = [_to_list(v) for v in cats]
    df = df[~df["categories"].map(is_non_residential)]

    if "price_drop_pct" in df.columns:
        df["price_drop_pct"] = df["price_drop_pct"].clip(lower=0)

    return df.reset_index(drop=True)
