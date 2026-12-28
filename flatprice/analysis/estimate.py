"""Price a flat that is not in the data ("Estimate" tab of the site).

`model_card(info)` packs what the fitted fair-price model needs to price a new
flat into a small JSON object shipped in data.json / data_buy.json.
`estimate(card, prop, pool)` is the reference implementation of the estimate.
web/estimate.js mirrors it (tests/js/estimate.test.mjs pins the numbers):
keep both in sync.

Estimate, for a flat described by `prop` (location, size, features):

1. Model class: "high" (living space known) or "low" (rooms only), as in
   flatprice.analysis.fair_price.
2. Linear model: log price = sum(beta_name * x_name) with the regressors of
   fair_price._design. Unknown features count as absent (like a listing that
   does not mention them); "utilities stated" is unknowable for a new flat and
   takes its share among the training listings; an area with too few listings
   to have its own effect is "other".
3. Boosted trees, where the class has them (sales with m2): the estimate is
   (1 - weight) * linear + weight * trees, in logs. Every tree is walked from node 0:
   go to the right child if x > threshold, else (or if x is unknown) to the left one.
4. Uncertainty: sigma = error sd of the estimate, tau2 = how much comparable flats'
   prices spread around their fair price; sigma^2 + tau2 is the CV error of the asking
   price, for rentals adjusted to the fair price (card["margin"], fair_price.margin; whether
   utilities are stated takes its share among the listings). The fair price is exp(log) with model range exp(log +- sigma); the market
   range for a flat like this one is exp(log +- z * sqrt(sigma^2 + tau2)) with z for
   50% / 80%.
5. Comparables, shown next to the estimate as evidence and not part of it: up to `k`
   nearest pool listings in the scaled space (km east / km north / log m2 / rooms),
   within `max_dist`, at least `min_n`; listings on a town's default pin (loc_approx) only
   if fewer than `min_n` others are near. Each price is moved to this flat's size:
   log price_j + size_slope * (size - size_j); comps_price is their median.
"""

from __future__ import annotations

import math
from typing import Any, Iterable, Optional

import numpy as np

from flatprice.analysis import boost
from flatprice.analysis import fair_price as fp

CARD_VERSION = 3
Z50 = 0.6744897501960817
Z80 = 1.2815515655446004


def model_card(info: dict, offer_type: str = "rent") -> Optional[dict]:
    """JSON-able model card from fit_fair_price's model_info; None without a fitted model.

    Moves the boosted trees out of `info`: the site ships model_info too, and they are large."""
    from flatprice import geo

    trees = info.pop("boost", None)
    if info.get("method") == "median" or not info.get("high") or not info.get("ctx"):
        return None
    classes = {}
    for cls, key in (("high", "high"), ("low", "fallback")):
        s = info.get(key) or {}
        coefs = s.get("coefs") or {}
        if not coefs:
            continue
        classes[cls] = {
            "names": list(coefs),
            "beta": [float(v) for v in coefs.values()],
            "size_slope": float(s["size_slope"]),
            "sigma": float(s["sigma"]),
            "tau2": float(s["tau2"]),
            "n": int(s.get("n") or 0),
        }
    if trees:
        classes["high"]["boost"] = {"weight": float(info["spec"]["boost_weight"]), **trees}
    return {
        "version": CARD_VERSION,
        "offer_type": offer_type,
        "classes": classes,
        "margin": info.get("margin"),
        "ctx": dict(info["ctx"]),
        "clip": {"dist_center_km": list(fp.DIST_CLIP), "dist_lake_km": list(fp.LAKE_CLIP)},
        "size": {"ref": fp.SIZE_REF, "knots": dict(fp.SIZE_KNOTS), "studio_rooms": fp.STUDIO_ROOMS},
        "high_floor": fp.HIGH_FLOOR,
        "year_buckets": list(fp.YEAR_BUCKETS),
        "comps": {"k": fp.COMPS_K, "max_dist": fp.COMPS_MAX_DIST, "min_n": fp.COMPS_MIN,
                  "scale": dict(fp.COMPS_SCALE), "kx": fp.KX, "ky": fp.KY},
        "z": {"50": Z50, "80": Z80},
        "geo": {"center": list(geo.LUGANO_CENTER), "lugano_bfs": geo.LUGANO_BFS,
                "quarters": {k: list(v) for k, v in geo.LUGANO_QUARTERS.items()}},
    }


def _flag(prop: dict, name: str) -> float:
    return 1.0 if prop.get(name) else 0.0


def _or(v: Optional[float], fill: float) -> float:
    return fill if v is None else v


def _clamp(v: float, bounds: list[float]) -> float:
    return min(max(v, bounds[0]), bounds[1])


def _dummies(card: dict, prop: dict) -> dict[str, float]:
    """The 0/1 inputs of both models, except the year buckets (see fair_price._dummies)."""
    floor = prop.get("floor")
    x = {name: _flag(prop, key) for name, key in (
        ("furnished", "is_furnished"), ("balcony", "has_balcony"), ("parking", "has_parking"),
        ("elevator", "has_elevator"), ("lake_view", "lake_view"), ("renovated", "renovated"),
        ("garden", "garden"), ("luxury", "luxury"), ("lakefront", "lakefront"), ("pool", "pool"))}
    x["terrace"] = 1.0 if prop.get("terrace") or prop.get("attic") else 0.0
    x["ground"] = 1.0 if floor is not None and floor <= 0 else 0.0
    x["high"] = 1.0 if prop.get("attic") or (floor is not None and floor >= card["high_floor"]) else 0.0
    x["utilities"] = card["ctx"]["f_utilities_mean"]
    areas = card["ctx"]["areas"]
    area = prop.get("area") if prop.get("area") in areas else "other"
    return {**x, **{f"area_{a}": 1.0 if a == area else 0.0 for a in areas}}


def regressors(card: dict, cls: str, prop: dict) -> dict[str, float]:
    """x_name for every regressor of class `cls` (see fair_price._design)."""
    ctx, clip = card["ctx"], card["clip"]
    m2, rooms = prop.get("living_space_m2"), prop.get("rooms")
    x = {"intercept": 1.0, **_dummies(card, prop)}
    x["dist_center_km"] = _clamp(_or(prop.get("dist_center_km"), ctx["dist_fill"]), clip["dist_center_km"])
    x["log1p_dist_lake_km"] = math.log1p(_clamp(_or(prop.get("dist_lake_km"), ctx["lake_fill"]), clip["dist_lake_km"]))
    bucket = fp.year_bucket(prop.get("year_built"))
    x.update({f"year_{b}": 1.0 if bucket == b else 0.0 for b in card["year_buckets"]})
    if cls == "low":
        x["rooms"] = rooms
        return x
    size = card["size"]
    rooms = rooms or m2 * ctx["rooms_per_m2"]
    x["log_m2"] = math.log(m2 / size["ref"])
    x["log_rooms"] = math.log(rooms)
    x["studio"] = 1.0 if rooms < size["studio_rooms"] else 0.0
    for name, knot in size["knots"].items():
        x[name] = max(math.log(m2 / knot) * (-1 if name == "size_lt50" else 1), 0.0)
    x.update({f"log_m2:{n}": x["log_m2"] * x[n] for n in ("log1p_dist_lake_km", "lake_view")})
    return x


def boost_inputs(card: dict, prop: dict) -> dict[str, float]:
    """Inputs of the boosted trees (see fair_price._boost_inputs); NaN = unknown."""
    ctx, m2 = card["ctx"], prop["living_space_m2"]
    rooms = prop.get("rooms") or m2 * ctx["rooms_per_m2"]
    return {"m2": m2, "rooms": rooms, "m2_per_room": m2 / rooms,
            "latitude": _or(prop.get("latitude"), ctx["lat_fill"]),
            "longitude": _or(prop.get("longitude"), ctx["lon_fill"]),
            "dist_center_km": _or(prop.get("dist_center_km"), ctx["dist_fill"]),
            "dist_lake_km": _or(prop.get("dist_lake_km"), ctx["lake_fill"]),
            "floor": _or(prop.get("floor"), math.nan), "year_built": _or(prop.get("year_built"), math.nan),
            **_dummies(card, prop)}


def _pick(names: list[str], x: dict[str, float]) -> list[float]:
    missing = [n for n in names if n not in x]
    if missing:
        raise KeyError(f"model regressors not built: {missing}")
    return [x[n] for n in names]


def _median(v: list[float]) -> float:
    s = sorted(v)
    m = len(s) // 2
    return s[m] if len(s) % 2 else (s[m - 1] + s[m]) / 2


def comparables(card: dict, cls: str, prop: dict, pool: Iterable[dict]) -> tuple[Optional[float], list[dict]]:
    """(median log price for this flat's size or None, the comparables used, nearest first).

    pool items: {key, latitude, longitude, price, living_space_m2, rooms, loc_approx}.
    """
    slope = card["classes"][cls]["size_slope"]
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
    cand = sorted((t for t in cand if t[0] <= c["max_dist"]), key=lambda t: (t[0], t[1]))
    exact = [t for t in cand if not t[2].get("loc_approx")]
    near = (exact if len(exact) >= c["min_n"] else cand)[:c["k"]]
    if len(near) < c["min_n"]:
        return None, []
    size = (lambda p: math.log(p["living_space_m2"])) if high else (lambda p: p["rooms"])
    mine = math.log(prop["living_space_m2"]) if high else prop["rooms"]
    logs = [math.log(p["price"]) + slope * (mine - size(p)) for _, _, p in near]
    used = [{"key": p.get("key"), "price": p["price"], "dist": d, "adjusted": math.exp(v)}
            for (d, _, p), v in zip(near, logs)]
    return _median(logs), used


def estimate(card: dict, prop: dict, pool: Iterable[dict] = ()) -> Optional[dict]:
    """Fair price and ranges for `prop` (see module doc); None if it cannot be priced.

    prop: living_space_m2 and/or rooms, latitude / longitude (for comparables),
    dist_center_km, dist_lake_km, area, floor, year_built, and feature flags
    is_furnished, has_balcony, has_parking, has_elevator, lake_view, terrace,
    attic, renovated, garden, luxury, lakefront, pool.
    """
    m2, rooms = prop.get("living_space_m2"), prop.get("rooms")
    if m2 and m2 > 0 and "high" in card["classes"]:
        cls = "high"
    elif rooms and rooms > 0 and "low" in card["classes"]:
        cls = "low"
    else:
        return None
    k = card["classes"][cls]
    linear = sum(b * v for b, v in zip(k["beta"], _pick(k["names"], regressors(card, cls, prop))))
    log_est, method, trees = linear, "hedonic", k.get("boost")
    if trees:
        X = np.array([_pick(trees["names"], boost_inputs(card, prop))], dtype=float)
        log_est = (1 - trees["weight"]) * linear + trees["weight"] * float(boost.predict(boost.unpack(trees), X)[0])
        method = "hedonic+trees"
    comps_log, used = None, []
    if prop.get("latitude") is not None and prop.get("longitude") is not None:
        comps_log, used = comparables(card, cls, prop, pool)
    sigma, tau2 = k["sigma"], k["tau2"]
    m = card.get("margin")
    if m:
        g = float(fp.margin(m, log_est, 1 - card["ctx"]["f_utilities_mean"]))
        sigma, tau2 = map(float, fp.error_split((sigma ** 2 + tau2) * g ** 2, m["mse_m2"]))
    s_pred = math.sqrt(sigma ** 2 + tau2)
    fair = math.exp(log_est)
    out: dict[str, Any] = {
        "class": cls, "method": method, "fair": fair, "log": log_est, "hedonic": math.exp(linear),
        "sigma": sigma, "tau2": tau2, "sigma_pred": s_pred,
        "model_range": [fair * math.exp(-sigma), fair * math.exp(sigma)],
        "range50": [math.exp(log_est - Z50 * s_pred), math.exp(log_est + Z50 * s_pred)],
        "range80": [math.exp(log_est - Z80 * s_pred), math.exp(log_est + Z80 * s_pred)],
        "comps": used, "comps_price": None if comps_log is None else math.exp(comps_log),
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
    cols = [c for c in ("key", "latitude", "longitude", "price", "living_space_m2", "rooms", "loc_approx")
            if c in ok.columns]
    sub = ok[cols].astype(object)
    return sub.where(sub.notna(), None).to_dict(orient="records")
