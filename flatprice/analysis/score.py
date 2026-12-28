"""Deal score and verdict. THIS IS MIRRORED IN JS (web/score.js, web/deal.js) — keep in sync.

Inputs per listing: price, fair_price, fair_sigma_log (sd of the error of
log fair_price) and price_sigma_log (sd of ln(price / fair_price) for a listing
like this one), all from fair_price.py; tax_delta_month (CHF/month, negative =
saving vs reference municipality; NaN = unknown), price_drop_pct,
days_on_market, suspicious, listing_kind, for sales gross_yield_pct, and the
optional columns read by explain.py.

Offer types (flatprice.offers): for rentals price is CHF/month and the
monthly tax delta is added to it. For sales price is the asking price in
CHF: a monthly tax delta cannot be added to a price, so the profile has
tax_in_price = False and tax_delta is taken as 0 in section 2.
"Saving" fields are then one-off CHF amounts, not per month.

Which numbers depend on the viewer: only those with the tax in them
(effective_*, saving, saving_adj, deal_pct_adj_eff, comp_tax) and the score
(weights). The browser recomputes these and nothing else: deal_z, cheaper_than,
price_lo / price_hi, verdict, checks, pros and the other comp_* are shipped.

1. Who is scored
     scorable  = not suspicious, fair_price > 0, price > 0, listing_kind in
                 {"regular", "takeover"} (missing kind = regular).      Shipped.
     reference = scorable and listing_kind "regular": the listings everybody is
                 ranked against. A takeover is ranked against them too, but is
                 not one of them.
   Not scorable: verdict, cheaper_than, comp_* and score are all null. A room, a
   flat in Italy or a "wanted" ad has no fair price as a flat on this market.

2. Price against the fair price (lr = ln(price / fair_price), the PLAIN price)
     deal_z   = lr / price_sigma_log
     price_lo, price_hi = fair_price * exp(-/+ Z_GREAT * price_sigma_log):
                the range 8 in 10 listings fall in
     cheaper_than = 100 * share of the reference listings with a higher deal_z
   Shrinkage: part of lr is error of the fair price, the rest is the listing's own.
     shrink_k = 1 - fair_sigma_log^2 / price_sigma_log^2         (shipped per row)
     tau2     = variance of the listing's own part, one value per offer type =
                median(price_sigma_log^2 - fair_sigma_log^2) over the reference. Only
                used where price_sigma_log is missing: then tau2 is max(var(lr) -
                mean(fair_sigma_log^2), TAU2_FLOOR) if no row has one, and
                price_sigma_log = sqrt(fair_sigma_log^2 + tau2)
     deal_pct_adj = (exp(lr * shrink_k) - 1) * 100
   With your tax (a known amount, so it is added in CHF and never shrunk):
     tax_delta          = tax_delta_month, NaN -> 0      (unknown = same as reference;
                                                          always 0 when not tax_in_price)
     effective_price    = price + tax_delta
     effective_deal_pct = (effective_price / fair_price - 1) * 100
     saving             = fair_price - effective_price
     saving_adj         = fair_price * (1 - exp(lr * shrink_k)) - tax_delta
     deal_pct_adj_eff   = -saving_adj / fair_price * 100

3. Verdict: one criterion, deal_z, with the ranges the Estimate page shows
     deal_z <= -Z_GREAT -> "great";  <= -Z_GOOD -> "good";  < Z_GOOD -> "fair";
     < Z_GREAT -> "pricey";  else "over".   Not scorable or deal_z NaN -> None.
     A listing whose place is unknown (place_unknown: no address, and the ad names no
     quarter) or has too few ads to price (place_remote: Val Colla) is at most "good": a
     flat in an outlying village priced as a nearer one looks cheap for that reason alone.
   Z_GREAT = 1.2816 and Z_GOOD = 0.6745 bound the middle 80% / 50%, so "great" is
   "below the range 8 in 10 listings fall in". It is a statement about the price
   only: tax never turns a fair price into a deal, and whether the price can be
   believed is for the checks (explain.py).

4. Raw component signals (higher = better)
     value       = -lr * shrink_k            (shrunk deal on the plain price)
     evidence    = -n_checks                 (open questions, explain.py)
     tax         = -tax_delta_month          (NaN -> 0; also for sales)
     price_drop  = price_drop_pct            (NaN -> 0)
     market_time = min(days_on_market, 90)   (NaN stays NaN)
     yield       = gross_yield_pct           (NaN stays NaN; sales only, rentals
                                              have no such column -> all NaN)

5. Percentile of each component, 0..100, rounded to 4 decimals (floor(x * 1e4 + 0.5)
   / 1e4), so that the shipped numbers give the same score in the browser.
   Reference set S_k = values of signal k over reference listings (section 1)
   whose signal k is not NaN; n = |S_k|. For a scorable listing with signal x:
     less  = count(v in S_k with v <  x)
     equal = count(v in S_k with v == x)
     reference listing: comp_k = 100 * (less + (equal - 1) / 2) / (n - 1)
                                             (equal includes the listing itself)
     takeover:          comp_k = 100 * (less + equal / 2) / n
   If every value in S_k is equal (incl. n <= 1) the component carries no
   information: comp_k = NaN for every listing, so it drops out of the
   weighted mean below and the other weights are renormalised.
   NaN signal or not scorable -> comp_k = NaN.

6. Score
     K = components k with weight w_k > 0 (weights from config, unknown keys
         ignored) and comp_k not NaN for this listing
     score = sum_{k in K} w_k * comp_k / sum_{k in K} w_k
     score = floor(score * 10 + 0.5) / 10      (= JS Math.round(score*10)/10)
   K empty or listing not scorable -> score = NaN (null in JSON).

7. Order: score descending; NaN scores last.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from flatprice.analysis.explain import Z_GOOD, explain, numeric
from flatprice.offers import profile

COMPONENTS = ("value", "evidence", "tax", "price_drop", "market_time", "yield")
SCORED_KINDS = ("regular", "takeover")
MARKET_TIME_CAP = 90.0
TAU2_FLOOR = 0.0025  # (5%)^2
Z_GREAT = 1.2816  # 80% of a normal distribution lies within +-Z_GREAT


def verdict_for(z: float | None) -> str | None:
    """Verdict id for a deal_z (see module doc, section 3)."""
    if z is None or not math.isfinite(z):
        return None
    if z <= -Z_GREAT:
        return "great"
    if z <= -Z_GOOD:
        return "good"
    if z < Z_GOOD:
        return "fair"
    if z < Z_GREAT:
        return "pricey"
    return "over"


def listing_kind_of(df: pd.DataFrame) -> pd.Series:
    if "listing_kind" not in df.columns:
        return pd.Series("regular", index=df.index)
    return df["listing_kind"].where(df["listing_kind"].notna(), "regular")


def is_scorable(df: pd.DataFrame) -> pd.Series:
    """Rows that get a verdict and a score (section 1)."""
    susp = df["suspicious"].map(lambda v: bool(pd.notna(v) and v)).astype(bool) if "suspicious" in df.columns \
        else pd.Series(False, index=df.index)
    return ~susp & (numeric(df, "fair_price") > 0) & (numeric(df, "price") > 0) & listing_kind_of(df).isin(SCORED_KINDS)


def js_round(x, digits: int = 1):
    """Math.round(x * 10^digits) / 10^digits of web/score.js."""
    return np.floor(x * 10 ** digits + 0.5) / 10 ** digits


def component(values: pd.Series, reference: pd.Series, scorable: pd.Series | None = None) -> pd.Series:
    """Percentile of `values` among the reference rows for every scorable row
    (section 5). NaN everywhere when the reference values are all equal."""
    values = pd.to_numeric(values, errors="coerce").astype(float)
    reference = reference & values.notna()
    rows = reference | (scorable & values.notna()) if scorable is not None else reference
    out = pd.Series(np.nan, index=values.index)
    ref = np.sort(values[reference].to_numpy())
    n = len(ref)
    if n < 2 or ref[0] == ref[-1]:
        return out
    x = values[rows].to_numpy()
    inside = reference[rows].to_numpy()
    less = np.searchsorted(ref, x, side="left")
    equal = np.searchsorted(ref, x, side="right") - less
    pct = np.where(inside, 100.0 * (less + (equal - 1) / 2.0) / (n - 1), 100.0 * (less + equal / 2.0) / n)
    out[rows] = js_round(pct, 4)
    return out


def estimate_tau2(log_ratio: pd.Series, sigma: pd.Series, mask: pd.Series,
                  price_sigma: pd.Series | None = None) -> float:
    """Variance of the listings' own deviation from the fair price (section 2)."""
    if price_sigma is not None:
        d = (price_sigma ** 2 - sigma ** 2)[mask].dropna()
        if len(d) and d.median() > 0:
            return float(d.median())
    ok = mask & np.isfinite(log_ratio) & np.isfinite(sigma)
    if ok.sum() < 2:
        return TAU2_FLOOR
    v = float(np.var(log_ratio[ok].to_numpy()))
    return max(v - float(np.mean(sigma[ok].to_numpy() ** 2)), TAU2_FLOOR)


def _log_ratio(df: pd.DataFrame) -> pd.Series:
    return np.log(numeric(df, "price").where(lambda s: s > 0) / numeric(df, "fair_price").where(lambda s: s > 0))


def deal_fields(df: pd.DataFrame, tau2: float, tax_in_price: bool = True) -> pd.DataFrame:
    """Who is scored, z, price range, shrinkage, savings and verdict (sections 1-3)."""
    df = df.copy()
    tax_delta = numeric(df, "tax_delta_month").fillna(0.0)
    if not tax_in_price:
        tax_delta = tax_delta * 0.0
    price = numeric(df, "price")
    fair = numeric(df, "fair_price").where(lambda s: s > 0)
    sigma = numeric(df, "fair_sigma_log").where(lambda s: s > 0)
    price_sigma = numeric(df, "price_sigma_log").where(lambda s: s > 0).fillna(np.sqrt(sigma ** 2 + tau2))
    lr = _log_ratio(df)
    k = (1 - sigma ** 2 / price_sigma ** 2).clip(lower=0.0)

    df["scorable"] = is_scorable(df)
    df["price_sigma_log"] = price_sigma
    df["log_ratio"] = lr
    df["deal_z"] = lr / price_sigma
    df["price_lo"] = fair * np.exp(-Z_GREAT * price_sigma)
    df["price_hi"] = fair * np.exp(Z_GREAT * price_sigma)
    df["verdict"] = pd.Series([verdict_for(z) if ok else None for z, ok in zip(df["deal_z"], df["scorable"])],
                              index=df.index, dtype=object)
    for col in ("place_unknown", "place_remote"):
        if col in df.columns:
            guess = df[col].map(lambda v: bool(pd.notna(v) and v)).astype(bool)
            df.loc[guess & (df["verdict"] == "great"), "verdict"] = "good"

    df["shrink_k"] = k
    df["deal_pct_adj"] = (np.exp(lr * k) - 1) * 100
    df["effective_price"] = price + tax_delta
    df["effective_deal_pct"] = (df["effective_price"] / fair - 1) * 100
    df["saving"] = fair - df["effective_price"]
    df["saving_adj"] = fair * (1 - np.exp(lr * k)) - tax_delta
    df["deal_pct_adj_eff"] = -df["saving_adj"] / fair * 100
    return df


def cheaper_than(z: pd.Series, reference: pd.Series, scorable: pd.Series) -> pd.Series:
    """Share (%) of the reference listings with a higher z, for scorable rows."""
    ref = np.sort(z[reference & z.notna()].to_numpy(float))
    out = pd.Series(np.nan, index=z.index)
    rows = scorable & z.notna()
    if len(ref):
        out[rows] = 100.0 * (len(ref) - np.searchsorted(ref, z[rows].to_numpy(float), side="right")) / len(ref)
    return out


def raw_signals(df: pd.DataFrame) -> pd.DataFrame:
    """Section 4. Expects the columns of deal_fields and explain."""
    return pd.DataFrame({
        "value": -numeric(df, "log_ratio") * numeric(df, "shrink_k"),
        "evidence": -numeric(df, "n_checks"),
        "tax": -numeric(df, "tax_delta_month").fillna(0.0),
        "price_drop": numeric(df, "price_drop_pct").fillna(0.0),
        "market_time": numeric(df, "days_on_market").clip(upper=MARKET_TIME_CAP),
        "yield": numeric(df, "gross_yield_pct"),
    }, index=df.index)


def score(df: pd.DataFrame, weights: dict[str, float], offer_type: str = "rent") -> tuple[pd.DataFrame, dict]:
    """Add the deal fields, checks / pros (explain.py), comp_* and score; sort by
    score desc (NaN last). Returns (df, scoring_info); scoring_info states the
    thresholds and is shipped with the site data."""
    tax_in_price = profile(offer_type).tax_in_price
    df = df.copy()
    if "suspicious" not in df.columns:
        df["suspicious"] = False
    scorable = is_scorable(df)
    reference = scorable & (listing_kind_of(df) == "regular")
    sigma = numeric(df, "fair_sigma_log").where(lambda s: s > 0)
    price_sigma = numeric(df, "price_sigma_log") if "price_sigma_log" in df.columns else None
    tau2 = estimate_tau2(_log_ratio(df), sigma, reference, price_sigma)
    df = deal_fields(df, tau2, tax_in_price)
    df["cheaper_than"] = cheaper_than(df["deal_z"], reference, scorable)
    df, thresholds = explain(df, offer_type, reference)

    sig = raw_signals(df)
    num = pd.Series(0.0, index=df.index)
    den = pd.Series(0.0, index=df.index)
    used = []
    for k in COMPONENTS:
        comp = component(sig[k], reference, scorable)
        df[f"comp_{k}"] = comp
        if comp.notna().any():
            used.append(k)
        w = float(weights.get(k, 0.0) or 0.0)
        if w > 0:
            ok = comp.notna()
            num[ok] += w * comp[ok]
            den[ok] += w
    df["score"] = js_round(num / den.where(den > 0))
    df = df.sort_values("score", ascending=False, na_position="last", kind="mergesort").reset_index(drop=True)
    return df, {"tau2": tau2, "tau2_floor": TAU2_FLOOR, "z_good": Z_GOOD, "z_great": Z_GREAT,
                "n_reference": int(reference.sum()), "components_used": used,
                "tax_in_price": tax_in_price, "offer_type": offer_type, "checks": thresholds}
