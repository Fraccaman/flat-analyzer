import numpy as np
import pandas as pd
import pytest

from flatprice.analysis.identity import annotate, title_rooms
from tests.test_dedup import frame, row

TITLE = "Splendido duplex con giardino privato"


def day(d):
    return f"2026-11-{d:02d}T06:00:00+00:00"


def ad(pid, first, last, rent=2000.0, portal="tutti", **kw):
    """An ad online from day `first` to `last` of November, with the history the store gives it."""
    base = {"title": TITLE, "first_seen": day(first), "last_seen": day(last), "days_on_market": float(last - first),
            "active": last == 30, "first_price": rent, "min_price": rent, "price_change_pct": 0.0,
            "price_history": [[day(first)[:10], rent], [day(last)[:10], rent]]}
    return row(portal, pid, rent=rent, **{**base, **kw})


def flats(*rows):
    """Lists of the portal ids that share a flat_id."""
    out = annotate(frame(*rows))
    return sorted(sorted(g) for g in out.groupby("flat_id")["portal_id"].apply(list))


# --------------------------------------------------------------------------- rooms


@pytest.mark.parametrize("title, rooms", [
    ("Appartamento 3.5 locali", 3.5), ("4,5 locali a Lugano", 4.5), ("3½ Zimmer", 3.5), ("3 1/2 locali", 3.5),
    ("4 locali con terrazza", 4.0),
    ("2.5 - 3.5 locali", None), ("Da 2 a 3 locali", None), ("3.5 e 4.5 locali", None),
    ("Stanza in appartamento 3.5 locali", None), ("Shared flat 4.5", None), ("3.5 locali da condividere", None),
    ("Bel flat a CHF 1.550", None), ("A 3.5 km dal centro", None), ("Con 2 camere da letto", None),
    ("Appartamento a distanza di 1 minuto, 3.5 locali", 3.5), ("Vista lago", None), (None, None),
])
def test_title_rooms(title, rooms):
    assert title_rooms(title) == rooms


def test_rooms_come_from_the_title():
    out = annotate(frame(
        row("tutti", "1", rooms=3.0, title="Appartamento 3.5 locali"),
        row("tutti", "2", rooms=1.5, title="Appartamento 4.5 locali"),
        row("tutti", "3", rooms=3.5, title="Appartamento 3 locali"),  # only less precise
        row("tutti", "4", rooms=2.5, title="Vista lago"),
    ))
    assert out["rooms"].tolist() == [3.5, 4.5, 3.5, 2.5]
    assert out["rooms_conflict"].tolist() == [False, True, False, False]


# --------------------------------------------------------------------------- flat_id


def test_flat_id_joins_copies_and_reposts_at_other_prices():
    assert flats(ad("1", 1, 30), ad("2", 1, 30), ad("3", 1, 10, rent=2300, portal="homegate"),
                 ad("9", 1, 30, title="Rustico ristrutturato", street="Via Pico 4", m2=120.0, rent=3000)) \
        == [["1", "2", "3"], ["9"]]


def test_flat_id_respects_floors_and_the_group():
    a, b = ad("1", 1, 30, floor=1), ad("2", 1, 30, floor=3)
    assert flats(a, b) == [["1"], ["2"]]
    # the ad without a floor matches both, and joins only one
    assert sorted(map(len, flats(a, b, ad("3", 1, 30)))) == [1, 2]


def test_flat_id_does_not_chain_through_a_missing_size():
    small, large = ad("1", 1, 30, m2=116.0), ad("2", 1, 30, m2=180.0)
    assert sorted(map(len, flats(small, large, ad("3", 1, 30, m2=None)))) == [1, 2]


def test_flat_id_is_stable_and_annotate_runs_once():
    out = annotate(frame(ad("5", 1, 30), ad("3", 1, 30)).set_index(pd.Index([7, 4])))
    assert out["flat_id"].tolist() == ["tutti:3"] * 2 and out.index.tolist() == [7, 4]
    assert annotate(out) is out


# --------------------------------------------------------------------------- relists


def test_relists_continue_the_first_ad():
    out = annotate(frame(ad("1", 1, 8, rent=2200, price_net=2000), ad("2", 10, 15, rent=2200, price_net=2000),
                         ad("3", 16, 30, rent=2000, price_net=1800))).set_index("portal_id")
    assert out["n_relists"].tolist() == [0, 1, 2]
    c = out.loc["3"]
    assert c["first_seen"] == day(1) and c["days_on_market"] == pytest.approx(29)
    assert c["first_price"] == 2200 and c["min_price"] == 2000
    assert c["price_drop_pct"] == pytest.approx(100 * 200 / 2200)
    assert [p for _, p in c["price_history"]] == [2200, 2000, 2000]


def test_ads_online_together_are_no_relist():
    out = annotate(frame(ad("1", 1, 12), ad("2", 10, 30)))
    assert out["n_relists"].tolist() == [0, 0] and out["first_seen"].tolist() == [day(1), day(10)]
    # nor are ads of two portals
    out = annotate(frame(ad("1", 1, 8), ad("2", 10, 30, portal="homegate")))
    assert out["flat_id"].nunique() == 1 and out["n_relists"].tolist() == [0, 0]


def test_relists_are_one_to_one():
    out = annotate(frame(ad("1", 1, 8), ad("2", 10, 30), ad("3", 11, 30)))
    assert sorted(out["n_relists"]) == [0, 0, 1]


def test_a_repost_after_a_long_pause_is_a_new_letting():
    old = ad("1", 1, 8, rent=2200, price_net=2000)
    for gap, relists in ((40, 1), (50, 0)):
        start = pd.Timestamp(day(8)) + pd.Timedelta(days=gap)
        new = ad("2", 1, 30, price_net=1800, first_seen=start.isoformat(),
                 last_seen=(start + pd.Timedelta(days=5)).isoformat())
        assert annotate(frame(old, new))["n_relists"].tolist() == [0, relists]


def test_identical_ads_with_a_generic_title_are_one_flat():
    a = ad("1", 1, 30, title="Appartamento 3.5 locali", street=None)
    # about 100 m away: beyond the same point, but still the same place
    assert flats(a, {**a, "portal_id": "2", "key": "tutti:2", "latitude": 46.0009}) == [["1", "2"]]
    assert flats(a, {**a, "portal_id": "2", "key": "tutti:2", "latitude": 46.0009, "living_space_m2": 84.0,
                     "price": 2100.0}) == [["1"], ["2"]]


@pytest.mark.parametrize("old, new, drop, first", [
    ({"rent": 1400}, {"rent": 1200}, 0.0, 1200),  # as likely the charges left out
    ({"rent": 1400, "price_net": 1200}, {"rent": 1200}, 0.0, 1400),  # certainly: the same rent
    ({"rent": 1400, "price_net": 1250}, {"rent": 1300, "price_net": 1150}, 100 / 14, 1400),
    ({"rent": 1400, "price_net": 1400}, {"rent": 1300, "price_net": 1300}, 100 / 14, 1400),
])
def test_relist_prices_are_compared_on_one_basis(old, new, drop, first):
    c = annotate(frame(ad("1", 1, 8, **old), ad("2", 10, 30, **new))).iloc[1]
    assert c["n_relists"] == 1 and c["first_seen"] == day(1)
    assert c["price_drop_pct"] == pytest.approx(drop)
    assert c["first_price"] == first


def test_a_net_rent_takes_the_gross_one_of_a_delisted_ad():
    new = annotate(frame(ad("1", 1, 8, rent=1400, price_net=1200), ad("2", 10, 30, rent=1200))).iloc[1]
    assert (new["price"], new["price_net"], new["data_corrected"]) == (1400, 1200, "gross_from_twin")
    # a rent that is not that ad's net rent is the ad's own
    other = annotate(frame(ad("1", 1, 8, rent=1400, price_net=1200), ad("2", 10, 30, rent=1300))).iloc[1]
    assert other["price"] == 1300 and np.isnan(other["price_net"])


def test_one_sale_under_two_titles_is_one_flat_when_an_ad_has_no_address():
    a = ad("1", 1, 30, rent=2_088_000, m2=152.0, offer_type="buy", title="Residenza al Sole, terzo piano")
    b = ad("2", 1, 30, rent=2_088_000, m2=152.0, offer_type="buy", title="Elegante attico in posizione unica",
           street=None, lat=46.007)
    same = lambda *rows: annotate(frame(*rows))["flat_id"].nunique() == 1  # noqa: E731
    assert same(a, b)
    assert not same(a, {**b, "price": 2_080_000})
    assert not same({**a, "floor": 1}, {**b, "floor": 4})
    assert not same(*({**r, "offer_type": "rent"} for r in (a, b)))  # rents are too alike for this


def test_sale_prices_are_always_comparable():
    c = annotate(frame(ad("1", 1, 8, rent=900_000, offer_type="buy"),
                       ad("2", 10, 30, rent=800_000, offer_type="buy"))).iloc[1]
    assert c["price_drop_pct"] == pytest.approx(100 / 9)


# --------------------------------------------------------------------------- pipeline


def test_prepare_ships_the_new_columns():
    from flatprice.analysis.pipeline import _prepare

    rows = frame(ad("1", 1, 8), ad("2", 10, 30, price_net=1800), ad("3", 1, 30, title="Casa a Massagno", lat=46.005,
                                                                    lon=8.952, m2=60.0, street="Via Pico 4"))
    df, _, n = _prepare(rows, True, "rent")
    df = df.set_index("portal_id")
    assert n == 3 and df.index.tolist() == ["2", "3"]
    assert df["price_basis"].tolist() == ["split", "unknown"]
    assert df["n_relists"].tolist() == [1, 0]  # judged on the delisted ad too
    # "Via Pico" was matched in Lugano: the flat goes to the town its title names
    assert df["municipality"].tolist() == ["Lugano", "Massagno"]
    assert df["place_conflict"].tolist() == [None, None] and df["loc_approx"].tolist() == [True, True]
    assert {"flat_id", "loc_approx", "rooms_conflict"} <= set(df.columns)


def test_history_leaves_out_flats_that_are_still_listed():
    from flatprice.analysis.pipeline import _prepare, with_history

    rows = annotate(frame(ad("1", 1, 8, rent=2300), ad("2", 10, 30),
                          ad("3", 1, 8, title="Rustico ristrutturato", street="Via Pico 4", m2=120.0, lat=46.01)))
    df, _, _ = _prepare(rows, True, "rent")
    out = with_history(df, rows, "rent", days=90)
    assert out.loc[out["_train_only"], "portal_id"].tolist() == ["3"]
    assert np.isfinite(out["price"]).all()
