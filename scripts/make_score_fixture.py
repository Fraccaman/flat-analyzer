"""Write tests/fixtures/score_parity.json: listings as the site ships them and the
Python results (flatprice.analysis.score) for other tax profiles and weights, which
tests/test_analysis.py and tests/js/parity.test.mjs both check.

    uv run python scripts/make_score_fixture.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from flatprice.analysis.score import score  # noqa: E402
from flatprice.offers import profile  # noqa: E402
from flatprice.site.build import listings_records  # noqa: E402

NAN = float("nan")
# CHF/month against Lugano (5192): the default profile, another one, and one that pays no tax.
TAX = {
    "default": {5192: 0.0, 5210: -182.4234, 5196: -67.2071},
    "other": {5192: 95.25, 5210: -310.5, 5196: 12.75},
    "no_tax": {5192: 0.0, 5210: 0.0, 5196: 0.0},
}
MIXED = {"value": 0.4, "evidence": 0.2, "tax": 0.25, "price_drop": 0.05, "market_time": 0.05, "yield": 0.05}

COLUMNS = ["key", "price", "fair_price", "living_space_m2", "municipality_bfs", "listing_kind", "suspicious",
           "price_drop_pct", "days_on_market", "price_basis", "loc_approx", "hedonic_price", "comps_price",
           "comps_spread", "fair_price_no_size", "building_n", "building_dev_log", "title"]
RENT_ROWS = [
    ("cheap", 1400, 2000, 80, 5192, "regular", False, 0, 12, "split", False, 2050, 1950, 0.10, 1900, 2, -0.02, "Appartamento"),
    ("cheap_size", 1500, 2050, 110, 5210, "regular", False, 0, 40, "unknown", True, 2300, 1800, 0.35, 1550, 0, NAN, "Vista lago"),
    ("good", 1650, 2000, 85, 5196, "regular", False, 5, 95, "split", False, 2000, 2000, 0.20, 2100, 3, -0.20, "Via Roma"),
    ("fair", 2000, 2000, 85, 5192, "regular", False, 0, 3, "split", False, 1980, 2020, 0.15, 2000, 1, 0.05, None),
    ("fair_low_tax", 2010, 2000, 85, 5210, "regular", False, 0, 3, "unknown", False, 2100, 1900, 0.15, 2000, 0, NAN, "x"),
    ("fair_twin", 2010, 2000, 85, 5210, None, None, 0, 3, "unknown", False, 2100, 1900, 0.15, 2000, 0, NAN, "x"),
    ("pricey", 2500, 2000, 90, 5192, "regular", False, 0, 200, "split", True, 2050, 1950, 0.18, 2000, 0, NAN, "x"),
    ("over", 3100, 2000, 90, 9999, "regular", False, 0, NAN, "split", False, 2050, 1950, NAN, 2000, 0, NAN, "x"),
    ("no_size", 1300, 1800, NAN, 5196, "regular", False, 0, 20, "unknown", False, 1800, NAN, NAN, NAN, 0, NAN, "Mansarda"),
    ("bare", 1700, 1900, NAN, NAN, "regular", False, NAN, NAN, None, None, NAN, NAN, NAN, NAN, NAN, NAN, None),
    ("takeover", 1500, 2000, 80, 5210, "takeover", False, 0, 8, "split", False, 2000, 2000, 0.12, 1950, 0, NAN, "Subentro"),
    ("takeover_dear", 3300, 2000, 80, 5192, "takeover", False, 0, 8, "split", False, 2000, 2000, 0.12, 1950, 0, NAN, "Subentro"),
    ("room", 700, 1600, NAN, 5192, "room", False, 0, 8, "unknown", False, 1600, NAN, NAN, NAN, 0, NAN, "Stanza"),
    ("abroad", 900, 1900, 90, 5210, "abroad", False, 0, 8, "split", False, 1900, 1900, 0.2, 1800, 0, NAN, "Porlezza"),
    ("wanted", 1500, 2000, 80, 5192, "wanted", False, 0, 8, "split", False, 2000, 2000, 0.2, 1900, 0, NAN, "Cerco"),
    ("suspicious", 700, 2000, 80, 5210, "regular", True, 0, 8, "split", False, 2000, 2000, 0.2, 1900, 0, NAN, "x"),
    ("no_fair", 1500, NAN, NAN, 5210, "regular", False, 0, 8, "split", False, NAN, NAN, NAN, NAN, 0, NAN, "x"),
]


def rent_frame() -> pd.DataFrame:
    df = pd.DataFrame(RENT_ROWS, columns=COLUMNS)
    m2 = df["living_space_m2"].notna()
    df["fair_sigma_log"] = m2.map({True: 0.1712345678, False: 0.2543210987})
    df["price_sigma_log"] = (df["fair_sigma_log"] ** 2 + 0.03) ** 0.5
    return df


def buy_frame() -> pd.DataFrame:
    """Sales: prices x 450, no split / unknown rents, another non-regular kind, a yield."""
    df = rent_frame().drop(columns="price_basis")
    for c in ["price", "fair_price", "hedonic_price", "comps_price", "fair_price_no_size"]:
        df[c] = df[c] * 450
    df["listing_kind"] = df["listing_kind"].replace({"takeover": "regular", "room": "building", "wanted": "encumbered"})
    df["gross_yield_pct"] = [4.4, 4.1, 3.6, 3.0, 3.1, 3.1, 2.5, 2.0, 4.0, None, 4.0, 1.9, None, 5.0, 3.9, 9.0, None]
    return df


def with_tax(df: pd.DataFrame, name: str) -> pd.DataFrame:
    return df.assign(tax_delta_month=df["municipality_bfs"].map(TAX[name]))


VIEWER = ["score", "verdict", "deal_z", "effective_price", "saving", "saving_adj", "deal_pct_adj_eff", "comp_tax"]


def results(df: pd.DataFrame, weights: dict, offer: str) -> dict:
    out, _ = score(df, weights, offer)
    rows = out.set_index("key")[VIEWER].astype(object)
    return {k: {c: (None if pd.isna(v) else v) for c, v in r.items()} for k, r in rows.iterrows()}


def build() -> dict:
    out: dict = {"tax": {n: {str(b): v for b, v in t.items()} for n, t in TAX.items()}}
    for offer, frame in (("rent", rent_frame()), ("buy", buy_frame())):
        default = profile(offer).default_weights
        shipped, info = score(with_tax(frame, "default"), default, offer)
        out[offer] = {
            "scoring": info,
            "listings": listings_records(shipped),
            "cases": [{"tax": t, "weights": w, "expected": results(with_tax(frame, t), w, offer)}
                      for t in TAX for w in (default, MIXED)],
        }
    return json.loads(json.dumps(out))


if __name__ == "__main__":
    path = ROOT / "tests" / "fixtures" / "score_parity.json"
    path.write_text(json.dumps(build(), indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {path}")
