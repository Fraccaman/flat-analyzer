"""Pricing a flat that is not listed (flatprice.analysis.estimate)."""

from __future__ import annotations

import json
import math

import pandas as pd
import pytest

from flatprice.analysis import fair_price as fp
from flatprice.analysis.estimate import Z50, Z80, boost_inputs, comps_pool, estimate, regressors
from flatprice.config import Config
from tests.test_analysis import fake_modules, synthetic  # noqa: F401 (fixture)


@pytest.fixture
def fitted(fake_modules):  # noqa: F811
    from flatprice.analysis.pipeline import analyze

    df, info = analyze(synthetic(200), Config())
    return df, info


def _prop(row) -> dict:
    return {"living_space_m2": float(row["living_space_m2"]), "rooms": float(row["rooms"]),
            "dist_center_km": float(row["dist_center_km"]), "dist_lake_km": None, "area": row["area"],
            "year_built": None if pd.isna(row["year_built"]) else row["year_built"],
            "has_balcony": bool(row["has_balcony"]), "has_elevator": bool(row["has_elevator"]),
            "latitude": float(row["latitude"]), "longitude": float(row["longitude"])}


def test_card_is_json_and_complete(fitted):
    _, info = fitted
    card = info["estimator"]
    json.dumps(card)
    assert set(card["classes"]) <= {"high", "low"} and "high" in card["classes"]
    hi = card["classes"]["high"]
    assert len(hi["names"]) == len(hi["beta"]) and hi["names"][0] == "intercept"
    assert hi["sigma"] > 0 and hi["tau2"] > 0
    # sigma and tau2 split the CV error of flats with m2; their sum is that error
    assert hi["sigma"] ** 2 + hi["tau2"] == pytest.approx(info["model"]["rmse_log"] ** 2)


@pytest.mark.parametrize("with_m2", [True, False])
def test_inputs_match_the_model_design(with_m2):
    """The card rebuilds exactly the inputs fair_price builds for a row, for both models."""
    raw = synthetic(200)
    raw["dist_lake_km"] = raw["dist_center_km"] * 0.6
    raw["title"] = ["Attico di lusso con vista lago", "Prima fila lago con piscina", "Bilocale con giardino", ""] * 50
    raw["floor"] = [None, 0, 2, 7] * 50
    df, ctx, _, _ = fp.prepare(raw)
    card = {"ctx": {**ctx.__dict__, "f_utilities_mean": 1.0}, "high_floor": fp.HIGH_FLOOR, "year_buckets": fp.YEAR_BUCKETS,
            "clip": {"dist_center_km": fp.DIST_CLIP, "dist_lake_km": fp.LAKE_CLIP},
            "size": {"ref": fp.SIZE_REF, "knots": fp.SIZE_KNOTS, "studio_rooms": fp.STUDIO_ROOMS}}
    X, names, _ = fp._design(df, ctx, with_m2, fp.ModelSpec())
    Z, inputs = fp._boost_inputs(df, ctx, fp.ModelSpec())
    for i in range(0, 200, 7):
        row = df.iloc[i]
        prop = {**_prop(row), "dist_lake_km": row["dist_lake_km"], "floor": None if pd.isna(row["floor"]) else row["floor"],
                "attic": "attico" in row["title"].lower(),
                **{c[2:]: bool(row[c]) for c in ("f_lake_view", "f_renovated", "f_garden", *fp.WORD_FLAGS)}}
        x = regressors(card, "high" if with_m2 else "low", prop)
        assert [x[n] for n in names] == pytest.approx(X[i].tolist())
        if with_m2:
            z = boost_inputs(card, prop)
            assert [z[n] for n in inputs] == pytest.approx(Z[i].tolist(), nan_ok=True)


def test_estimate_ranges_and_comparables(fitted):
    df, info = fitted
    card = info["estimator"]
    pool = comps_pool(df)
    row = df.iloc[50]
    est = estimate(card, _prop(row), pool)
    assert est["class"] == "high"
    lo50, hi50 = est["range50"]
    lo80, hi80 = est["range80"]
    assert lo80 < lo50 < est["fair"] < hi50 < hi80
    assert est["sigma_pred"] == pytest.approx(math.sqrt(est["sigma"] ** 2 + est["tau2"]))
    assert hi80 / est["fair"] == pytest.approx(math.exp(Z80 * est["sigma_pred"]))
    assert hi50 / est["fair"] == pytest.approx(math.exp(Z50 * est["sigma_pred"]))
    assert est["per_m2"] == pytest.approx(est["fair"] / row["living_space_m2"])
    # the listing's own fair price (out-of-fold, so not identical) is close to the estimate
    assert est["fair"] == pytest.approx(row["fair_price"], rel=0.15)
    # comparables are shown, but do not move the estimate
    assert 3 <= len(est["comps"]) <= card["comps"]["k"]
    assert [c["dist"] for c in est["comps"]] == sorted(c["dist"] for c in est["comps"])
    assert min(c["adjusted"] for c in est["comps"]) <= est["comps_price"] <= max(c["adjusted"] for c in est["comps"])
    alone = estimate(card, _prop(row), [])
    assert alone["fair"] == est["fair"] and alone["comps"] == [] and alone["comps_price"] is None


def test_comparables_prefer_exact_addresses(fitted):
    df, info = fitted
    card, prop = info["estimator"], _prop(df.iloc[50])
    pool = [{**p, "loc_approx": i % 2 == 0} for i, p in enumerate(comps_pool(df))]
    exact = {p["key"] for p in pool if not p["loc_approx"]}
    assert {c["key"] for c in estimate(card, prop, pool)["comps"]} <= exact
    # with too few exact ones the others are better than nothing
    only_pins = [{**p, "loc_approx": True} for p in pool]
    assert estimate(card, prop, only_pins)["comps"]


def test_estimate_monotonic_in_size_and_fallbacks(fitted):
    df, info = fitted
    card = info["estimator"]
    base = _prop(df.iloc[10])
    small = estimate(card, {**base, "living_space_m2": 50.0, "rooms": 2.5})
    big = estimate(card, {**base, "living_space_m2": 120.0, "rooms": 4.5})
    assert big["fair"] > small["fair"]
    # rooms only -> low-confidence class (if fitted), nothing -> None
    only_rooms = estimate(card, {**base, "living_space_m2": None})
    assert only_rooms is None or only_rooms["class"] == "low"
    assert estimate(card, {"area": "Centro"}) is None
    # an area without its own effect counts as "other"
    unknown = regressors(card, "high", {**base, "area": "Nowhere"})
    assert not any(v for k, v in unknown.items() if k.startswith("area_") and k != "area_other")


def test_site_ships_the_card(fitted, tmp_path):
    from flatprice.site.build import build_site

    df, info = fitted
    build_site(df, info, Config(), tmp_path, tax_tables={})
    data = json.loads((tmp_path / "data.json").read_text())
    card = data["estimator"]
    assert card["classes"]["high"]["beta"] == pytest.approx(info["estimator"]["classes"]["high"]["beta"], rel=1e-9)
    assert card["geo"]["quarters"]["Centro"] == [46.0037, 8.9511]


FIXTURE = __import__("pathlib").Path(__file__).parent / "fixtures" / "estimate_parity.json"


def test_parity_fixture_matches_python():
    """tests/js/estimate.test.mjs checks web/estimate.js against the same file."""
    from flatprice import geo

    fx = json.loads(FIXTURE.read_text())
    assert "boost" in fx["models"]["buy"]["card"]["classes"]["high"]
    assert "boost" not in fx["models"]["rent"]["card"]["classes"]["high"]
    for model in fx["models"].values():
        for prop, expected in zip(fx["props"], model["results"], strict=True):
            got = estimate(model["card"], prop, model["pool"])
            for k in ("class", "method"):
                assert got[k] == expected[k]
            for k in ("fair", "hedonic", "sigma", "sigma_pred"):
                assert got[k] == pytest.approx(expected[k], rel=1e-12)
            assert got["comps_price"] == (expected["comps_price"] and pytest.approx(expected["comps_price"], rel=1e-12))
            assert got["range80"] == pytest.approx(expected["range80"], rel=1e-12)
            assert [c["key"] for c in got["comps"]] == [c["key"] for c in expected["comps"]]
    for p in fx["places"].values():
        row = geo.assign_area(pd.DataFrame({"latitude": [p["lat"]], "longitude": [p["lon"]]})).iloc[0]
        assert (None if pd.isna(row["municipality_bfs"]) else int(row["municipality_bfs"])) == p["bfs"]
        assert row["area"] == p["area"] or (row["area"] is None and p["area"] is None)
        assert row["dist_lake_km"] == pytest.approx(p["dist_lake_km"], rel=1e-9)
