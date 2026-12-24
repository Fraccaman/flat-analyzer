"""Flats for sale (offer_type "buy"): adapters, store, pipeline, scoring and site."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from flatprice.analysis.fair_price import listing_kind
from flatprice.analysis.score import deal_fields, score
from flatprice.config import Config, scoring_for
from flatprice.models import Listing, SearchSpec
from flatprice.portals import flatfox, homegate
from flatprice.site.build import build_site
from flatprice.store import Store
from tests.test_analysis import AREAS, fake_modules, synthetic  # noqa: F401 (fixture)


# ---------------------------------------------------------------- adapters
def _homegate_item(offer="BUY", **prices):
    return {"listing": {
        "id": "4003264916", "offerType": offer, "prices": prices,
        "address": {"street": "Via Monte Bré 9", "postalCode": "6900", "locality": "Lugano",
                    "geoCoordinates": {"latitude": 46.01, "longitude": 8.96}},
        "characteristics": {"numberOfRooms": 3.5, "livingSpace": 90, "hasElevator": True},
        "categories": ["APARTMENT"],
        "localization": {"primary": "it", "it": {"text": {"title": "Bilocale nuovo"}}},
    }}


def test_homegate_buy_normalize_and_urls():
    item = _homegate_item(buy={"area": "ALL", "price": 850000, "interval": "ONETIME"})
    assert homegate.accepts(item, "buy") and not homegate.accepts(item, "rent")
    l = homegate.normalize(item, "buy-lugano", "buy")
    assert l.offer_type == "buy" and l.price == 850000 and l.price_net is None
    assert l.url == "https://www.homegate.ch/acquistare/4003264916"
    assert not homegate.accepts(_homegate_item(buy={"area": "ALL"}), "buy")  # price on request
    rent = _homegate_item("RENT", rent={"interval": "MONTH", "gross": 2000, "net": 1800})
    assert homegate.accepts(rent, "rent") and not homegate.accepts(rent, "buy")
    url = homegate.Homegate().build_url(SearchSpec(label="b", offer_type="buy", locations=["Lugano"]))
    assert url == "https://www.homegate.ch/acquistare/appartamento/luogo-lugano/lista-annunci"


def test_flatfox_sale_normalize_and_pins():
    item = {"pk": 86552833, "offer_type": "SALE", "object_category": "APARTMENT", "object_type": "APARTMENT",
            "price_display": 599000, "price_display_type": "TOTAL", "price_unit": "sell", "selling_price": None,
            "number_of_rooms": "4.5", "surface_living": 108, "url": "/en/flat/x/86552833/",
            "latitude": 46.0, "longitude": 8.95, "attributes": [], "smg_id": ""}
    assert flatfox.accepts(item, "buy") and not flatfox.accepts(item, "rent")
    l = flatfox.normalize(item, "flatfox-buy-lugano", "buy")
    assert l.offer_type == "buy" and l.price == 599000 and l.price_net is None and l.rooms == 4.5
    assert flatfox.sale_price({**item, "selling_price": 610000}) == 610000
    assert not flatfox.accepts({**item, "price_display": None}, "buy")  # price on request
    assert flatfox.Flatfox.pin_params((8.9, 46.0, 9.0, 46.1), offer_type="buy")["offer_type"] == "SALE"


# ---------------------------------------------------------------- store
def test_store_offer_type_and_buy_seed(tmp_path):
    s = Store(tmp_path / "t.db")
    r = s.start_run()
    s.record(r, [
        Listing(portal="homegate", portal_id="1", url="u", search="lugano", price=2000),
        Listing(portal="homegate", portal_id="2", url="u", search="buy-lugano", offer_type="buy", price=900000),
    ])
    s.finish_run(r, "ok", 2)
    assert s.load_frame().set_index("portal_id")["offer_type"].to_dict() == {"1": "rent", "2": "buy"}
    assert s.load_frame("buy")["portal_id"].tolist() == ["2"]

    csv = tmp_path / "buy.csv"
    csv.write_text(
        "search,offer_type,id,url,title,rent_gross,rent_net,rent_interval,buy_price,rooms,living_space_m2,categories\n"
        "lugano,BUY,10,https://x/10,Flat,,,,750000,3.5,90,APARTMENT\n"
        "lugano,BUY,11,https://x/11,Villa,,,,2500000,7.5,300,HOUSE|VILLA\n"
        "lugano,RENT,12,https://x/12,Rent,1900,1700,MONTH,,3.5,80,APARTMENT\n", encoding="utf-8")
    s.import_csv(csv)
    df = s.load_frame().set_index("portal_id")
    assert "11" not in df.index  # houses are skipped
    assert df.loc["10", ["offer_type", "search", "price"]].tolist() == ["buy", "buy-lugano", 750000]
    assert df.loc["12", ["offer_type", "search", "price"]].tolist() == ["rent", "lugano", 1900]
    s.close()


# ---------------------------------------------------------------- analysis
def test_listing_kind_by_offer_type():
    df = pd.DataFrame({"title": ["Vendita nuda proprietà", "Cerco subentrante", "Appartamento vacanza"],
                       "offer_type": ["buy", "rent", "buy"]})
    assert listing_kind(df).tolist() == ["encumbered", "takeover", "regular"]


def test_deal_fields_without_tax_in_price():
    df = pd.DataFrame({"price": [800000.0], "fair_price": [1000000.0], "fair_sigma_log": [0.1],
                       "tax_delta_month": [-200.0]})
    with_tax = deal_fields(df, 0.05)
    no_tax = deal_fields(df, 0.05, tax_in_price=False)
    assert with_tax["effective_price"].iloc[0] == 799800
    assert no_tax["effective_price"].iloc[0] == 800000
    assert no_tax["saving"].iloc[0] == 200000
    # ln(.8) / sqrt(.1^2 + .05); the tax is in the saving of rentals only and never in the verdict
    assert no_tax["deal_z"].iloc[0] == with_tax["deal_z"].iloc[0] == pytest.approx(np.log(0.8) / np.sqrt(0.06))
    assert with_tax["saving_adj"].iloc[0] - no_tax["saving_adj"].iloc[0] == pytest.approx(200)
    assert no_tax["verdict"].tolist() == with_tax["verdict"].tolist() == ["good"]


def test_yield_component_counts_only_with_weight():
    df = pd.DataFrame({"price": [1e6, 1e6, 1e6], "fair_price": [1e6, 1e6, 1e6], "fair_sigma_log": 0.1,
                       "gross_yield_pct": [3.0, 4.0, 5.0], "days_on_market": [1.0, 1.0, 1.0]})
    out, info = score(df, {"value": 0.5, "yield": 0.5}, offer_type="buy")
    assert out["comp_yield"].tolist() == [100.0, 50.0, 0.0]
    assert out["score"].tolist() == [100.0, 50.0, 0.0]  # value has no variance -> dropped
    assert info["tax_in_price"] is False and "yield" in info["components_used"]
    out, _ = score(df, {"value": 0.5, "yield": 0.0})
    assert out["score"].isna().all()


def test_non_flats_for_sale_are_not_scored():
    df = pd.DataFrame({"key": list("abcd"), "price": [8e5, 9e5, 1e6, 3e5], "fair_price": 1e6, "fair_sigma_log": 0.2,
                       "listing_kind": ["regular", "regular", "regular", "building"]})
    out, info = score(df, {"value": 1.0}, offer_type="buy")
    assert out["key"].tolist() == ["a", "b", "c", "d"] and out["score"].tolist()[:3] == [100.0, 50.0, 0.0]
    assert out["score"].isna().tolist() == out["verdict"].isna().tolist() == [False] * 3 + [True]
    assert info["n_reference"] == 3


def _sales(n=160, seed=1):
    rng = np.random.default_rng(seed)
    df = synthetic(n, seed=seed, cheap=(0, 1), expensive=(2, 3))
    df["price"] = (8000 * df["living_space_m2"] * np.exp(rng.normal(0, 0.05, n))).round(-3)
    df.loc[[0, 1], "price"] *= 0.65
    df.loc[[2, 3], "price"] *= 1.5
    df["price_net"] = None
    df["offer_type"] = "buy"
    df["search"] = "buy-lugano"
    for c in ["portal_id", "key"]:
        df[c] = df[c].astype(str) + "b"
    return df


def test_pipeline_buy(fake_modules):  # noqa: F811
    from flatprice.analysis.pipeline import analyze

    frame = pd.concat([synthetic(200).assign(offer_type="rent"), _sales()], ignore_index=True)
    cfg = Config()
    df, info = analyze(frame, cfg, offer_type="buy")
    assert len(df) == 160 and (df["key"].str.endswith("b")).all()
    assert info["offer_type"] == "buy" and info["weights"] == scoring_for(cfg, "buy").weights
    assert info["model"]["r2"] > 0.8
    assert info["rent_estimate"]["n_rentals"] == 200 and info["rent_estimate"]["with_estimate"] == 160
    # rent estimate from the rent model (synthetic rent = 40 * m2^0.8), yield = 12 * rent / price
    m2 = df["living_space_m2"]
    assert np.allclose(df["est_rent_month"], 40 * m2 ** 0.8, rtol=0.1)
    assert np.allclose(df["gross_yield_pct"], df["est_rent_month"] * 12 / df["price"] * 100)
    assert (df["effective_price"] == df["price"]).all()  # tax not added to the price
    planted = df.set_index("key").loc[["homegate:0b", "homegate:1b"], "verdict"]
    assert set(planted) <= {"great", "good"}
    # a sale without a verdict has no yield either, so it cannot lead that ranking
    frame.loc[frame["key"] == "homegate:9b", "title"] = "Villa a Dubai"
    df = analyze(frame, cfg, offer_type="buy")[0].set_index("key")
    assert not df.loc["homegate:9b", "scorable"] and np.isnan(df.loc["homegate:9b", "gross_yield_pct"])
    assert "median_price" in info["stats"]["municipalities"][0]
    json.dumps(info, default=str)
    # the rent analysis ignores the sales
    rent_df, rent_info = analyze(frame, cfg)
    assert len(rent_df) == 200 and "rent_estimate" not in rent_info


def test_build_site_buy_data_file(tmp_path):
    df = pd.DataFrame({"key": ["homegate:1b"], "price": [800000.0], "fair_price": [900000.0],
                       "gross_yield_pct": [4.2], "est_rent_month": [2800.0], "score": [70.0]})
    build_site(df, {"stats": {}, "scoring": {"tax_in_price": False}}, Config(), tmp_path, tax_tables={},
               offer_type="buy", modes=["rent", "buy"])
    data = json.loads((tmp_path / "data_buy.json").read_text())
    assert not (tmp_path / "data.json").exists()
    assert data["offer_type"] == "buy" and data["modes"] == ["rent", "buy"]
    assert data["defaults"]["weights"] == Config().scoring_buy.weights
    assert data["listings"][0]["gross_yield_pct"] == 4.2


def test_homegate_buy_price_on_request_is_skipped():
    assert not homegate.accepts(_homegate_item(buy={"area": "ALL", "price": 0, "interval": "ONETIME"}), "buy")
