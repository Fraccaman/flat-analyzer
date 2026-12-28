"""Checks and pros (flatprice.analysis.explain): one hand-made case per code."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from flatprice.analysis.explain import CHECKS, PROS, explain
from flatprice.analysis.score import score

SIGMA = 0.25


def run(rows: list[dict], offer: str = "rent", reference=None) -> tuple[list[list[str]], list[list[str]], dict]:
    """checks and pros per row; price / fair default to 1500 / 2000 (z = -1.15, i.e. cheap)."""
    df = pd.DataFrame([{"price": 1500.0, "fair_price": 2000.0, **r} for r in rows])
    df["log_ratio"] = np.log(df["price"] / df["fair_price"])
    df["deal_z"] = df["log_ratio"] / SIGMA
    ref = pd.Series(True, index=df.index) if reference is None else pd.Series(reference)
    out, info = explain(df, offer, ref)
    assert out["n_checks"].tolist() == [len(c) for c in out["checks"]]
    return out["checks"].tolist(), out["pros"].tolist(), info


def test_nothing_known_nothing_claimed():
    checks, pros, info = run([{}, {}])
    assert checks == [[], []] and pros == [[], []]
    assert info["comps_spread_max"] is None and info["methods_gap_max"] is None
    out, _ = explain(pd.DataFrame({"key": ["a"]}), "buy", pd.Series([True]))  # not even a price
    assert out["checks"].tolist() == [[]] and out["pros"].tolist() == [[]]


def test_missing_values_are_not_answers():
    cols = ["price_basis", "loc_approx", "place_conflict", "rooms_conflict", "n_relists", "comps_price", "hedonic_price",
            "comps_spread", "fair_price_no_size", "fair_price_plain_words", "building_n", "building_dev_log",
            "price_drop_pct", "title", "listing_kind"]
    for empty in (None, np.nan):
        for offer in ("rent", "buy"):
            assert run([dict.fromkeys(cols, empty)], offer)[:2] == ([[]], [[]])


def test_facts_about_the_ad():
    checks, pros, _ = run([
        {"price_basis": "unknown", "loc_approx": True, "place_conflict": "Agno", "living_space_m2": np.nan,
         "rooms_conflict": True, "listing_kind": "takeover", "n_relists": 3},
        {"price_basis": "split", "loc_approx": False, "place_conflict": None, "living_space_m2": 80.0,
         "rooms_conflict": False, "listing_kind": "regular", "n_relists": 2, "price_drop_pct": 3.0},
        {"price_basis": None, "place_conflict": " ", "living_space_m2": 80.0, "price_drop_pct": 2.9},
    ])
    assert checks[0] == ["costs_unclear", "loc_approx", "place_conflict", "no_size", "rooms_conflict", "takeover", "relisted"]
    assert checks[1:] == [[], []]
    assert pros == [[], ["price_cut", "costs_known", "exact_address"], []]
    # costs are a question for rents only
    checks, pros, _ = run([{"price_basis": "unknown"}, {"price_basis": "split"}], "buy")
    assert checks == [[], []] and pros == [[], []]


def test_estimates_that_hang_on_one_input():
    # 10% above 1500 = 1650: below that the deal is gone without the size / the words
    checks, _, _ = run([
        {"fair_price_no_size": 1649.0, "fair_price_plain_words": 2000.0},
        {"fair_price_no_size": 1651.0, "fair_price_plain_words": 1600.0},
        {"price": 1700.0, "fair_price_no_size": 1500.0, "fair_price_plain_words": 1500.0},  # z = -0.65: not cheap
    ])
    assert checks == [["size_dependent"], ["wording_dependent"], []]


def test_relative_thresholds_come_from_the_reference():
    rows = [{"comps_spread": s, "hedonic_price": 2000.0, "comps_price": 2000.0 * math.exp(g)}
            for s, g in ((0.1, 0.0), (0.2, 0.1), (0.3, -0.2), (0.4, 0.3), (9.0, -5.0))]
    checks, _, info = run(rows, reference=[True] * 4 + [False])  # the last row is a room, say
    assert info["comps_spread_max"] == pytest.approx(0.3)  # two thirds of the way from .1 to .4
    assert info["methods_gap_max"] == pytest.approx(0.24)  # 80% of the way through 0, .1, .2, .3
    assert checks == [[], [], [], ["comps_spread", "methods_disagree"], ["comps_spread", "methods_disagree"]]


def test_building():
    low, same = math.log(0.89), math.log(0.95)  # the flat itself is at ln(.75)
    checks, pros, _ = run([
        {"building_n": 2, "building_dev_log": low},  # cheap building, and the flat is cheaper still (.75 / .89)
        {"building_n": 1, "building_dev_log": low},  # one neighbour is not enough to call the building cheap
        {"building_n": 3, "building_dev_log": same},
        {"building_n": 3, "building_dev_log": math.log(0.80)},  # .75 / .80: not 10% below the neighbours
        {"building_n": 0, "building_dev_log": np.nan},
    ])
    assert checks == [["building_low"], [], [], ["building_low"], []]
    assert pros == [["below_building"], ["below_building"], ["below_building"], [], []]


def test_price_signals():
    checks, pros, _ = run([
        {"price": 1070.0, "hedonic_price": 2000.0, "comps_price": 1200.0},  # ln(.535) / .25 = -2.502
        {"price": 1072.0, "hedonic_price": 2000.0, "comps_price": 1170.0},  # -2.495
        {"hedonic_price": 1651.0, "comps_price": 1651.0},
        {"hedonic_price": 1651.0, "comps_price": np.nan},
    ])
    assert [("too_cheap" in c) for c in checks] == [True, False, False, False]
    assert pros == [["both_below"], [], ["both_below"], []]


@pytest.mark.parametrize("title, offer, code", [
    ("Appartamento a reddito", "buy", "investment"),
    ("Ottimo investimento a Lugano", "buy", "investment"),
    ("Renditeobjekt, vermietet", "buy", "investment"),
    ("3.5 locali attualmente locato", "buy", "investment"),
    ("Exklusive Wohnanlage am See", "buy", None),  # a residential complex
    ("Ben collocato in centro", "buy", None),
    ("Appartamento affittato", "rent", None),
    ("Da ristrutturare: 4 locali", "buy", "needs_work"),
    ("Mansarda con vista", "rent", "needs_work"),
    ("Appartamento ristrutturato", "rent", None),
    (None, "rent", None),
])
def test_title_words(title, offer, code):
    assert run([{"title": title}], offer)[0] == [[code] if code else []]


def test_codes_are_listed_in_one_order_and_known():
    row = {"price": 1000.0, "rooms": 7.0, "price_basis": "unknown", "loc_approx": True, "place_conflict": "Agno",
           "place_remote": True, "living_space_m2": np.nan, "rooms_conflict": True, "fair_price_no_size": 1000.0,
           "fair_price_plain_words": 1000.0, "comps_spread": 1.0, "hedonic_price": 9000.0, "comps_price": 2000.0,
           "building_n": 2, "building_dev_log": -0.5, "listing_kind": "takeover", "n_relists": 5,
           "title": "Souterrain da ristrutturare", "price_drop_pct": 10.0}
    other = {"comps_spread": 0.1, "hedonic_price": 2000.0, "comps_price": 2000.0}
    checks, pros, _ = run([row, other, other], reference=[False, True, True])
    assert checks[0] == [c for c in CHECKS if c != "investment"]
    assert pros[0] == ["both_below", "below_building", "price_cut"]
    assert set(pros[0]) <= set(PROS)


def test_score_states_the_thresholds():
    df = pd.DataFrame({"price": [1500.0, 2000, 2400], "fair_price": 2000.0, "fair_sigma_log": 0.17,
                       "price_sigma_log": 0.24, "comps_spread": [0.1, 0.2, 0.3]})
    _, info = score(df, {"value": 1.0})
    assert info["checks"]["comps_spread_max"] == pytest.approx(0.1 + 0.2 * 2 / 3)
    assert info["z_good"] == 0.6745 and info["z_great"] == 1.2816


def test_unusual_flats_have_little_to_be_compared_with():
    rows = [{"living_space_m2": 80.0, "rooms": 3.5, "n_comps": 8}] * 60
    checks, _, info = run(rows + [
        {"living_space_m2": 400.0, "rooms": 5.5, "n_comps": 8},
        {"living_space_m2": 80.0, "rooms": 6.5, "n_comps": 8},
        {"living_space_m2": 80.0, "rooms": 3.5, "n_comps": 2},
        {"living_space_m2": 80.0, "rooms": 6.0, "n_comps": 3},
    ])
    assert info["size_max"] == 80.0
    assert checks[:60] == [[]] * 60
    assert checks[60:] == [["unusual"], ["unusual"], ["unusual"], []]
