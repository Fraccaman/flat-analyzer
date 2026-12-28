import numpy as np
import pandas as pd
import pytest

from flatprice.dedup import dedupe, link_pairs, summary


def row(portal, pid, rent=2000.0, lat=46.0, lon=8.95, rooms=3.5, m2=80.0, **kw):
    base = {
        "key": f"{portal}:{pid}", "portal": portal, "portal_id": str(pid),
        "url": f"https://{portal}.example/{pid}", "search": portal, "title": "Appartamento",
        "street": "Via X 1", "latitude": lat, "longitude": lon, "price": rent,
        "price_net": None, "rooms": rooms, "living_space_m2": m2, "floor": None, "year_built": None,
        "image_url": None, "has_balcony": None, "has_parking": None, "has_elevator": None,
        "pets_allowed": None, "alt_ids": {}, "active": True,
        "first_seen": "2026-11-10T06:00:00+00:00", "last_seen": "2026-11-20T06:00:00+00:00",
        "days_on_market": 10.0, "price_drop_pct": 0.0,
    }
    base.update(kw)
    return base


def frame(*rows):
    return pd.DataFrame(list(rows))


# --------------------------------------------------------------------------- rule (a): ids


def test_alt_id_collapses_to_homegate():
    df = frame(
        row("homegate", "400123", rent=2000, first_seen="2026-11-01T06:00:00+00:00", days_on_market=19,
            price_drop_pct=5.0),
        # far away, no rooms/m2 and a 2.5% cheaper rent: only the id links them (and
        # the rents agree within 3%, so flatfox does not override the price)
        row("flatfox", "86000001", rent=1950, lat=46.01, rooms=None, m2=None, alt_ids={"homegate": "400123"},
            first_seen="2026-11-15T06:00:00+00:00", days_on_market=25, price_drop_pct=0.0),
        row("homegate", "999", rent=3000, lat=46.02),
    )
    out = dedupe(df).set_index("key")
    assert len(out) == 2
    c = out.loc["homegate:400123"]
    assert c["n_sources"] == 2 and c["dup_rule"] == "id"
    assert [s["portal"] for s in c["sources"]] == ["homegate", "flatfox"]
    assert c["sources"][1] == {"portal": "flatfox", "key": "flatfox:86000001",
                               "url": "https://flatfox.example/86000001", "price": 1950.0, "active": True}
    assert c["first_seen"] == "2026-11-01T06:00:00+00:00"
    assert c["days_on_market"] == 25  # max over the group
    assert c["price_drop_pct"] == 5.0  # canonical row's
    assert c["price"] == 2000  # canonical price kept: the copies agree
    assert c["data_corrected"] is None
    assert out.loc["homegate:999", "n_sources"] == 1
    assert out.loc["homegate:999", "sources"][0]["key"] == "homegate:999"
    assert pd.isna(out.loc["homegate:999", "dup_rule"])


def test_alt_id_to_unknown_listing_is_ignored():
    df = frame(row("homegate", "1"), row("flatfox", "2", lat=46.01, alt_ids={"homegate": "nope"}))
    assert len(dedupe(df)) == 2


def test_more_complete_row_wins_and_fills_gaps():
    hg = row("homegate", "1", m2=None, image_url=None)
    ff = row("flatfox", "2", m2=80.0, floor=3, year_built=2010, image_url="https://img/x.jpg",
             has_balcony=True, alt_ids={"homegate": "1"})
    out = dedupe(frame(hg, ff))
    assert len(out) == 1
    c = out.iloc[0]
    assert c["key"] == "flatfox:2"  # more complete
    assert c["sources"][0]["portal"] == "flatfox"


def test_tie_prefers_homegate_and_fills_missing_fields():
    hg = row("homegate", "1", image_url=None)
    ff = row("flatfox", "2", image_url=None, floor=2, alt_ids={"homegate": "1"})
    hg["year_built"] = 1990  # same completeness: each has one field the other lacks
    out = dedupe(frame(ff, hg))  # input order must not matter
    c = out.iloc[0]
    assert c["key"] == "homegate:1"
    assert c["floor"] == 2  # filled from the flatfox copy


def test_active_row_preferred():
    hg = row("homegate", "1", active=False, floor=1, year_built=2000)
    ff = row("flatfox", "2", alt_ids={"homegate": "1"})
    out = dedupe(frame(hg, ff))
    assert out.iloc[0]["key"] == "flatfox:2" and bool(out.iloc[0]["active"])
    assert [s["active"] for s in out.iloc[0]["sources"]] == [True, False]


# --------------------------------------------------------------------------- rule (b): heuristic


def test_geo_heuristic_links_close_similar_listings():
    # ~20 m apart, same rooms, m2 +3%, rent +2%
    df = frame(row("homegate", "1", rent=2000, m2=80), row("flatfox", "2", rent=2040, m2=82.4, lat=46.00018))
    out = dedupe(df)
    assert len(out) == 1 and out.iloc[0]["dup_rule"] == "geo"
    assert out.iloc[0]["key"] == "homegate:1"


@pytest.mark.parametrize("change", [
    {"lat": 46.0005},             # ~55 m away
    {"rooms": 4.5},               # different rooms
    {"m2": 90.0},                 # m2 +12.5%
    {"m2": None},                 # one m2 missing
    {"rent": 2100.0},             # rent +5%
    {"rent": None},               # rent missing
    {"alt_ids": {"homegate": "7"}},  # says it is a different homegate listing
])
def test_geo_heuristic_rejects(change):
    df = frame(row("homegate", "1"), row("flatfox", "2", **change))
    assert len(dedupe(df)) == 2


def test_geo_both_m2_missing_is_ok():
    df = frame(row("homegate", "1", m2=None), row("flatfox", "2", m2=None))
    assert len(dedupe(df)) == 1


def test_geo_never_links_same_portal():
    df = frame(row("homegate", "1"), row("homegate", "2"))
    out = dedupe(df)
    assert len(out) == 2 and (out["n_sources"] == 1).all()


def test_link_pairs_rules():
    df = frame(row("homegate", "1"), row("flatfox", "2", alt_ids={"homegate": "1"}), row("flatfox", "3"))
    pairs = link_pairs(df)
    assert (0, 1, "id") in pairs and (0, 2, "geo") in pairs
    assert not any(p[:2] == (0, 1) and p[2] == "geo" for p in pairs)  # id pair not double-counted
    out = dedupe(df)
    assert len(out) == 1 and out.iloc[0]["n_sources"] == 3 and out.iloc[0]["dup_rule"] == "id+geo"
    # sources after the canonical one are sorted by rent
    assert [s["key"] for s in out.iloc[0]["sources"]][0] == "homegate:1"


def test_summary_and_frame_without_optional_columns():
    df = pd.DataFrame({"portal": ["homegate", "flatfox"], "portal_id": ["1", "2"],
                       "latitude": [46.0, 46.0], "longitude": [8.95, 8.95],
                       "rooms": [3.5, 3.5], "living_space_m2": [np.nan, np.nan],
                       "price": [1000.0, 1000.0]})
    out = dedupe(df)
    assert len(out) == 1 and out.iloc[0]["key"] == "homegate:1"
    s = summary(df, out)
    assert s == {"input": 2, "output": 1, "collapsed": 1, "groups": 1, "groups_by_rule": {"geo": 1}}
    assert dedupe(df.iloc[0:0]).empty


# --------------------------------------------------------------------------- floors, pins, same portal


def test_conflicting_floors_are_never_linked():
    a, b = row("homegate", "1", floor=1), row("flatfox", "2", floor=4)
    assert len(dedupe(frame(a, b))) == 2
    assert len(dedupe(frame(a, {**b, "floor": 1}))) == 1
    assert len(dedupe(frame(a, {**b, "alt_ids": {"homegate": "1"}}))) == 1  # the portals say so: they are


def test_on_a_shared_pin_the_ad_text_must_match_too():
    pin = {"loc_approx": True, "street": None}
    a = row("homegate", "1", title="Attico con vista lago a Bissone", **pin)
    assert len(dedupe(frame(a, row("tutti", "2", title="Rustico ristrutturato con pergola", **pin)))) == 2
    assert len(dedupe(frame(a, row("tutti", "2", title="Attico con vista lago a Bissone", **pin)))) == 1
    # on a pin 3% is no matching price
    assert len(dedupe(frame(a, row("tutti", "2", rent=2050, title="Attico con vista lago a Bissone", **pin)))) == 2


def test_two_ads_of_one_portal_are_not_joined_through_a_third():
    df = frame(
        row("homegate", "1", rent=2000, m2=80, title="Primo piano lato lago"),
        row("homegate", "2", rent=2080, m2=80, title="Attico lato monte"),
        row("flatfox", "3", rent=2040, m2=80, title="Attico lato monte"),
    )
    out = dedupe(df).set_index("key")
    assert len(out) == 2
    assert {s["key"] for s in out.loc["homegate:2", "sources"]} == {"homegate:2", "flatfox:3"}


# --------------------------------------------------------------------------- rule (c): text

TITLE = "Splendido duplex con giardino privato"


def test_text_rule_links_far_copies():
    df = frame(row("homegate", "1", title=TITLE), row("tutti", "2", lat=46.02, m2=81, title=TITLE.upper()))
    out = dedupe(df)
    assert len(out) == 1 and out.iloc[0]["dup_rule"] == "text"
    street = {"title": "Appartamento", "street": "Via Clemente Maraini 12"}
    out = dedupe(frame(row("homegate", "1", **street), row("tutti", "2", lat=46.02, **street)))
    assert len(out) == 1 and out.iloc[0]["dup_rule"] == "text"


@pytest.mark.parametrize("change", [
    {"m2": 83.0},                                  # m2 +3.75%
    {"m2": None},                                  # unknown on one side only
    {"rent": 2040.0},                              # rent +2%
    {"rooms": 4.5},
    {"title": "Appartamento 3.5 locali Lugano"},   # another, generic title
    {"alt_ids": {"homegate": "7"}},                # says it is a different homegate listing
    {"first_seen": "2026-12-01T06:00:00+00:00", "last_seen": "2026-12-05T06:00:00+00:00"},  # never online together
])
def test_text_rule_rejects(change):
    a = row("homegate", "1", title=TITLE, street=None)
    b = row("tutti", "2", **{"lat": 46.02, "title": TITLE, "street": None, **change})
    assert len(dedupe(frame(a, b))) == 2


def test_text_rule_ignores_generic_titles():
    kw = {"title": "Affittasi appartamento 3.5 locali a Lugano", "street": "Lugano"}
    assert len(dedupe(frame(row("homegate", "1", **kw), row("tutti", "2", lat=46.02, **kw)))) == 2


def test_text_rule_without_m2_needs_the_very_same_title():
    a = row("homegate", "1", m2=None, title=TITLE, street="Via Maraini 12")
    b = row("tutti", "2", m2=None, title=TITLE, street="Via Maraini 12", lat=46.02)
    assert len(dedupe(frame(a, b))) == 1
    assert len(dedupe(frame(a, {**b, "title": "Luminoso ultimo piano ristrutturato"}))) == 2


def test_text_rule_is_one_to_one():
    """Two units of a new building share title, size and price: which copy is whose is unknown."""
    df = frame(row("homegate", "1", title=TITLE), row("tutti", "2", lat=46.02, title=TITLE),
               row("tutti", "3", lat=46.02, title=TITLE))
    assert len(dedupe(df)) == 3


# --------------------------------------------------------------------------- net shown as gross


def test_net_copy_takes_gross_and_net_from_the_copy_that_states_both():
    net = row("homegate", "1", rent=1800, floor=2, first_price=1800.0, price_change_pct=0.0)
    split = row("tutti", "2", rent=2090, price_net=1802, first_price=2090.0, price_change_pct=0.0)
    c = dedupe(frame(net, {**split, "year_built": 1990, "image_url": "i"})).iloc[0]
    assert (c["key"], c["price"], c["price_net"]) == ("tutti:2", 2090, 1802)  # nothing to correct
    assert c["data_corrected"] is None and c["sources"][1]["basis"] == "net"
    c = dedupe(frame({**net, "year_built": 1990, "image_url": "i"}, split)).iloc[0]
    assert c["key"] == "homegate:1" and c["data_corrected"] == "gross_from_twin"
    assert (c["price"], c["price_net"], c["price_change_pct"], c["price_drop_pct"]) == (2090, 1802, 0.0, 0.0)
    assert [(s["key"], s.get("basis")) for s in c["sources"]] == [("homegate:1", "net"), ("tutti:2", None)]


def test_net_match_is_exact_and_charges_are_plausible():
    split = row("tutti", "2", rent=2090, price_net=1800)
    assert len(dedupe(frame(row("homegate", "1", rent=1806), split))) == 2  # CHF 6 off
    assert len(dedupe(frame(row("homegate", "1", rent=1000), row("tutti", "2", rent=1900, price_net=1000)))) == 2


def test_net_flatfox_rent_never_replaces_a_gross_one():
    split = row("homegate", "1", rent=2090, price_net=1800)
    for ff_rent in (1800, 1700):  # the net rent, or a rent without its charges
        c = dedupe(frame(split, row("flatfox", "2", rent=ff_rent, alt_ids={"homegate": "1"}))).iloc[0]
        assert (c["key"], c["price"], c["price_net"]) == ("homegate:1", 2090, 1800)
        assert c["data_corrected"] is None


def test_canonical_flatfox_net_rent_is_replaced_by_the_split():
    ff = row("flatfox", "2", rent=1700, floor=2, year_built=1990, image_url="i", alt_ids={"homegate": "1"})
    c = dedupe(frame(row("homegate", "1", rent=2090, price_net=1800), ff)).iloc[0]
    assert (c["key"], c["price"], c["price_net"]) == ("flatfox:2", 2090, 1800)
    assert c["data_corrected"] == "gross_from_twin"


def test_perturbed_homegate_rent_is_still_corrected():
    """x1.366 is no plausible charge, and a flagged row's split proves nothing."""
    ff = row("flatfox", "2", rent=1500, alt_ids={"homegate": "1"})
    hg = row("homegate", "1", rent=2049, price_net=1800, floor=1)
    c = dedupe(frame(hg, ff)).iloc[0]
    assert (c["key"], c["price"], c["data_corrected"]) == ("homegate:1", 1500, "flatfox")
    c = dedupe(frame({**hg, "rent": 1700, "price": 1700, "price_net": 1500, "data_flag": "perturbed"}, ff)).iloc[0]
    assert (c["price"], c["data_corrected"]) == (1500, "flatfox")


def test_three_copies_net_flatfox_and_flagged_homegate():
    """The rooms come from Flatfox, the rent from tutti's text, which states the charges."""
    hg = row("homegate", "1", rent=2459, rooms=5.5, floor=1, year_built=1990, image_url="i", data_flag="perturbed")
    ff = row("flatfox", "2", rent=1800, alt_ids={"homegate": "1"})
    c = dedupe(frame(hg, ff, row("tutti", "3", rent=2090, price_net=1800))).iloc[0]
    assert c["key"] == "homegate:1" and c["n_sources"] == 3
    assert (c["price"], c["price_net"], c["rooms"]) == (2090, 1800, 3.5)
    assert {s["key"]: s.get("basis") for s in c["sources"]} == {"homegate:1": None, "flatfox:2": "net", "tutti:3": None}


def test_gross_to_net_switch_within_an_ad_is_no_price_change():
    history = [["2026-11-01", 1800.0], ["2026-11-10", 2090.0], ["2026-11-20", 2090.0]]
    r = row("tutti", "1", rent=2090, price_net=1800, first_price=1800.0, min_price=1800.0,
            price_history=history, price_change_pct=16.1)
    c = dedupe(frame(r)).iloc[0]
    assert (c["first_price"], c["min_price"], c["price_change_pct"], c["price_drop_pct"]) == (2090, 2090, 0, 0)
    assert c["price_history"] == [["2026-11-01", 2090.0], ["2026-11-20", 2090.0]]
    # a real cut stays one
    r = row("tutti", "1", rent=2090, price_net=1800, first_price=2200.0, price_change_pct=-5.0)
    assert dedupe(frame(r)).iloc[0]["price_drop_pct"] == pytest.approx(5.0)


# --------------------------------------------------------------------------- pipeline


def test_same_title_with_two_sizes_are_two_units():
    kw = {"title": "Residenza Aurora - nuovi appartamenti in centro"}
    rows = [row(p, i, rent=rent, m2=m2, **kw) for p in ("homegate", "flatfox")
            for i, rent, m2 in ((1, 2000, 80.0), (2, 2050, 82.0))]
    out = dedupe(frame(*rows))
    assert sorted(out["living_space_m2"]) == [80.0, 82.0]


def test_a_rent_cut_in_the_ad_itself_beats_an_older_copy():
    copy = row("tutti", "1", rent=2000, price_net=1800)
    ad = row("flatfox", "2", rent=1900, alt_ids={"tutti": "1"}, first_price=2000.0, floor=2, year_built=1990)
    assert dedupe(frame(ad, copy))["price"].tolist() == [1900]
    # without a cut of its own, the lower figure is taken for the net rent
    assert dedupe(frame({**ad, "first_price": 1900.0}, copy))["price"].tolist() == [2000]


def test_copies_on_one_portal_collapse_once_they_share_a_flat_id():
    a = row("homegate", "1", title="Attico con vista", floor=6, flat_id="f")
    b = row("homegate", "2", title="Residenza Mirador", street=None, floor=6, flat_id="f", loc_approx=True, lat=46.004)
    out = dedupe(frame(a, b))
    assert len(out) == 1 and out.at[0, "dup_rule"] == "copy"
    assert [s["key"] for s in out.at[0, "sources"]] == ["homegate:1", "homegate:2"]
    assert len(dedupe(frame(a, {**b, "flat_id": "g"}))) == 2
    assert len(dedupe(frame(a, {**b, "price": 2050.0}))) == 2
    assert len(dedupe(frame(a, {**b, "floor": 5}))) == 2
    assert len(dedupe(frame(a, {**b, "floor": None}))) == 2  # nothing but the size and price in common
    assert len(dedupe(frame(a, {**b, "loc_approx": False}))) == 2  # two addresses


def test_net_rent_of_a_corrected_single_ad_is_marked():
    out = dedupe(frame(row("homegate", "1", rent=1400.0, price_net=1200.0, price_observed=1200.0,
                           data_corrected="gross_from_twin")))
    assert out.at[0, "sources"][0]["basis"] == "net"


def test_pipeline_counts_duplicate_once():
    from tests.test_analysis import synthetic

    from flatprice.analysis.pipeline import analyze
    from flatprice.config import Config

    d = synthetic(120)
    dup = d.loc[[0]].copy()
    dup["portal"], dup["portal_id"], dup["key"] = "flatfox", "f0", "flatfox:f0"
    dup["alt_ids"] = [{"homegate": "0"}]
    d["alt_ids"] = [{} for _ in range(len(d))]
    d = pd.concat([d, dup], ignore_index=True)
    df, info = analyze(d, Config())
    assert len(df) == 120 and "flatfox:f0" not in set(df["key"])
    row0 = df.set_index("key").loc["homegate:0"]
    assert row0["n_sources"] == 2 and [s["portal"] for s in row0["sources"]] == ["homegate", "flatfox"]
    assert info["counts"]["duplicates_collapsed"] == 1 and info["dedup"]["groups"] == 1
    assert all("flatfox:f0" not in c for c in df["comps"])
