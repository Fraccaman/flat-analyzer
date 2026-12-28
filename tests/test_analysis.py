from __future__ import annotations

import json
import math
import sys
import types
from dataclasses import dataclass, replace

import numpy as np
import pandas as pd
import pytest

from flatprice.analysis.clean import clean
from flatprice.analysis import fair_price as fp
from flatprice.analysis.fair_price import fit_fair_price, listing_kind
from flatprice.analysis.score import TAU2_FLOOR, component, deal_fields, estimate_tau2, score, verdict_for
from flatprice.config import Config

AREAS = ["Centro", "Besso", "Molino", "Paradiso"]


def synthetic(n=200, seed=0, cheap=(0, 1, 2), expensive=(3, 4, 5)) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    m2 = rng.uniform(30, 150, n).round(0)
    rent = 40 * m2 ** 0.8 * np.exp(rng.normal(0, 0.05, n))
    rent[list(cheap)] *= 0.7
    rent[list(expensive)] *= 1.4
    return pd.DataFrame({
        "portal": "homegate",
        "portal_id": [str(i) for i in range(n)],
        "key": [f"homegate:{i}" for i in range(n)],
        "url": [f"https://x/{i}" for i in range(n)],
        "search": "lugano",
        "title": ["Appartamento"] * n,
        "latitude": 46.0 + rng.normal(0, 0.01, n),
        "longitude": 8.95 + rng.normal(0, 0.01, n),
        "price": rent.round(0),
        "price_net": (rent * 0.85).round(0),
        "rooms": (m2 / 30).round(0) + 0.5,
        "living_space_m2": m2,
        "year_built": rng.choice([None, 1960, 1985, 2005, 2020], n),
        "is_furnished": False,
        "has_balcony": rng.choice([True, False, None], n),
        "has_parking": None,
        "has_elevator": rng.choice([True, False], n),
        "pets_allowed": None,
        "categories": [json.dumps(["APARTMENT"])] * n,
        "first_seen": "2026-10-01", "last_seen": "2026-11-20",
        "days_on_market": rng.uniform(0, 120, n),
        "price_drop_pct": rng.choice([0.0, 0.0, 5.0], n),
        "active": True,
        "n_observations": 3,
        "area": [AREAS[i % 4] for i in range(n)],
        "dist_center_km": rng.uniform(0, 5, n),
    })


# ---------------------------------------------------------------- clean
def test_clean_bounds_and_normalization():
    df = synthetic(10)
    df.loc[0, "price"] = 100  # below bounds -> dropped
    df.loc[1, "active"] = False  # inactive -> dropped
    df.loc[2, "living_space_m2"] = 5  # out of size bounds -> NaN
    df.loc[3, "living_space_m2"] = 399
    df.loc[3, "price"] = 400  # ~1 CHF/m2 -> implausible -> m2 NaN
    df.loc[4, "title"] = "Bilocale ARREDATO"
    cats = list(df["categories"])
    cats[5] = json.dumps(["PARKING_SPACE"])  # non-residential -> dropped
    cats[6] = None
    cats[7] = ["APARTMENT", "GARAGE"]  # mixed -> kept
    df["categories"] = pd.Series(cats, dtype=object)
    out = clean(df)
    keys = set(out["key"])
    assert "homegate:0" not in keys and "homegate:1" not in keys and "homegate:5" not in keys
    assert {"homegate:6", "homegate:7"} <= keys
    o = out.set_index("key")
    assert np.isnan(o.loc["homegate:2", "living_space_m2"])
    assert np.isnan(o.loc["homegate:3", "chf_per_m2"]) and np.isnan(o.loc["homegate:3", "living_space_m2"])
    assert o.loc["homegate:4", "is_furnished"]
    assert o.loc["homegate:6", "categories"] == []
    assert o["has_parking"].dtype == bool and not o["has_parking"].any()
    assert (o["utilities_pct"].dropna().between(14, 16)).all()
    assert len(clean(df, active_only=False)) == len(out) + 1


# ---------------------------------------------------------------- fair rent
def test_fair_rent_recovers_planted_deals():
    df, info = fit_fair_price(synthetic(200))
    assert info["method"] == "ridge" and info["n"] == 200
    assert info["r2"] > 0.8  # out-of-fold
    assert 0.6 < info["coefs"]["log_m2"] < 1.0
    for i in (0, 1, 2):
        assert df.loc[i, "deal_pct"] < -15
    for i in (3, 4, 5):
        assert df.loc[i, "deal_pct"] > 15
    assert (df["model_confidence"] == "high").all()
    assert not df["suspicious"].any()
    assert (df["fair_sigma_log"] > 0).all() and (df["fair_sigma_log"] < 0.3).all()
    assert (df["listing_kind"] == "regular").all()


def test_fair_rent_is_out_of_fold():
    """A planted outlier cannot pull its own fair rent: the OOF estimate ignores it."""
    d = synthetic(200)
    d.loc[7, "price"] *= 3
    df, _ = fit_fair_price(d)
    base, _ = fit_fair_price(synthetic(200))
    assert df.loc[7, "fair_price"] == base.loc[7, "fair_price"]  # not at all
    assert df.loc[7, "deal_pct"] > 150


def test_one_new_ad_barely_moves_the_other_estimates():
    d = synthetic(200)
    d["flat_id"] = d["key"]
    more = pd.concat([synthetic(200, seed=9)[9:10].assign(key="homegate:new", flat_id="homegate:new"), d], ignore_index=True)
    for frame in (d, more):
        frame["offer_type"] = "buy"  # with boosted trees
    assert (fp.prepare(more)[3][:, 1:] == fp.prepare(d)[3]).all()
    move = np.log(fit_fair_price(more)[0]["fair_price"].to_numpy()[1:] / fit_fair_price(d)[0]["fair_price"].to_numpy())
    assert np.median(np.abs(move)) < 0.01


def test_suspicious_ads_are_no_comparables():
    d = synthetic(200)
    d.loc[8, "price"] *= 0.3
    df, _ = fit_fair_price(d)
    assert df.loc[8, "suspicious"]
    assert not any("homegate:8" in c for c in df["comps"])


def test_a_listing_without_municipality_does_not_break_the_tax():
    from flatprice.analysis.pipeline import compute_tax

    df = pd.DataFrame({"price": [2000.0, 2100.0], "municipality_bfs": pd.array([5192, None], dtype="Int64")})
    out, _ = compute_tax(df, Config())
    assert np.isfinite(out["tax_annual"][0]) and np.isnan(out["tax_annual"][1])


@pytest.mark.parametrize("title, kind", [
    ("Attico con vista su Campione d'Italia", "regular"),
    ("3.5 locali a 5 minuti dal confine con l'Italia", "regular"),
    ("Appartamento a Campione d'Italia", "abroad"),
    ("Casa a Porlezza, Italia", "abroad"),
])
def test_a_view_of_italy_is_not_abroad(title, kind):
    assert listing_kind(pd.DataFrame({"title": [title], "offer_type": ["buy"]})).tolist() == [kind]


def test_comparables_exclude_self_and_duplicates():
    d = synthetic(200)
    d.loc[199] = d.loc[0]  # same flat listed twice
    d.loc[199, ["key", "portal_id"]] = ["homegate:dup", "dup"]
    df, info = fit_fair_price(d)
    assert (df["n_comps"] > 0).any()
    for i, row in df.iterrows():
        assert row["key"] not in row["comps"]
        assert len(row["comps"]) <= 5
    assert "homegate:dup" not in df.loc[0, "comps"] and "homegate:0" not in df.loc[199, "comps"]
    assert set(df["fair_method"]) == {"hedonic"}
    assert info["high"]["rmse_log"] > 0


def test_comparables_columns():
    d = synthetic(200)
    d["_train_only"] = [i >= 150 for i in range(200)]
    df, info = fit_fair_price(d)
    i = int(np.flatnonzero(df["n_comps"] >= 3)[0])
    row, detail = df.loc[i], df.loc[i, "comps_detail"]
    assert [c["key"] for c in detail][:5] == row["comps"] and len(detail) == row["n_comps"] <= 8
    by_key = df.set_index("key")
    slope = info["high"]["size_slope"]
    for c in detail:
        other = by_key.loc[c["key"]]
        assert (c["price"], c["m2"], c["rooms"]) == (other["price"], other["living_space_m2"], other["rooms"])
        assert c["active"] == (not other["_train_only"])
        assert c["adjusted"] == pytest.approx(c["price"] * (row["living_space_m2"] / c["m2"]) ** slope, abs=0.51)
    adjusted = [c["adjusted"] for c in detail]
    assert row["comps_price"] == pytest.approx(np.median(adjusted), rel=1e-3)
    assert row["comps_spread"] == pytest.approx(np.std(np.log(adjusted), ddof=1), abs=1e-3)
    alone = df[df["n_comps"] < 3]
    assert alone["comps_price"].isna().all() and (alone["comps_detail"].map(len) == 0).all()


def test_exact_addresses_get_exact_comparables():
    d = synthetic(200)
    d["loc_approx"] = d.index % 2 == 0
    df, _ = fit_fair_price(d)
    pins = set(df.loc[df["loc_approx"], "key"])
    near = df[~df["loc_approx"] & (df["n_comps"] == 8)]
    assert len(near) > 20 and not any(pins & set(c) for c in near["comps"])


def test_uncertainty_splits_the_cv_error():
    d = synthetic(300)
    d.loc[250:, "living_space_m2"] = np.nan
    df, info = fit_fair_price(d, spec=replace(fp.spec_for("rent"), row_margin=False))
    hi, lo = df[df["model_confidence"] == "high"], df[df["model_confidence"] == "low"]
    for rows, key in ((hi, "high"), (lo, "fallback")):
        r = np.log(rows["price"] / rows["fair_price"])
        assert info[key]["rmse_log"] == pytest.approx(np.sqrt(np.mean(r ** 2)), rel=1e-3)
        assert rows["price_sigma_log"].iloc[0] == pytest.approx(info[key]["rmse_log"])
    tau2 = info["high"]["tau2"]
    assert tau2 == pytest.approx(fp.DEAL_SHARE * info["high"]["rmse_log"] ** 2) and info["fallback"]["tau2"] == tau2
    assert hi["fair_sigma_log"].iloc[0] ** 2 + tau2 == pytest.approx(hi["price_sigma_log"].iloc[0] ** 2)
    assert (lo["fair_sigma_log"] > hi["fair_sigma_log"].max()).all()


def test_out_of_fold_estimates_are_averaged_over_the_splits():
    d = synthetic(200)
    df, ctx, _, folds = fp.prepare(d)
    assert folds.shape == (fp.CV_SPLITS, 200) and len({tuple(f) for f in folds}) == fp.CV_SPLITS
    everything = np.ones(200, bool)
    fit = lambda f: fp.class_estimates(df, ctx, everything, everything, True, fp.spec_for("rent"), f)["final"]  # noqa: E731
    assert fit(folds) == pytest.approx(np.mean([fit(f[None]) for f in folds], axis=0))


def test_margin_follows_the_price_and_the_utilities():
    rng = np.random.default_rng(0)
    fair, unstated = rng.normal(7.5, 0.4, 3000), rng.random(3000) < 0.5
    sd = np.exp(0.5 * (0.8 * (fair - 7.5) + 0.4 * unstated))
    m = fp.fit_margin(fair, unstated, (sd * rng.normal(size=3000)) ** 2)
    assert m["fair"] == pytest.approx(0.8, abs=0.15) and m["unstated"] == pytest.approx(0.4, abs=0.12)
    assert np.abs(np.log(fp.margin(m, fair, unstated) / np.clip(sd, *fp.MARGIN_CLIP))).max() < 0.15
    assert fp.margin(m, 20.0, 1.0) == fp.MARGIN_CLIP[1]  # never far beyond what the listings show


def test_rentals_get_their_own_error_and_sales_one_per_class():
    d = synthetic(300)
    rent, info = fit_fair_price(d)
    assert info["margin"] and rent["price_sigma_log"].nunique() > 100
    # what a listing errs more than usual counts as error, not as a larger deal
    tau2 = rent["price_sigma_log"] ** 2 - rent["fair_sigma_log"] ** 2
    assert (tau2 <= fp.DEAL_SHARE * info["high"]["rmse_log"] ** 2 + 1e-12).all()
    sale, info = fit_fair_price(d.assign(offer_type="buy"))
    assert info["margin"] is None and sale["price_sigma_log"].nunique() == 1


def test_a_flat_at_an_unknown_place_is_never_great():
    f = pd.DataFrame({"price": [1000.0, 1000.0, 1900.0, 1000.0], "fair_price": 2000.0, "fair_sigma_log": 0.17,
                      "price_sigma_log": 0.24, "place_unknown": [False, True, True, False],
                      "place_remote": [False, False, False, True]})
    assert deal_fields(f, 0.03)["verdict"].tolist() == ["great", "good", "fair", "good"]


def test_place_is_unknown_without_address_and_quarter():
    d = synthetic(200)
    d["area"], d["loc_approx"], d["title"] = "Centro", False, "Appartamento"
    d.loc[:2, "loc_approx"] = True
    d.loc[1, "title"] = "Appartamento a Loreto"
    d.loc[2, "street"] = "via strada di piandera 19"
    out = fp.model_places(fp._ensure_cols(d))
    assert out["place_unknown"].tolist()[:4] == [True, False, False, False]


def test_val_colla_is_remote_by_name_or_by_point():
    d = synthetic(200)
    d["area"], d["loc_approx"], d["title"], d["dist_center_km"] = "Pregassona", False, "Appartamento", 2.0
    d.loc[:1, "loc_approx"] = True
    d.loc[0, "street"] = "via strada di piandera 19"
    d.loc[1, "title"] = "Appartamento a Cadro"
    d.loc[2, "dist_center_km"] = 11.4
    d.loc[3, ["dist_center_km", "area"]] = [11.4, "Mendrisio"]  # another municipality
    out = fp.model_places(fp._ensure_cols(d))
    assert out["place_remote"].tolist()[:5] == [True, False, True, False, False]
    assert not out["place_unknown"].any()


def test_estimate_without_the_stated_size():
    d = synthetic(300)
    d.loc[250:, "living_space_m2"] = np.nan
    d.loc[8, "living_space_m2"] *= 2  # twice the size its rooms and rent suggest
    df, _ = fit_fair_price(d)
    assert df.loc[:249, "fair_price_no_size"].notna().all() and df.loc[250:, "fair_price_no_size"].isna().all()
    assert df.loc[8, "deal_pct"] < -30  # a "deal" only if the size is right
    assert df.loc[8, "price"] / df.loc[8, "fair_price_no_size"] - 1 > -0.25


def test_estimate_without_the_advertisers_words():
    d = synthetic(300)
    d["street"] = "Via Roma 1"
    luxury = d.index % 5 == 0
    d.loc[luxury, "title"] = "Appartamento di lusso"
    d.loc[luxury, "price"] *= 1.5
    d.loc[1, ["title", "street"]] = ["Prima fila lago", "Riva Paradiso 4"]
    df, _ = fit_fair_price(d)
    ratio = df["fair_price"] / df["fair_price_plain_words"]
    assert (ratio[luxury] > 1.2).all() and (ratio[~luxury] == 1).all()  # the address still says "lakefront"
    assert df.loc[[0, 1], ["f_luxury", "f_lakefront"]].to_numpy().tolist() == [[True, False], [False, True]]


def test_building_evidence():
    d = synthetic(300, cheap=(), expensive=())
    d["loc_approx"] = False
    d["flat_id"] = d["key"]
    spot = d.loc[0, ["latitude", "longitude"]].to_numpy()
    d.loc[[1, 2, 3, 4], ["latitude", "longitude"]] = spot
    d.loc[[1, 2], "price"] *= 0.7  # two cheap flats in the building of flat 0
    d.loc[2, "flat_id"] = d.loc[1, "flat_id"]  # ... that are ads of one flat
    d.loc[3, "loc_approx"] = True  # on the same point by accident of its default pin
    d.loc[4, "flat_id"] = d.loc[0, "flat_id"]  # the flat itself, advertised twice
    df, _ = fit_fair_price(d)
    assert df.loc[0, "building_n"] == 1  # flat 1/2 only
    dev = np.log(df["price"] / df["fair_price"])
    assert df.loc[0, "building_dev_log"] == pytest.approx(dev[[1, 2]].mean(), abs=1e-3)
    assert df.loc[0, "building_dev_log"] < -0.25
    assert df.loc[3, "building_n"] == 0 and np.isnan(df.loc[3, "building_dev_log"])
    # without loc_approx a shared point may be a town's default pin: nothing is claimed
    df, _ = fit_fair_price(d.drop(columns="loc_approx"))
    assert (df["building_n"] == 0).all() and df["building_dev_log"].isna().all()


def test_ads_without_an_address_take_the_place_they_name():
    d = synthetic(200)
    d.loc[:19, "loc_approx"] = True
    d["loc_approx"] = d["loc_approx"].fillna(False).astype(bool)
    d.loc[:19, "area"] = "Centro"
    d.loc[:4, "title"] = "Trilocale a Besso"
    d.loc[5:9, "title"] = "Trilocale a Barbengo"
    d["place_conflict"] = None
    d.loc[10:14, "place_conflict"] = "Paradiso"
    d = fp._ensure_cols(d)
    m = fp.model_places(d)
    assert m["_area_fe"].iloc[[0, 5, 10, 15]].tolist() == ["Besso", "Lugano outskirts", "Paradiso", fp.NO_ADDRESS]
    exact = d[~d["loc_approx"]]
    assert m.loc[0, "_dist_center_km"] == exact.loc[exact["area"] == "Besso", "dist_center_km"].median()
    assert m.loc[15, "_dist_center_km"] == exact["dist_center_km"].median()
    pd.testing.assert_frame_equal(m.loc[20:, d.columns], d.loc[20:])  # the listing's own columns are untouched
    assert (m.loc[20:, "_latitude"] == d.loc[20:, "latitude"]).all()


def test_scam_limits():
    df = pd.DataFrame({"price": [1200.0, 1201.0, 40.0, 30.0], "latitude": 46.0, "longitude": 8.95})
    fair = np.array([2100.0, 2100.0, 100.0, 100.0])
    assert fp.too_good(df, fair, 1200.0, sale=False).tolist() == [True, False, True, True]
    assert fp.too_good(df, fair, 10.0, sale=False).tolist() == [False] * 4
    assert fp.too_good(df, fair, 10.0, sale=True).tolist() == [False, False, False, True]  # 70% below, any price


def test_flat_id_keeps_a_flats_ads_together():
    d = synthetic(100)
    d["flat_id"] = d["key"]
    d.loc[7, "flat_id"] = d.loc[3, "flat_id"]  # same flat at another price and place
    d.loc[8, "flat_id"] = None  # unknown: its own group
    g = fp.flat_groups(d)
    assert g[7] == g[3] and len(set(g)) == 99
    df, _ = fit_fair_price(d)
    assert df["key"].tolist() == d["key"].tolist()
    assert d.loc[3, "key"] not in df.loc[7, "comps"]


def test_sales_average_in_boosted_trees():
    d = synthetic(200).assign(offer_type="buy")
    df, info = fit_fair_price(d)
    assert info["method"] == "ridge+trees" and set(df["fair_method"]) == {"hedonic+trees"}
    assert (df["fair_price"] != df["hedonic_price"]).any() and info["r2"] > 0.8
    again, _ = fit_fair_price(d)
    assert (again["fair_price"] == df["fair_price"]).all()


def test_listing_kind_and_training_exclusion():
    titles = pd.DataFrame({"title": ["Cercasi SUBENTRANTE 3.5 locali", "Nachmieter gesucht", "Affitto temporaneo",
                                     "short-term rental lake view", "Appartamento vista lago", None]})
    assert listing_kind(titles).tolist() == ["takeover", "takeover", "short_term", "short_term", "regular", "regular"]
    d = synthetic(200)
    d.loc[:9, "title"] = "Cercasi subentrante"
    d.loc[:9, "price"] *= 5  # absurd prices on takeover ads must not move the model
    df, info = fit_fair_price(d)
    assert (df.loc[:9, "listing_kind"] == "takeover").all()
    assert info["n"] == 190 and info["kinds"]["takeover"] == 10
    assert df.loc[:9, "fair_price"].notna().all()  # still priced
    assert info["r2"] > 0.8


def test_fair_rent_fallback_no_m2_and_suspicious():
    d = synthetic(200)
    d.loc[10:14, "living_space_m2"] = np.nan
    d.loc[20, ["living_space_m2", "rooms"]] = [120.0, 4.5]
    d.loc[20, "price"] = 700.0  # ~50% below fair and < 1200 -> scam
    df, info = fit_fair_price(d)
    assert (df.loc[10:14, "model_confidence"] == "low").all()
    assert df.loc[10:14, "fair_price"].notna().all()
    assert info["fallback"]["n"] == 200
    # the no-m2 fallback is less certain than the full model
    assert df.loc[10:14, "fair_sigma_log"].min() > df.loc[df.model_confidence == "high", "fair_sigma_log"].max()
    assert df.loc[20, "suspicious"]


def test_fair_rent_median_fallback_small_sample():
    df, info = fit_fair_price(synthetic(20), min_listings=30)
    assert info["method"] == "median"
    assert df["fair_price"].notna().all()
    assert (df["model_confidence"] == "low").all()


# ---------------------------------------------------------------- percentile
def test_component_midrank_ties():
    v = pd.Series([10.0, 20.0, 20.0, 30.0, np.nan])
    everybody = pd.Series(True, index=v.index)
    p = component(v, everybody)
    # n=4; ranks 1, 2.5, 2.5, 4 -> 0, 50, 50, 100
    assert p.tolist()[:4] == [0.0, 50.0, 50.0, 100.0]
    assert np.isnan(p[4])
    # no variance (or a single value) carries no information
    assert component(pd.Series([5.0, 5.0, 5.0]), everybody[:3]).isna().all()
    assert component(pd.Series([7.0]), everybody[:1]).isna().all()


def test_component_ranks_other_rows_against_the_reference():
    v = pd.Series([1.0, 2.0, 3.0, 4.0, 2.0, 2.5, 9.0, 0.0, 2.0])
    ref = pd.Series([True] * 4 + [False] * 5)
    scorable = pd.Series([True] * 8 + [False])
    p = component(v, ref, scorable)
    # reference rows: 100 * rank / 3; the others: 100 * (less + equal / 2) / 4
    assert p.tolist()[:4] == [0.0, 33.3333, 66.6667, 100.0]
    assert p.tolist()[4:8] == [37.5, 50.0, 100.0, 0.0]
    assert np.isnan(p[8])  # neither
    # an outlier that is not in the reference leaves everybody else where they were
    assert component(v.replace(9.0, 900.0), ref, scorable)[:4].tolist() == p[:4].tolist()


# ---------------------------------------------------------------- score
def _scored_frame():
    return pd.DataFrame({
        "key": list("abcde"),
        "price": [1000.0, 1500, 2000, 2500, 400],
        "fair_price": [1500.0, 1500, 1500, 1500, 1500],
        "tax_delta_month": [0.0, -50, np.nan, 20, 0],
        "price_drop_pct": [0.0, 0, 5, 0, 0],
        "days_on_market": [10.0, 200, 30, np.nan, 5],
        "suspicious": [False, False, False, False, True],
        "fair_sigma_log": 0.1,
    }).assign(deal_pct=lambda d: (d.price / d.fair_price - 1) * 100)


def test_score_monotonic_in_value_and_suspicious_last():
    out, info = score(_scored_frame(), {"value": 1.0})
    assert info["tau2"] > TAU2_FLOOR
    assert out["key"].tolist() == ["a", "b", "c", "d", "e"]
    assert out["score"].tolist()[:4] == [100.0, 66.7, 33.3, 0.0]
    assert np.isnan(out["score"].iloc[-1]) and out["suspicious"].iloc[-1]
    assert out[out.suspicious][[c for c in out if c.startswith("comp_")]].isna().all().all()


def test_score_formula_weights_and_missing():
    w = {"value": 0.55, "tax": 0.25, "price_drop": 0.10, "market_time": 0.10, "bogus": 9}
    out = score(_scored_frame(), w)[0].set_index("key")
    # effective rent: NaN tax -> 0
    assert out.loc["c", "effective_price"] == 2000
    assert out.loc["b", "effective_deal_pct"] == pytest.approx((1450 / 1500 - 1) * 100)
    # tax signals (non-susp): a=0, b=50, c=0, d=-20 -> comps 50, 100, 50, 0
    assert out.loc[["a", "b", "c", "d"], "comp_tax"].tolist() == [50.0, 100.0, 50.0, 0.0]
    # market_time capped at 90: a=10, b=90, c=30, d=NaN -> 0, 100, 50, NaN
    assert out.loc["b", "comp_market_time"] == 100.0 and np.isnan(out.loc["d", "comp_market_time"])
    # d: market_time missing -> its weight dropped
    d = out.loc["d"]
    exp = (0.55 * d.comp_value + 0.25 * d.comp_tax + 0.10 * d.comp_price_drop) / 0.90
    assert d.score == np.floor(exp * 10 + 0.5) / 10
    a = out.loc["a"]
    exp_a = (0.55 * a.comp_value + 0.25 * a.comp_tax + 0.10 * a.comp_price_drop + 0.10 * a.comp_market_time)
    assert a.score == np.floor(exp_a * 10 + 0.5) / 10
    # value signal = shrunk deal on plain rent (not effective rent)
    assert a.comp_value == 100.0
    k = a.shrink_k
    assert out.loc["b", "deal_pct_adj"] == pytest.approx(0.0)
    assert a.deal_pct_adj == pytest.approx((np.exp(np.log(1000 / 1500) * k) - 1) * 100)


def test_zero_variance_component_is_dropped():
    f = _scored_frame().assign(price_drop_pct=0.0, days_on_market=0.0)
    out, info = score(f, {"value": 0.5, "price_drop": 0.25, "market_time": 0.25})
    assert out["comp_price_drop"].isna().all() and out["comp_market_time"].isna().all()
    assert info["components_used"] == ["value", "tax"]
    ok = ~out["suspicious"]
    assert (out.loc[ok, "score"] == np.floor(out.loc[ok, "comp_value"] * 10 + 0.5) / 10).all()


def test_tau2_from_variance_or_from_the_model():
    lr = pd.Series([-0.3, 0.0, 0.3, 0.1])
    sig = pd.Series([0.1, 0.1, 0.2, 0.2])
    everybody = pd.Series(True, index=lr.index)
    assert estimate_tau2(lr, sig, everybody) == pytest.approx(np.var(lr) - np.mean(sig ** 2))
    assert estimate_tau2(lr * 0, sig, everybody) == TAU2_FLOOR
    # the model ships price_sigma_log^2 = sigma^2 + tau2: read tau2 back, whatever the prices are
    assert estimate_tau2(lr * 0, sig, everybody, np.sqrt(sig ** 2 + 0.03)) == pytest.approx(0.03)
    assert estimate_tau2(lr, sig, everybody, sig * np.nan) == estimate_tau2(lr, sig, everybody)


def test_verdict_thresholds():
    assert [verdict_for(z) for z in (-9, -1.2816, -1.2815, -0.6745, -0.6744, 0, 0.6744, 0.6745, 1.2815, 1.2816, 9)] == \
        ["great", "great", "good", "good", "fair", "fair", "fair", "pricey", "pricey", "over", "over"]
    assert verdict_for(float("nan")) is None and verdict_for(None) is None


def test_deal_fields_by_hand():
    """Same inputs and expected values as tests/js/parity.test.mjs."""
    f = pd.DataFrame({
        "key": list("ABCDEF"),
        "price": [1500.0, 2000, 2600, 1300, 1550, 1580],
        "tax_delta_month": [-60.0, 0, 25, np.nan, -20, 0],
        "fair_price": [2000.0, 2000, 2000, 1800, 2000, 2000],
        "fair_sigma_log": [0.11, 0.25, 0.11, 0.25, 0.4, 0.4],
    })
    d = deal_fields(f, 0.05).set_index("key")
    # A: k = .05 / (.05 + .11^2); price_sigma = sqrt(.11^2 + .05); z = ln(1500 / 2000) / price_sigma
    assert d.loc["A", "shrink_k"] == pytest.approx(0.8051529790660226, abs=1e-12)
    assert d.loc["A", "price_sigma_log"] == pytest.approx(0.24919871588754225, abs=1e-12)
    assert d.loc["A", "deal_z"] == pytest.approx(-1.1544283903196568, abs=1e-12)
    # 2000 * (1 - (1500 / 2000)^k) + 60: the known tax saving is added in full, not shrunk
    assert d.loc["A", "saving_adj"] == pytest.approx(473.5178149299625, abs=1e-9)
    assert d.loc["A", "deal_pct_adj_eff"] == pytest.approx(-473.5178149299625 / 20, abs=1e-9)
    assert d.loc["A", "price_lo"] == pytest.approx(1453.2088426232906, abs=1e-9)
    assert d.loc["A", "price_lo"] * d.loc["A", "price_hi"] == pytest.approx(2000 ** 2)
    assert d.loc["C", "saving_adj"] == pytest.approx(-495.4258623777, abs=1e-9)
    assert d.loc["D", "saving_adj"] == pytest.approx(242.38705340034795, abs=1e-9)
    assert d["verdict"].tolist() == ["good", "fair", "pricey", "good", "fair", "fair"]


def test_tax_changes_savings_but_never_the_verdict():
    f = pd.DataFrame({"price": [2000.0, 1400], "fair_price": 2000.0, "fair_sigma_log": 0.17,
                      "price_sigma_log": 0.24, "tax_delta_month": [-900.0, 900]})
    d = deal_fields(f, 0.0287)
    assert d["verdict"].tolist() == ["fair", "great"]
    assert d["deal_z"].tolist() == [0.0, pytest.approx(math.log(0.7) / 0.24)]
    assert d["effective_price"].tolist() == [1100.0, 2300.0]
    assert d["saving_adj"].iloc[0] == 900.0
    assert deal_fields(f.drop(columns="tax_delta_month"), 0.0287)["verdict"].tolist() == ["fair", "great"]


def test_only_flats_on_this_market_are_scored():
    kinds = ["regular"] * 4 + ["takeover", "room", "abroad", "wanted", "not_flat", None, "regular", "regular"]
    f = pd.DataFrame({
        "key": list("abcdefghijkl"), "listing_kind": kinds,
        "price": [1400.0, 1800, 2000, 2600, 1700, 500, 700, 900, 100, 2200, 400, 1000],
        "fair_price": [2000.0] * 11 + [np.nan], "fair_sigma_log": 0.17, "price_sigma_log": 0.24,
        "suspicious": [False] * 10 + [True, False],
    })
    out, info = score(f, {"value": 1.0})
    m = out.set_index("key")
    assert m.index[m.scorable].tolist() == ["a", "e", "b", "c", "j", "d"]
    off = m.loc[list("fghikl")]
    assert off[["score", "comp_value", "cheaper_than"]].isna().all().all() and off["verdict"].isna().all()
    # reference = a, b, c, d, j; e (takeover) is ranked against them without joining them
    assert info["n_reference"] == 5
    assert m.loc[list("abcjd"), "comp_value"].tolist() == [100.0, 75.0, 50.0, 25.0, 0.0]
    assert m.loc["e", "comp_value"] == 80.0  # 4 of 5 are worse
    assert m.loc[list("abcjde"), "cheaper_than"].tolist() == [80.0, 60.0, 40.0, 20.0, 0.0, 80.0]
    assert m.loc["e", "verdict"] == "good" and m.loc["e", "checks"] == ["takeover"]


def test_evidence_component_ranks_open_questions():
    f = pd.DataFrame({
        "key": list("abcd"), "price": 1500.0, "fair_price": 2000.0, "fair_sigma_log": 0.17, "price_sigma_log": 0.24,
        "price_basis": ["unknown", "split", "unknown", "split"], "loc_approx": [True, True, False, False],
    })
    out, info = score(f, {"value": 0.7, "evidence": 0.3})
    m = out.set_index("key")
    assert m["n_checks"].to_dict() == {"a": 2, "b": 1, "c": 1, "d": 0}
    assert m["comp_evidence"].to_dict() == {"a": 0.0, "b": 50.0, "c": 50.0, "d": 100.0}
    assert m["score"].to_dict() == {"a": 0.0, "b": 50.0, "c": 50.0, "d": 100.0}  # same price: value drops out
    assert info["components_used"] == ["evidence"]


def test_score_fixture_is_current():
    """tests/fixtures/score_parity.json is what Python gives now (tests/js/parity.test.mjs checks JS)."""
    from pathlib import Path

    from scripts.make_score_fixture import build

    path = Path(__file__).parent / "fixtures" / "score_parity.json"
    stored, now = json.loads(path.read_text()), build()

    def same(a, b, where):
        if isinstance(a, dict):
            assert a.keys() == b.keys(), where
            for k in a:
                same(a[k], b[k], f"{where}.{k}")
        elif isinstance(a, list):
            assert len(a) == len(b), where
            for i, (x, y) in enumerate(zip(a, b)):
                same(x, y, f"{where}[{i}]")
        elif isinstance(a, float) or isinstance(b, float):
            assert a == pytest.approx(b, abs=1e-6), where
        else:
            assert a == b, where

    same(stored, now, "fixture")


# ---------------------------------------------------------------- pipeline
@dataclass
class FakeProfile:
    canton: str
    filing: str
    taxable_income: float
    taxable_wealth: float


TAX = {5192: 10000.0, 5210: 8800.0}  # Lugano ref, Paradiso cheaper


@pytest.fixture
def fake_modules(monkeypatch):
    geo = types.ModuleType("flatprice.geo")

    def assign_municipality(df):
        df = df.copy()
        df["municipality_bfs"] = [5192 if i % 3 else (5210 if i % 2 else 9999) for i in range(len(df))]
        df["municipality"] = df["municipality_bfs"].map({5192: "Lugano", 5210: "Paradiso", 9999: "Nowhere"})
        return df

    def assign_area(df):
        return df  # synthetic frame already has area + dist_center_km

    geo.assign_municipality = assign_municipality
    geo.assign_area = assign_area
    from flatprice import geo as real_geo
    for name in ("LUGANO_CENTER", "LUGANO_BFS", "LUGANO_QUARTERS",  # used by the estimate model card
                 "approximate_points", "place_conflict", "relocate_misplaced"):
        setattr(geo, name, getattr(real_geo, name))

    engine = types.ModuleType("flatprice.tax.engine")
    engine.TaxProfile = FakeProfile

    def annual_tax(profile, bfs):
        return {"total": TAX[bfs], "multiplier": 0.7 if bfs == 5192 else 0.6}

    def tax_delta_month(profile, bfs, reference_bfs):
        return (TAX[bfs] - TAX[reference_bfs]) / 12

    engine.annual_tax = annual_tax
    engine.tax_delta_month = tax_delta_month

    import flatprice
    import flatprice.tax
    monkeypatch.setitem(sys.modules, "flatprice.geo", geo)
    monkeypatch.setattr(flatprice, "geo", geo, raising=False)
    monkeypatch.setitem(sys.modules, "flatprice.tax.engine", engine)
    monkeypatch.setattr(flatprice.tax, "engine", engine, raising=False)


def test_pipeline(fake_modules):
    frame = synthetic(200)
    frame.loc[199, "active"] = False
    df, info = analyze_frame(frame)
    assert len(df) == 199
    for c in ["fair_price", "deal_pct", "suspicious", "tax_delta_month", "tax_annual", "effective_price",
              "comp_value", "comp_tax", "comp_price_drop", "comp_market_time", "score", "municipality",
              "fair_sigma_log", "price_sigma_log", "shrink_k", "deal_pct_adj_eff", "deal_z", "cheaper_than",
              "price_lo", "price_hi", "scorable", "checks", "pros", "n_checks", "comp_evidence", "verdict",
              "listing_kind"]:
        assert c in df.columns
    para = df[df.municipality == "Paradiso"]
    assert (para["tax_delta_month"] == -100).all()
    assert df[df.municipality == "Nowhere"]["tax_delta_month"].isna().all()
    assert df[df.municipality == "Lugano"]["tax_delta_month"].eq(0).all()
    assert df["score"].iloc[0] >= df["score"].dropna().iloc[-1]
    assert info["counts"]["listings"] == 199 and info["counts"]["input"] == 200
    assert info["model"]["r2"] > 0.8
    assert info["scoring"]["tau2"] >= info["scoring"]["tau2_floor"]
    assert "p_below_fair" not in df.columns
    assert info["counts"]["verdicts"] and info["scoring"]["n_reference"] == info["counts"]["scorable"]
    assert sum(info["counts"]["verdicts"].values()) == int((df.scorable & df.verdict.notna()).sum())
    munis = {m["municipality"]: m for m in info["stats"]["municipalities"]}
    assert munis["Paradiso"]["tax_delta_month"] == -100 and munis["Nowhere"]["tax_delta_month"] is None
    assert munis["Lugano"]["multiplier"] == 0.7
    assert {a["area"] for a in info["stats"]["areas"]} == set(AREAS)
    json.dumps(info)  # serializable


def analyze_frame(frame):
    from flatprice.analysis.pipeline import analyze
    return analyze(frame, Config())


# ---------------------------------------------------------------- kinds, plausibility, history
def test_listing_kind_room_and_abroad():
    df = pd.DataFrame({
        "title": ["Stanza in centro a Lugano", "Affittasi camera in appartamento condiviso", "Posti letto per lavoratori",
                  "Appartamento con 2 camere da letto", "Appartamento a Porlezza 3 locali", "Villa in Cunardo",
                  "Appartamento vista lago", "Appartamento vista lago a Luino"],
        "street": ["", "", "", "Via Roma 1", "", "Cunardo", "", "Luino - Portovaltravaglia"],
        "offer_type": ["rent"] * 6 + ["buy", "buy"],
    })
    assert listing_kind(df).tolist() == ["room", "room", "room", "regular", "abroad", "abroad", "regular", "abroad"]


def test_clean_drops_room_count_implausible_for_price():
    df = synthetic(10)
    df.loc[0, ["price", "rooms"]] = [800, 15.0]  # one room of a shared flat, "15 rooms"
    out = clean(df)
    assert math.isnan(out.loc[0, "rooms"]) and out.loc[1:, "rooms"].notna().all()


@pytest.mark.parametrize("title, kind", [
    ("Cerco appartamento 3.5 locali a Lugano", "wanted"),
    ("Cercasi subentrante per appartamento 3.5", "takeover"),
    ("Cerchiamo inquilino per appartamento", "regular"),
    ("Ufficio in centro", "not_flat"),
    ("Appartamento/ufficio 4.5 locali", "regular"),
    ("Posteggio coperto", "not_flat"),
    ("Appartamento 3.5 locali con posteggio", "regular"),
    ("Appartamento con cabina armadio", "regular"),
    ("Stanza per studentessa", "room"),
    ("Camere in affitto a Lugano", "room"),
    ("Appartamento con 2 camere in centro", "regular"),
    ("Wohnung, unbefristet", "regular"),
    ("Wohnung befristet", "short_term"),
    ("Si affitta monolocale per 2 mesi", "short_term"),
    ("4,5 ammobiliato massimo 10mesi", "short_term"),
    ("Monolocale arredato a Paradiso minimo 1 mese", "short_term"),
    ("Flexible Apartment from 1 Month", "short_term"),
    ("3 Zi-Wohnung möbliert, temporär", "short_term"),
    ("Subaffitto appartamento a Gandria", "short_term"),
    ("Appartamento 3.5 a 2 minuti dal lago", "regular"),
    ("2.5 locali, primo mese gratis", "regular"),
    ("Subentrante ufficio Via Peri 9a", "not_flat"),
    ("Cabina professionale in subaffitto", "not_flat"),
])
def test_listing_kind_rental_titles(title, kind):
    assert listing_kind(pd.DataFrame({"title": [title], "offer_type": ["rent"]})).tolist() == [kind]


@pytest.mark.parametrize("title, kind", [
    ("Stabile di 6 appartamenti", "building"),
    ("Palazzina signorile, appartamento 4.5", "regular"),
    ("Appartamento in stabile di recente costruzione", "regular"),
    ("Casa indipendente con giardino", "building"),
    ("Stabile a reddito, nuda proprietà", "encumbered"),
    ("Villa a Dubai", "abroad"),
])
def test_listing_kind_sale_titles(title, kind):
    assert listing_kind(pd.DataFrame({"title": [title], "offer_type": ["buy"]})).tolist() == [kind]


def test_listing_kind_category_and_postcode():
    df = pd.DataFrame({
        "title": ["Luminosa e centrale", "Weekly stay", "Bella vista", "Bella vista", "Bella vista"],
        "categories": [["SINGLE_ROOM"], ["SINGLE_ROOM"], [], [], []],
        "postal_code": ["6900", None, "21016", "CH-6900", ""],
    })
    assert listing_kind(df).tolist() == ["room", "short_term", "abroad", "regular", "regular"]


def test_clean_low_sale_rate_blames_the_price_when_the_size_is_normal():
    df = synthetic(6).iloc[:4].copy()
    df["offer_type"] = "buy"
    df["price"] = [150_000.0, 150_000.0, 900_000.0, 900_000.0]
    df["living_space_m2"], df["rooms"] = [115.0, 390.0, 110.0, 110.0], [4.5, 2.5, 4.5, 4.5]
    out = clean(df, offer_type="buy")
    assert out["data_suspect"].tolist() == [True, False, False, False]
    assert out.loc[0, "living_space_m2"] == 115
    assert math.isnan(out.loc[1, "living_space_m2"])  # 156 m2 per room: the size is wrong


def test_clean_large_flats_and_unfurnished_titles():
    df = synthetic(6)
    df.loc[[0, 1, 2], "living_space_m2"], df.loc[[0, 1, 2], "rooms"] = [450.0, 450.0, 700.0], 8.5
    df.loc[[0, 1, 2], "price"] = [9000.0, 1500.0, 14000.0]
    df["title"] = ["a", "b", "c", "Appartamento non arredato", "Unfurnished flat", "Appartamento arredato"]
    df["is_furnished"] = [False, False, False, True, False, False]
    out = clean(df)
    assert out.loc[0, "living_space_m2"] == 450  # CHF 20 per m2: a large flat, not a typo
    assert out.loc[[1, 2], "living_space_m2"].isna().all()
    assert out["is_furnished"].tolist() == [False, False, False, False, False, True]


def test_with_history_adds_recent_delisted_rows_for_training_only():
    from flatprice.analysis.pipeline import _published, with_history

    frame = synthetic(60)
    frame["last_seen"] = "2026-11-20"
    frame.loc[50:, "active"] = False
    frame.loc[58:, "last_seen"] = "2026-06-01"  # delisted too long ago
    # a delisted ad of a flat that is still listed (same point, rooms and m2, another price)
    frame.loc[50, ["latitude", "longitude", "rooms", "living_space_m2"]] = frame.loc[0, ["latitude", "longitude", "rooms", "living_space_m2"]].to_numpy()
    frame.loc[50, "price"] = frame.loc[0, "price"] + 100
    frame.loc[[1, 51], "living_space_m2"] = np.nan  # a missing m2 must not make two flats "the same"
    active = clean(frame)
    out = with_history(active, frame, "rent", days=90)
    hist = out[out["_train_only"]]
    assert sorted(hist["key"]) == [f"homegate:{i}" for i in range(51, 58)]
    assert _published(out)["key"].tolist() == active["key"].tolist()
    assert with_history(active, frame, "rent", days=0)["_train_only"].sum() == 0


def test_train_only_rows_train_but_are_not_evaluated():
    df = synthetic(120, seed=3)
    df["_train_only"] = [i >= 80 for i in range(120)]
    out, info = fit_fair_price(df)
    assert out["fair_price"].notna().all()
    assert info["high"]["n_cv"] == 80  # CV metrics on the published rows only
    assert info["n"] == 120  # but all rows trained the model


def test_flat_key_keeps_missing_values_apart_from_nothing():
    from flatprice.analysis.fair_price import dup_groups, flat_key

    df = pd.DataFrame({"latitude": [46.0, 46.1, 46.0], "longitude": [8.9, 8.9, 8.9], "rooms": [3.0, 2.0, 3.0],
                       "living_space_m2": [np.nan, np.nan, np.nan], "price": [1500.0, 900.0, 1500.0]})
    key = flat_key(df)
    assert key.notna().all() and key[0] == key[2] != key[1]
    g = dup_groups(df)
    assert g[0] == g[2] != g[1]
