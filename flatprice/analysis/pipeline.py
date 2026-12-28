"""End-to-end analysis: Store frame -> scored listings + summary info.

Runs once per offer type. Rentals ("rent") are priced per month. Flats for sale
("buy", price = asking price in CHF) get a fair *price* from the same
hedonic + comparables model fit on sale listings, and an estimated monthly
rent from the rent model fit on the rentals (`est_rent_month`), which gives
the gross yield `gross_yield_pct` = 12 * est_rent_month / price * 100.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

from flatprice.analysis.clean import clean
from flatprice.analysis.fair_price import fit_fair_price
from flatprice.analysis.identity import annotate
from flatprice.analysis.score import score
from flatprice.dedup import to_bool
from flatprice.offers import OfferProfile, profile


def _jsonable(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        f = float(v)
        return None if math.isnan(f) or math.isinf(f) else f
    if isinstance(v, (np.bool_,)):
        return bool(v)
    if v is pd.NA:
        return None
    return v


def _records(df: pd.DataFrame) -> list[dict]:
    return [{k: _jsonable(v) for k, v in row.items()} for row in df.to_dict(orient="records")]


def _bfs_int(v) -> int | None:
    try:
        if v is None or pd.isna(v):
            return None
        return int(v)
    except (TypeError, ValueError):
        return None


def compute_tax(df: pd.DataFrame, config) -> tuple[pd.DataFrame, dict]:
    """Add tax_annual, tax_delta_month, tax_multiplier per row (computed once per
    unique municipality_bfs). Unknown/missing bfs -> NaN."""
    from flatprice.tax import engine  # lazy for monkeypatching

    tp = config.tax_profile
    profile = engine.TaxProfile(canton=tp.canton, filing=tp.filing,
                                taxable_income=tp.taxable_income, taxable_wealth=tp.taxable_wealth)
    ref = int(tp.reference_bfs)
    df = df.copy()
    bfs = df["municipality_bfs"] if "municipality_bfs" in df.columns else pd.Series(None, index=df.index)
    bfs_int = pd.Series([_bfs_int(v) for v in bfs], index=df.index, dtype=object)  # Int64.map gives pd.NA for None
    cache: dict[int, tuple[float, float, float]] = {}
    for b in sorted({b for b in bfs_int if b is not None}):
        try:
            res = engine.annual_tax(profile, b)
            total = float(res["total"])
            mult = res.get("multiplier", np.nan) if isinstance(res, dict) else np.nan
            delta = float(engine.tax_delta_month(profile, b, ref))
            cache[b] = (total, delta, float(mult) if mult is not None else np.nan)
        except (KeyError, ValueError):
            cache[b] = (np.nan, np.nan, np.nan)
    df["municipality_bfs"] = bfs_int.astype("Int64")
    df["tax_annual"] = bfs_int.map(lambda b: cache.get(b, (np.nan,) * 3)[0] if b is not None else np.nan).astype(float)
    df["tax_delta_month"] = bfs_int.map(lambda b: cache.get(b, (np.nan,) * 3)[1] if b is not None else np.nan).astype(float)
    df["tax_multiplier"] = bfs_int.map(lambda b: cache.get(b, (np.nan,) * 3)[2] if b is not None else np.nan).astype(float)

    ref_total = None
    try:
        ref_total = float(engine.annual_tax(profile, ref)["total"])
    except (KeyError, ValueError):
        pass
    return df, {"reference_bfs": ref, "reference_tax_annual": ref_total,
                "profile": {"canton": tp.canton, "filing": tp.filing,
                            "taxable_income": tp.taxable_income, "taxable_wealth": tp.taxable_wealth}}


def _group_stats(df: pd.DataFrame, by: list[str], prof: OfferProfile) -> list[dict]:
    d = df[df[by[0]].notna()]
    if d.empty:
        return []
    # the deal column describes the market the model prices: regular flats only
    clean_d = d.assign(_deal=d["deal_pct"].where(d["scorable"] & (d["listing_kind"] == "regular")))
    g = clean_d.groupby(by, dropna=False)
    price = "median_price" if prof.is_buy else "median_rent"
    cols = {
        "listings": g.size(),
        price: g["price"].median(),
        "median_chf_m2": g["chf_per_m2"].median(),
        "median_deal_pct": g["_deal"].median(),
    }
    if prof.is_buy and "gross_yield_pct" in d.columns:
        cols["median_yield_pct"] = g["gross_yield_pct"].median()
    cols["multiplier"] = g["tax_multiplier"].median()
    cols["tax_delta_month"] = g["tax_delta_month"].median()
    out = pd.DataFrame(cols).reset_index().sort_values("listings", ascending=False)
    for c in [price, "median_chf_m2", "median_deal_pct", "median_yield_pct", "tax_delta_month"]:
        if c in out.columns:
            out[c] = out[c].round(2 if c == "median_yield_pct" else 1)
    return _records(out)


def _of_type(frame: pd.DataFrame, offer_type: str) -> pd.DataFrame:
    if "offer_type" not in frame.columns:
        return frame if offer_type == "rent" else frame.iloc[0:0]
    return frame[frame["offer_type"].fillna("rent") == offer_type]


def _prepare(frame: pd.DataFrame, active_only: bool, offer_type: str) -> tuple[pd.DataFrame, dict, int]:
    """annotate -> active filter -> dedupe -> clean -> municipality / area. Returns (df, dedup_info, n_input).

    `frame` holds every row of the offer type: what is known about a flat or a point
    (flatprice.analysis.identity) is judged on all of them, delisted ones included."""
    from flatprice import geo  # lazy for monkeypatching
    from flatprice.dedup import dedupe, summary as dedup_summary

    n_input = int(len(frame))
    frame = annotate(frame)
    if active_only and "active" in frame.columns:
        frame = frame[frame["active"].map(to_bool)]
    deduped = dedupe(frame)
    dedup_info = dedup_summary(frame, deduped)
    df = clean(deduped, active_only=active_only, offer_type=offer_type)
    if df.empty:
        return df, dedup_info, n_input
    df["price_basis"] = None if profile(offer_type).is_buy else np.where(
        df["price_net"].notna() & (df["price"] > df["price_net"]), "split", "unknown")
    df = geo.assign_municipality(df)
    df["place_conflict"] = geo.place_conflict(df)
    if "loc_approx" in df.columns:
        df = geo.relocate_misplaced(df)
    df = geo.assign_area(df)
    for c in ["municipality_bfs", "municipality", "area", "dist_center_km"]:
        if c not in df.columns:
            df[c] = np.nan
    return df, dedup_info, n_input


def with_history(df: pd.DataFrame, frame: pd.DataFrame, offer_type: str, days: int) -> pd.DataFrame:
    """`df` (the prepared active listings) plus, marked ``_train_only``, the listings
    of `frame` delisted within `days` days of the newest sighting.

    They widen the fair-price model's training data and comparables pool but are
    never published. A delisted ad of a flat that is still listed (same
    ``flat_id``, often relisted under a new id) is left out: it adds nothing and
    would be that flat's own comparable.
    """
    df = df.assign(_train_only=False)
    if days <= 0 or df.empty or "active" not in frame.columns or "last_seen" not in frame.columns:
        return df
    frame = annotate(frame)
    inactive = frame[~frame["active"].map(to_bool)]
    seen = pd.to_datetime(frame["last_seen"], utc=True, errors="coerce")
    recent = pd.to_datetime(inactive["last_seen"], utc=True, errors="coerce") >= seen.max() - pd.Timedelta(days=days)
    inactive = inactive[recent.fillna(False).to_numpy()]
    if inactive.empty:
        return df
    hist, _, _ = _prepare(inactive, False, offer_type)
    if hist.empty:
        return df
    listed = set(frame.loc[frame["key"].isin(df["key"]), "flat_id"])
    hist = hist[~hist["flat_id"].isin(listed)]
    keep = [c for c in df.columns if c in hist.columns]
    return pd.concat([df, hist[keep].assign(_train_only=True)], ignore_index=True)


def _published(df: pd.DataFrame) -> pd.DataFrame:
    """Drop the train-only history rows of with_history (fit_fair_price keeps row order)."""
    return df[~df["_train_only"]].drop(columns="_train_only").reset_index(drop=True)


def estimate_rent(df: pd.DataFrame, rent_frame: pd.DataFrame | None, config,
                  active_only: bool = True) -> tuple[pd.DataFrame, dict]:
    """Estimated monthly gross rent of flats for sale (from the rent model fit on
    `rent_frame`) and their gross yield. Adds est_rent_month, est_rent_sigma_log,
    est_rent_confidence and gross_yield_pct (NaN without enough rentals)."""
    df = df.copy()
    for c in ["est_rent_month", "est_rent_sigma_log", "gross_yield_pct"]:
        df[c] = np.nan
    df["est_rent_confidence"] = None
    info: dict = {"n_rentals": 0}
    if rent_frame is None or rent_frame.empty or df.empty:
        return df, info
    rent_rows = _of_type(rent_frame, "rent")
    rents, _, _ = _prepare(rent_rows, active_only, "rent")
    info["n_rentals"] = int(len(rents))
    if rents.empty:
        return df, info
    rents = with_history(rents, rent_rows, "rent", config.scoring.history_days if active_only else 0)
    info["n_rentals_history"] = int(rents["_train_only"].sum())
    rents = rents.assign(_predict_only=False)
    targets = df.assign(price=np.nan, price_net=np.nan, chf_per_m2=np.nan, data_suspect=False,
                        _predict_only=True, _train_only=False)
    keep = [c for c in rents.columns if c in targets.columns]
    combined = pd.concat([rents, targets[keep]], ignore_index=True)
    out, model = fit_fair_price(combined, min_listings=config.scoring.min_listings_for_model)
    est = out.iloc[len(rents):].reset_index(drop=True)
    if "key" in df.columns and est["key"].astype(str).tolist() != df["key"].astype(str).tolist():
        raise RuntimeError("rent estimate rows out of order")  # fit_fair_price keeps row order
    df["est_rent_month"] = est["fair_price"].to_numpy(float)
    df["est_rent_sigma_log"] = est["fair_sigma_log"].to_numpy(float)
    df["est_rent_confidence"] = est["model_confidence"].to_numpy(object)
    price = pd.to_numeric(df["price"], errors="coerce")
    df["gross_yield_pct"] = df["est_rent_month"] * 12 / price.where(price > 0) * 100
    info.update({"method": model.get("method"), "r2": model.get("r2"), "rmse_log": model.get("rmse_log"),
                 "n_train": model.get("n"), "with_estimate": int(df["est_rent_month"].notna().sum())})
    return df, info


def analyze(frame: pd.DataFrame, config, active_only: bool = True, offer_type: str = "rent",
            rent_frame: pd.DataFrame | None = None) -> tuple[pd.DataFrame, dict]:
    """dedupe -> clean -> geo.assign_municipality -> geo.assign_area -> fit_fair_price -> tax -> score
    (deal fields, checks and pros, percentiles).

    Only listings of `offer_type` are analysed. Cross-portal duplicates are
    collapsed first (on active rows when `active_only`), so one flat counts
    once in the model and the comparables. For "buy", `rent_frame` (the
    rentals, defaults to `frame`) feeds the estimated rent / gross yield.
    """
    from flatprice.config import scoring_for

    prof = profile(offer_type)
    if prof.is_buy and rent_frame is None:
        rent_frame = frame
    scoring_cfg = scoring_for(config, offer_type)
    rows = _of_type(frame, offer_type)
    df, dedup_info, n_input = _prepare(rows, active_only, offer_type)
    n_clean = int(len(df))
    if n_clean == 0:
        raise ValueError(
            f"No usable {offer_type} listings after cleaning ({n_input} in input, active_only={active_only})."
        )
    df = with_history(df, rows, offer_type, scoring_cfg.history_days if active_only else 0)
    n_history = int(df["_train_only"].sum())
    df, model_info = fit_fair_price(df, min_listings=scoring_cfg.min_listings_for_model,
                                   scam_max_price=prof.scam_max_price)
    df = _published(df)
    model_info["n_history"] = n_history
    rent_info = None
    if prof.is_buy:
        df, rent_info = estimate_rent(df, rent_frame, config, active_only)
    df, tax_info = compute_tax(df, config)
    df, scoring_info = score(df, scoring_cfg.weights, offer_type=offer_type)
    if prof.is_buy:  # a price we do not believe gives no yield to sort by
        df["gross_yield_pct"] = df["gross_yield_pct"].where(df["scorable"])

    from flatprice.quality import frame_counts

    regular = df["scorable"] & (df["listing_kind"] == "regular")
    info = {
        "quality": frame_counts(df),
        "counts": {
            "input": n_input,
            "duplicates_collapsed": dedup_info["collapsed"],
            "multi_portal": dedup_info["groups"],
            "listings": n_clean,
            "suspicious": int(df["suspicious"].sum()),
            "data_suspect": int(df["data_suspect"].fillna(False).astype(bool).sum()) if "data_suspect" in df else 0,
            "scorable": int(df["scorable"].sum()),
            "scored": int(df["score"].notna().sum()),
            "model_high": int((df["model_confidence"] == "high").sum()),
            "model_low": int((df["model_confidence"] == "low").sum()),
            "no_fair_price": int(df["fair_price"].isna().sum()),
            "with_tax": int(df["tax_delta_month"].notna().sum()),
            # regular flats only: takeovers have a verdict too, but are counted apart (kinds)
            "verdicts": {k: int(v) for k, v in df.loc[regular, "verdict"].value_counts().items()},
            "checks": {k: int(v) for k, v in df.loc[regular, "checks"].explode().value_counts().items()},
            "kinds": {k: int(v) for k, v in df["listing_kind"].value_counts().items()},
        },
        "scoring": scoring_info,
        "dedup": dedup_info,
        "model": model_info,
        "tax": tax_info,
        "weights": dict(scoring_cfg.weights),
        "offer_type": offer_type,
        "stats": {
            "municipalities": _group_stats(df, ["municipality", "municipality_bfs"], prof),
            "areas": _group_stats(df, ["area"], prof),
        },
    }
    if rent_info is not None:
        info["rent_estimate"] = rent_info
    from flatprice.analysis.estimate import model_card

    # Model card for pricing flats that are not listed ("Estimate" tab, web/estimate.js).
    info["estimator"] = model_card(model_info, offer_type)
    return df, info
