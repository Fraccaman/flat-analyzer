"""Write tests/fixtures/estimate_parity.json: per offer type a model card and a
comparables pool, flats to price and the Python results (flatprice.analysis.estimate + geo), which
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
TITLES = ["Appartamento", "Attico di lusso con vista lago", "Bilocale con giardino", "Residenza con piscina",
          "Prima fila lago, terrazza", "Appartamento rinnovato", "Trilocale"]


def fit_card(offer_type: str):
    """(model card as the site ships it, comparables pool) of a synthetic market."""
    import pandas as pd

    df = synthetic(120, seed=3)
    df["dist_lake_km"] = (df["dist_center_km"] * 0.6).round(3)
    df.loc[df.index % 4 == 0, "living_space_m2"] = None  # fits the rooms-only class too
    df["year_built"] = pd.to_numeric(df["year_built"], errors="coerce")
    df["floor"] = [None if i % 3 == 0 else i % 7 for i in range(len(df))]
    df["title"] = [TITLES[i % len(TITLES)] for i in range(len(df))]
    df["loc_approx"] = df.index % 5 == 0
    df["offer_type"] = offer_type
    fitted, info = fit_fair_price(df)
    card = json.loads(json.dumps(model_card(info, offer_type)))
    return card, comps_pool(fitted.assign(suspicious=False))[:60]


def build() -> dict:
    import pandas as pd

    props = [
        {"living_space_m2": 85.0, "rooms": 3.5, "dist_center_km": 1.2, "dist_lake_km": 0.3, "area": "Centro",
         "latitude": 46.003, "longitude": 8.951, "has_balcony": True, "year_built": 1985, "luxury": True},
        {"living_space_m2": 45.0, "rooms": None, "dist_center_km": 9.5, "dist_lake_km": None, "area": "Nowhere",
         "latitude": 46.02, "longitude": 8.97, "is_furnished": True, "floor": 0},
        {"living_space_m2": 170.0, "rooms": 5.5, "dist_center_km": 2.0, "dist_lake_km": 4.0, "area": "Besso",
         "latitude": 46.009, "longitude": 8.941, "attic": True, "lake_view": True, "garden": True, "floor": 6,
         "year_built": 2020, "has_parking": True, "has_elevator": True, "renovated": True, "lakefront": True,
         "pool": True},
        {"living_space_m2": 70.0, "rooms": 2.5, "dist_center_km": 0.5, "area": "Molino"},  # no coords: no comparables
        {"living_space_m2": 28.0, "rooms": 1.0, "dist_center_km": 0.8, "dist_lake_km": 0.2, "area": "Paradiso",
         "latitude": 45.99, "longitude": 8.946, "lake_view": True},
        {"living_space_m2": None, "rooms": 3.5, "dist_center_km": 1.0, "area": "Paradiso",
         "latitude": 45.99, "longitude": 8.946},
    ]
    models = {}
    for offer in ("rent", "buy"):  # linear model only / averaged with boosted trees
        card, pool = fit_card(offer)
        models[offer] = {"card": card, "pool": pool, "results": [estimate(card, p, pool) for p in props]}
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
    return {"models": models, "props": props, "places": places}


if __name__ == "__main__":
    out = ROOT / "tests" / "fixtures" / "estimate_parity.json"
    out.write_text(json.dumps(build(), sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"wrote {out}")
