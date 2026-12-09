"""Pricing a flat that is not listed (flatprice.analysis.estimate)."""

from __future__ import annotations

import json
import math

import pandas as pd
import pytest

from flatprice.analysis import fair_price as fp
from flatprice.analysis.estimate import Z50, Z80, comps_pool, estimate, regressors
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
    assert hi["sigma_hedonic"] > 0 and hi["tau2"] >= 0


def test_regressors_match_the_model_design(fitted):
    """The card rebuilds exactly the regressors fair_price._design builds for the row."""
    df, info = fitted
    card = info["estimator"]
    names = card["classes"]["high"]["names"]
    row = df.iloc[[7]].copy()
    m = fp.add_features(fp._ensure_cols(row))
    m["_area_fe"] = row["area"].where(row["area"].isin(card["ctx"]["areas"]), "other").to_numpy()
    ctx = fp._Ctx(card["ctx"]["areas"], card["ctx"]["dist_fill"], card["ctx"]["lake_fill"], card["ctx"]["rooms_per_m2"])
    X, design_names, _ = fp._design(m, ctx, True, fp.ModelSpec())
    assert design_names == names
    x = regressors(card, "high", _prop(row.iloc[0]))
    # "utilities" is the training share for a new flat; every synthetic listing states it
    assert card["ctx"]["f_utilities_mean"] == 1.0
    assert [x[n] for n in names] == pytest.approx(X[0].tolist())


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
    if est["method"] == "blend":
        assert 3 <= len(est["comps"]) <= card["comps"]["k"]
        assert [c["dist"] for c in est["comps"]] == sorted(c["dist"] for c in est["comps"])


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
    for prop, expected in zip(fx["props"], fx["results"]):
        got = estimate(fx["card"], prop, fx["pool"])
        if expected is None:
            assert got is None
            continue
        for k in ("class", "method"):
            assert got[k] == expected[k]
        for k in ("fair", "sigma", "sigma_pred"):
            assert got[k] == pytest.approx(expected[k], rel=1e-12)
        assert got["range80"] == pytest.approx(expected["range80"], rel=1e-12)
        assert [c["key"] for c in got["comps"]] == [c["key"] for c in expected["comps"]]
    for p in fx["places"].values():
        row = geo.assign_area(pd.DataFrame({"latitude": [p["lat"]], "longitude": [p["lon"]]})).iloc[0]
        assert (None if pd.isna(row["municipality_bfs"]) else int(row["municipality_bfs"])) == p["bfs"]
        assert row["area"] == p["area"] or (row["area"] is None and p["area"] is None)
        assert row["dist_lake_km"] == pytest.approx(p["dist_lake_km"], rel=1e-9)
