"""Price a flat that is not in the data ("Estimate" tab of the site).

`model_card(info)` packs what the fitted fair-price model needs to price a new
flat into a small JSON object shipped in data.json / data_buy.json.
`estimate(card, prop, pool)` is the reference implementation of the estimate.
web/estimate.js mirrors it (tests/js/estimate.test.mjs pins the numbers):
keep both in sync.

Estimate, for a flat described by `prop` (location, size, features):

1. Model class: "high" (living space known) or "low" (rooms only), as in
   flatprice.analysis.fair_price.
2. Hedonic: log price = sum(beta_name * x_name) with the regressors of
   fair_price._design. Unknown features count as absent (like a listing that
   does not mention them); "utilities stated" is unknowable for a new flat and
   takes its share among the training listings; an area with too few listings
   to have its own effect is "other".
3. Comparables: up to `k` nearest pool listings in the scaled space
   (km east / km north / log m2 / rooms), within `max_dist`, at least `min_n`:
   median_j [log price_j + b * (size - size_j)], b = the size coefficient.
4. Blend, where the fitted model blends this class: w * hedonic + (1 - w) * comps.
5. Uncertainty: sigma = error sd of the estimate (by method), tau2 = how much
   comparable flats' prices spread around their fair price. The fair price is
   exp(log) with model range exp(log +- sigma); the market range for a flat
   like this one is exp(log +- z * sqrt(sigma^2 + tau2)) with z for 50% / 80%.
"""

from __future__ import annotations

import math
from typing import Any, Iterable, Optional

from flatprice.analysis import fair_price as fp

CARD_VERSION = 1
Z50 = 0.6744897501960817
Z80 = 1.2815515655446004
KX = math.cos(math.radians(46.0)) * 111.32  # km per degree of longitude around 46°N
KY = 110.95  # km per degree of latitude (comparables space, as in fair_price.comps_estimate)


def model_card(info: dict, offer_type: str = "rent") -> Optional[dict]:
    """JSON-able model card from fit_fair_price's model_info; None without a fitted model."""
    from flatprice import geo

    if info.get("method") == "median" or not info.get("high") or not info.get("ctx"):
        return None
    classes = {}
    for cls, key in (("high", "high"), ("low", "fallback")):
        s = info.get(key) or {}
        coefs = s.get("coefs") or {}
        if not coefs:
            continue
        sigma = s.get("sigma") or {}
        blend = "blend" in sigma and s.get("blend_weight_hedonic") is not None
        classes[cls] = {
            "names": list(coefs),
            "beta": [float(v) for v in coefs.values()],
            "sigma_hedonic": float(sigma["hedonic"]),
            "sigma_blend": float(sigma["blend"]) if blend else None,
            "blend_weight_hedonic": float(s["blend_weight_hedonic"]) if blend else None,
            "tau2": float(s["tau2"]) if s.get("tau2") is not None else 0.0,
            "n": int(s.get("n") or 0),
        }
    ctx = info["ctx"]
    return {
        "version": CARD_VERSION,
        "offer_type": offer_type,
        "classes": classes,
        "ctx": {k: ctx[k] for k in ("areas", "dist_fill", "lake_fill", "rooms_per_m2", "f_utilities_mean")},
        "clip": {"dist_center_km": list(fp.DIST_CLIP), "dist_lake_km": list(fp.LAKE_CLIP)},
        "high_floor": fp.HIGH_FLOOR,
        "year_buckets": list(fp.YEAR_BUCKETS),
        "comps": {"k": fp.COMPS_K, "max_dist": fp.COMPS_MAX_DIST, "min_n": fp.COMPS_MIN,
                  "scale": dict(fp.COMPS_SCALE), "kx": KX, "ky": KY},
        "z": {"50": Z50, "80": Z80},
        "geo": {"center": list(geo.LUGANO_CENTER), "lugano_bfs": geo.LUGANO_BFS,
                "quarters": {k: list(v) for k, v in geo.LUGANO_QUARTERS.items()}},
    }


def _flag(prop: dict, name: str) -> float:
    return 1.0 if prop.get(name) else 0.0


def regressors(card: dict, cls: str, prop: dict) -> dict[str, float]:
    """x_name for every regressor of class `cls` (see fair_price._design)."""
    ctx, clip = card["ctx"], card["clip"]
    m2, rooms = prop.get("living_space_m2"), prop.get("rooms")
    x: dict[str, float] = {"intercept": 1.0}
    if cls == "high":
        x["log_m2"] = math.log(m2)
        x["rooms"] = rooms if rooms is not None else m2 * ctx["rooms_per_m2"]
    else:
        x["rooms"] = rooms
    dc = prop.get("dist_center_km")
    dl = prop.get("dist_lake_km")
    x["dist_center_km"] = min(max(ctx["dist_fill"] if dc is None else dc, clip["dist_center_km"][0]), clip["dist_center_km"][1])
    dl = min(max(ctx["lake_fill"] if dl is None else dl, clip["dist_lake_km"][0]), clip["dist_lake_km"][1])
    x["log1p_dist_lake_km"] = math.log1p(dl)
    for name, key in (("furnished", "is_furnished"), ("balcony", "has_balcony"),
                      ("parking", "has_parking"), ("elevator", "has_elevator")):
        x[name] = _flag(prop, key)
    floor = prop.get("floor")
    x["lake_view"] = _flag(prop, "lake_view")
    x["terrace"] = 1.0 if prop.get("terrace") or prop.get("attic") else 0.0
    x["renovated"] = _flag(prop, "renovated")
    x["garden"] = _flag(prop, "garden")
    x["ground"] = 1.0 if floor is not None and floor <= 0 else 0.0
    x["high"] = 1.0 if prop.get("attic") or (floor is not None and floor >= card["high_floor"]) else 0.0
    x["utilities"] = ctx["f_utilities_mean"]
    bucket = fp.year_bucket(prop.get("year_built"))
    for b in card["year_buckets"]:
        x[f"year_{b}"] = 1.0 if bucket == b else 0.0
    area = prop.get("area")
    area = area if area in ctx["areas"] else "other"
    for a in ctx["areas"]:
        x[f"area_{a}"] = 1.0 if a == area else 0.0
    return x


def _median(v: list[float]) -> float:
    s = sorted(v)
    m = len(s) // 2
    return s[m] if len(s) % 2 else (s[m - 1] + s[m]) / 2


def comparables(card: dict, cls: str, prop: dict, pool: Iterable[dict], size_coef: float) -> tuple[Optional[float], list[dict]]:
    """(log estimate or None, the comparables used, nearest first).

    pool items: {key, latitude, longitude, price, living_space_m2, rooms}.
    """
    c = card["comps"]
    sc = c["scale"]
    high = cls == "high"

    def feats(lat, lon, m2, rooms):
        f = [lon * c["kx"] / sc["km"], lat * c["ky"] / sc["km"]]
        if high:
            f += [math.log(m2) / sc["log_m2"], (rooms if rooms is not None else m2 / 30) / sc["rooms"]]
        else:
            f += [rooms / sc["rooms"]]
        return f

    def usable(p):
        need = [p.get("latitude"), p.get("longitude"), p.get("price"),
                p.get("living_space_m2") if high else p.get("rooms")]
        return all(v is not None and math.isfinite(v) for v in need) and p["price"] > 0 and (
            not high or p["living_space_m2"] > 0)

    me = feats(prop["latitude"], prop["longitude"], prop.get("living_space_m2"), prop.get("rooms"))
    cand = []
    for i, p in enumerate(pool):
        if not usable(p):
            continue
        f = feats(p["latitude"], p["longitude"], p.get("living_space_m2"), p.get("rooms"))
        d = math.sqrt(sum((a - b) ** 2 for a, b in zip(f, me)))
        cand.append((d, i, p))
    cand.sort(key=lambda t: (t[0], t[1]))
    near = [t for t in cand[:c["k"]] if t[0] <= c["max_dist"]]
    if len(near) < c["min_n"]:
        return None, []
    size = (lambda p: math.log(p["living_space_m2"])) if high else (lambda p: p["rooms"])
    mine = math.log(prop["living_space_m2"]) if high else prop["rooms"]
    log_est = _median([math.log(p["price"]) + size_coef * (mine - size(p)) for _, _, p in near])
    used = [{"key": p.get("key"), "price": p["price"], "dist": d,
             "adjusted": math.exp(math.log(p["price"]) + size_coef * (mine - size(p)))} for d, _, p in near]
    return log_est, used


def estimate(card: dict, prop: dict, pool: Iterable[dict] = ()) -> Optional[dict]:
    """Fair price and ranges for `prop` (see module doc); None if it cannot be priced.

    prop: living_space_m2 and/or rooms, latitude / longitude (for comparables),
    dist_center_km, dist_lake_km, area, floor, year_built, and feature flags
    is_furnished, has_balcony, has_parking, has_elevator, lake_view, terrace,
    attic, renovated, garden.
    """
    m2, rooms = prop.get("living_space_m2"), prop.get("rooms")
    if m2 and m2 > 0 and "high" in card["classes"]:
        cls = "high"
    elif rooms and rooms > 0 and "low" in card["classes"]:
        cls = "low"
    else:
        return None
    k = card["classes"][cls]
    x = regressors(card, cls, prop)
    missing = [n for n in k["names"] if n not in x]
    if missing:
        raise KeyError(f"model regressors not built: {missing}")
    hedonic = sum(b * x[n] for n, b in zip(k["names"], k["beta"]))
    log_est, method, sigma, used = hedonic, "hedonic", k["sigma_hedonic"], []
    has_coords = prop.get("latitude") is not None and prop.get("longitude") is not None
    if k["blend_weight_hedonic"] is not None and has_coords:
        size_coef = k["beta"][k["names"].index("log_m2" if cls == "high" else "rooms")]
        comps, used = comparables(card, cls, prop, pool, size_coef)
        if comps is not None:
            w = k["blend_weight_hedonic"]
            log_est, method, sigma = w * hedonic + (1 - w) * comps, "blend", k["sigma_blend"]
    s_pred = math.sqrt(sigma ** 2 + k["tau2"])
    fair = math.exp(log_est)
    out: dict[str, Any] = {
        "class": cls, "method": method, "fair": fair, "log": log_est, "hedonic": math.exp(hedonic),
        "sigma": sigma, "tau2": k["tau2"], "sigma_pred": s_pred,
        "model_range": [fair * math.exp(-sigma), fair * math.exp(sigma)],
        "range50": [math.exp(log_est - Z50 * s_pred), math.exp(log_est + Z50 * s_pred)],
        "range80": [math.exp(log_est - Z80 * s_pred), math.exp(log_est + Z80 * s_pred)],
        "comps": used,
    }
    if m2:
        out["per_m2"] = fair / m2
    return out


def comps_pool(df) -> list[dict]:
    """The listings that may serve as comparables: regular, not suspicious (web/estimate.js compsPool).

    Missing values become None, like the site data.
    """
    ok = df
    if "listing_kind" in df.columns:
        ok = ok[ok["listing_kind"].fillna("regular") == "regular"]
    if "suspicious" in df.columns:
        ok = ok[~ok["suspicious"].fillna(False).astype(bool)]
    cols = [c for c in ("key", "latitude", "longitude", "price", "living_space_m2", "rooms") if c in ok.columns]
    sub = ok[cols].astype(object)
    return sub.where(sub.notna(), None).to_dict(orient="records")
