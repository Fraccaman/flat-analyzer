import json
import math
import re

import numpy as np
import pandas as pd

from flatprice.config import Config
from flatprice.site.build import build_site
from flatprice.site.flat_pages import Market, _alternatives


def _df():
    return pd.DataFrame({
        "portal": ["homegate", "homegate", "flatfox"],
        "portal_id": ["1", "2", "x"],
        "url": ["https://a/1", "https://a/2", "https://b/x"],
        "title": ["Nice flat", "Other", None],
        "latitude": [46.0012345678, 46.01, np.nan],
        "longitude": [8.95, 8.96, np.nan],
        "price": [1500.0, 2000.123456, np.nan],
        "living_space_m2": [50.0, 80.0, 0.0],
        "rooms": [2.5, 3.5, np.nan],
        "floor": [1.0, np.nan, 3.0],
        "is_furnished": [False, True, False],
        "suspicious": [False, False, True],
        "municipality_bfs": [5192.0, np.nan, 5210.0],
        "first_seen": pd.to_datetime(["2026-11-01", "2026-11-10", None]),
        "deal_pct": [-5.0, np.inf, np.nan],
        "score": [80.25, 40.0, np.nan],
        "unrelated_column": [1, 2, 3],
        "fair_sigma_log": [0.1112345678, 0.25, np.nan],
        "price_sigma_log": [0.2412345678912, 0.31, np.nan],
        "price_lo": [1234.56, 1500.0, np.nan],
        "cheaper_than": [97.2345, 50.0, np.nan],
        "scorable": [True, True, False],
        "verdict": ["great", None, None],
        "checks": [["loc_approx", "no_size"], [], []],
        "pros": [[], ["costs_known"], []],
        "n_checks": [2, 0, 0],
        "loc_approx": [True, None, False],
        "place_conflict": [None, "Agno", np.nan],
        "comps_detail": [[{"key": "homegate:2", "price": 2000.0, "adjusted": 1711.119, "m2": 80.0, "rooms": np.nan,
                           "active": np.True_}], [], None],
        "n_comps": [8.0, 0.0, 0.0],
        "comps": [["homegate:2", "flatfox:x"], [], []],
        "listing_kind": ["regular", "takeover", "regular"],
    })


def test_build_site(tmp_path):
    geo = tmp_path / "geo.geojson"
    geo.write_text('{"type":"FeatureCollection","features":[]}')
    info = {"stats": {"municipalities": [{"municipality": "Lugano", "median_rent": np.float64(1800.0), "x": np.nan}]},
            "model": {"r2": 0.71234}, "generated_at": "2026-11-20T06:00:00+00:00",
            "scoring": {"tau2": 0.0470778, "tau2_floor": 0.0025}}
    tax = {"federal": {"income": {"single": [[0, 0.0]]}}, "cantons": {"TI": {"municipalities": []}}}
    dist = build_site(_df(), info, Config(), tmp_path / "dist", tax_tables=tax, geojson_path=geo)

    raw = (dist / "data.json").read_text()
    assert "NaN" not in raw and "Infinity" not in raw
    data = json.loads(raw)
    assert data["generated_at"] == "2026-11-20T06:00:00+00:00"
    assert data["defaults"]["tax_profile"]["reference_bfs"] == 5192
    assert data["defaults"]["breakeven"] == {"years": 10, "rate": 0.025, "resale": 0.5, "buy_cost": 0, "holding": 0}
    assert math.isclose(sum(data["defaults"]["weights"].values()), 1.0)
    assert data["tax"] == tax
    assert data["stats"]["municipalities"][0]["x"] is None
    assert data["stats"]["model_info"]["r2"] == 0.712

    a, b, c = data["listings"]
    assert a["key"] == "homegate:1" and c["key"] == "flatfox:x"
    assert "unrelated_column" not in a
    assert a["latitude"] == 46.001235  # coords keep 6 decimals
    assert b["price"] == 2000.12
    assert a["chf_per_m2"] == 30  # derived when missing
    assert c["chf_per_m2"] is None  # 0 m2 -> null
    assert c["latitude"] is None and c["price"] is None and c["title"] is None
    assert b["deal_pct"] is None  # inf -> null
    assert a["floor"] == 1 and isinstance(a["floor"], int) and b["floor"] is None
    assert a["municipality_bfs"] == 5192 and b["municipality_bfs"] is None
    assert a["is_furnished"] is False and c["suspicious"] is True
    assert a["first_seen"].startswith("2026-11-01") and c["first_seen"] is None
    assert a["fair_sigma_log"] == 0.111235 and a["price_sigma_log"] == 0.241234568 and c["fair_sigma_log"] is None
    assert a["n_comps"] == 8 and "comps" not in a and b["listing_kind"] == "takeover"
    assert data["scoring"]["tau2"] == 0.047078
    assert a["price_lo"] == 1235 and a["cheaper_than"] == 97.2 and c["price_lo"] is None
    assert [x["scorable"] for x in (a, b, c)] == [True, True, False] and [x["verdict"] for x in (a, b, c)] == ["great", None, None]
    assert a["checks"] == ["loc_approx", "no_size"] and a["n_checks"] == 2 and b["checks"] == [] and b["pros"] == ["costs_known"]
    assert [x["loc_approx"] for x in (a, b, c)] == [True, None, False]
    assert [x["place_conflict"] for x in (a, b, c)] == [None, "Agno", None]
    assert a["comps_detail"] == [{"key": "homegate:2", "price": 2000, "adjusted": 1711.12, "m2": 80, "rooms": None, "active": True}]

    for f in ["index.html", "app.js", "tax.js", "score.js", "deal.js", "style.css", ".nojekyll", "municipalities.geojson"]:
        assert (dist / f).is_file(), f


def test_default_weights_are_the_ones_the_scores_were_made_with(tmp_path):
    cfg = Config.model_validate({"scoring": {"weights": {"value": 1.0}}})
    data = json.loads((build_site(_df(), {}, cfg, tmp_path, tax_tables={}) / "data.json").read_text())
    assert data["defaults"]["weights"] == {"value": 1, "evidence": 0, "tax": 0, "price_drop": 0, "market_time": 0}


def test_build_site_minimal(tmp_path, monkeypatch):
    import flatprice.site.build as b
    monkeypatch.setattr(b, "GEOJSON_SRC", tmp_path / "missing.geojson")
    dist = build_site(pd.DataFrame({"price": [1000]}), None, None, tmp_path / "d")
    data = json.loads((dist / "data.json").read_text())
    assert data["listings"] == [{"key": "0", "price": 1000}]
    assert isinstance(data["tax"], dict) and data["stats"] == {}
    assert not (dist / "municipalities.geojson").exists()


def _flat_page(path):
    page = path.read_text()
    return page, json.loads(re.search(r'id="flat-data">(.*?)</script>', page, re.S)[1])


def _rec(key, **kw):
    return {"key": key, "price": 1500, "rooms": 3.5, "chf_per_m2": 20, "municipality": "Lugano", "area": "Besso",
            "latitude": 46.0, "longitude": 8.95, "score": 50, "verdict": "good", "scorable": True, **kw}


def test_market_levels():
    besso = [_rec(f"b{i}", chf_per_m2=20 + i, price=1500 + i) for i in range(5)]
    listings = [*besso, _rec("m", area="Molino Nuovo", chf_per_m2=100, price=9000),
                _rec("bad", chf_per_m2=1, suspicious=True), _rec("room", chf_per_m2=1, scorable=False)]
    market = Market(listings)
    assert market.around(besso[0]) == {
        "per_m2": [{"name": "Besso", "median": 22, "n": 5}, {"name": "Lugano", "median": 22.5, "n": 6},
                   {"name": None, "median": 22.5, "n": 6}],
        "same_rooms": {"name": "Besso", "median": 1502, "n": 5},
    }
    # a quarter with too few flats has no level of its own; nor has a number of rooms nobody offers
    around = market.around(_rec("x", area="Molino Nuovo", rooms=7.5))
    assert [p["name"] for p in around["per_m2"]] == ["Lugano", None] and around["same_rooms"] is None


def test_alternatives():
    flat = _rec("me", score=60)
    good = [_rec(f"g{i}", score=70 + i) for i in range(6)]
    not_offered = [
        _rec("low", score=55), _rec("fair", score=90, verdict="fair"), _rec("dear", score=90, price=1800),
        _rec("big", score=90, rooms=5.5), _rec("far", score=90, latitude=46.2), _rec("scam", score=90, suspicious=True),
        _rec("nowhere", score=90, latitude=None),
    ]
    listings = [flat, *good, *not_offered]
    assert [a["key"] for a in _alternatives(flat, listings)] == ["g5", "g4", "g3", "g2"]
    assert _alternatives({**flat, "latitude": None}, listings) == []


def test_flat_pages(tmp_path):
    df = _df()
    df["title"] = ['Nice </script> "flat" {{data}}', "Other", None]
    df["image_url"] = ["https://img/1.jpg", "javascript:x", None]
    df["fair_price"], df["verdict"] = [1900.0, 1500.0, 1000.0], ["great", "over", "great"]
    # the ad homegate:1 is also flatfox:9, which has no listing of its own
    df["sources"] = [[{"portal": "homegate", "key": "homegate:1"}, {"portal": "flatfox", "key": "flatfox:9"}], [], []]
    stale = tmp_path / "flat" / "rent" / "homegate-gone.html"
    stale.parent.mkdir(parents=True)
    stale.write_text("delisted")
    dist = build_site(df, None, Config(), tmp_path)

    folder = dist / "flat" / "rent"
    assert {p.name for p in folder.iterdir()} == {"homegate-1.html", "homegate-2.html", "flatfox-x.html", "flatfox-9.html"}
    assert (folder / "flatfox-9.html").read_text() == (folder / "homegate-1.html").read_text()
    assert not (dist / "flat.html").exists() and (dist / "404.html").is_file()

    page, data = _flat_page(folder / "homegate-1.html")
    assert data["listing"]["title"] == 'Nice </script> "flat" {{data}}'  # ad text cannot break out of the page
    assert [(c["key"], c["title"], c["adjusted"]) for c in data["comps"]] == [("homegate:2", "Other", 1711.12)]
    assert '<html lang="en" data-offer="rent">' in page
    df["scorable"] = [False, True, False]  # a room, say: whole flats are no comparables
    build_site(df, None, Config(), tmp_path / "unscored")
    assert _flat_page(tmp_path / "unscored" / "flat" / "rent" / "homegate-1.html")[1]["comps"] == []
    assert '<meta property="og:title" content="2.5 rooms, 50 m² · CHF 1&#x27;500/mo">' in page
    assert "Very low price: estimated fair rent CHF 1&#x27;900/mo. Nice &lt;/script&gt;" in page
    assert '<meta property="og:image" content="https://img/1.jpg">' in page

    assert "og:image" not in (folder / "homegate-2.html").read_text()
    assert "Very low price" not in re.sub(r"<script.*?</script>", "", (folder / "flatfox-x.html").read_text(), flags=re.S)  # suspicious
