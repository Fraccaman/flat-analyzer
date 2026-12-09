"""Write tests/fixtures/estimate_parity.json: a model card, a comparables pool,
flats to price and the Python results (flatprice.analysis.estimate + geo), which
tests/test_estimate.py and tests/js/estimate.test.mjs both check.

    uv run python scripts/make_estimate_fixture.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from flatprice import geo  # noqa: E402
from flatprice.analysis.estimate import comps_pool, estimate, model_card  # noqa: E402
from flatprice.analysis.fair_price import fit_fair_price  # noqa: E402
from tests.test_analysis import synthetic  # noqa: E402

POINTS = {  # name: (lat, lon)
    "lugano_centro": (46.0050, 8.9500),
    "lake_lugano": (45.9850, 8.9750),
    "paradiso": (45.9890, 8.9460),
    "massagno": (46.0130, 8.9430),
    "pregassona": (46.0240, 8.9720),
    "outside": (47.3769, 8.5417),
}


def build() -> dict:
    import pandas as pd

    df = synthetic(120, seed=3)
    df["dist_lake_km"] = (df["dist_center_km"] * 0.6).round(3)
    df.loc[df.index % 4 == 0, "living_space_m2"] = None  # fits the rooms-only class too
    df["year_built"] = pd.to_numeric(df["year_built"], errors="coerce")
    df["price"] = df.pop("rent_gross") if "rent_gross" in df.columns else df["price"]
    fitted, info = fit_fair_price(df)
    card = model_card(info, "rent")
    card = json.loads(json.dumps(card))  # what the site ships
    pool = comps_pool(fitted.assign(suspicious=False))[:60]
    props = [
        {"living_space_m2": 85.0, "rooms": 3.5, "dist_center_km": 1.2, "dist_lake_km": 0.3, "area": "Centro",
         "latitude": 46.003, "longitude": 8.951, "has_balcony": True, "year_built": 1985},
        {"living_space_m2": 45.0, "rooms": None, "dist_center_km": 9.5, "dist_lake_km": None, "area": "Nowhere",
         "latitude": 46.02, "longitude": 8.97, "is_furnished": True, "floor": 0},
        {"living_space_m2": 140.0, "rooms": 5.5, "dist_center_km": 2.0, "dist_lake_km": 4.0, "area": "Besso",
         "latitude": 46.009, "longitude": 8.941, "attic": True, "lake_view": True, "garden": True, "floor": 6,
         "year_built": 2020, "has_parking": True, "has_elevator": True, "renovated": True},
        {"living_space_m2": 70.0, "rooms": 2.5, "dist_center_km": 0.5, "area": "Molino"},  # no coords: hedonic
        {"living_space_m2": None, "rooms": 3.5, "dist_center_km": 1.0, "area": "Paradiso",
         "latitude": 45.99, "longitude": 8.946},
    ]
    results = [estimate(card, p, pool) for p in props]
    fc = geo.load_municipalities_geojson()
    places = {}
    for name, (lat, lon) in POINTS.items():
        row = geo.assign_area(pd.DataFrame({"latitude": [lat], "longitude": [lon]})).iloc[0]
        bfs = row["municipality_bfs"]
        places[name] = {
            "lat": lat, "lon": lon,
            "bfs": None if pd.isna(bfs) else int(bfs),
            "municipality": row["municipality"],
            "area": row["area"],
            "dist_center_km": float(row["dist_center_km"]),
            "dist_lake_km": float(row["dist_lake_km"]),
        }
    assert fc.get("lakes")
    return {"card": card, "pool": pool, "props": props, "results": results, "places": places}


if __name__ == "__main__":
    out = ROOT / "tests" / "fixtures" / "estimate_parity.json"
    out.write_text(json.dumps(build(), indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out}")
