import pandas as pd

from flatprice.analysis.database import database_stats


def _frame():
    rows = [
        # key, offer, portal, alt_ids, first, last, active, nobs, change
        ("a", "rent", "homegate", "{}", "2026-11-02T10:00:00+00:00", "2026-11-30T10:00:00+00:00", True, 6, 0.0),
        ("b", "rent", "flatfox", '{"homegate": "9"}', "2026-11-02T10:00:00+00:00", "2026-11-30T10:00:00+00:00", True, 6, -10.0),
        ("c", "rent", "homegate", "{}", "2026-11-10T10:00:00+00:00", "2026-11-14T10:00:00+00:00", False, 3, 5.0),
        ("d", "rent", "homegate", "{}", "2026-11-25T10:00:00+00:00", "2026-11-25T10:00:00+00:00", False, 1, None),
        ("e", "buy", "homegate", "{}", "2026-11-29T10:00:00+00:00", "2026-11-30T10:00:00+00:00", True, 2, 0.0),
    ]
    return pd.DataFrame(rows, columns=["key", "offer_type", "portal", "alt_ids", "first_seen", "last_seen",
                                       "active", "n_observations", "price_change_pct"])


def _runs():
    return pd.DataFrame({
        "id": [1, 2, 3],
        "started_at": ["2026-11-02T10:00:00+00:00", "2026-11-15T10:00:00+00:00", "2026-11-30T10:00:00+00:00"],
        "finished_at": ["2026-11-02T10:20:00+00:00", "2026-11-15T10:30:00+00:00", None],
        "status": ["ok", "partial", "failed"],
        "n_listings": [3, 3, 0],
        "n_flagged": [0, 2, None],
    })


def test_database_stats_counts():
    db = database_stats(_frame(), _runs())
    assert db["runs"] == {"n": 3, "ok": 1, "partial": 1, "failed": 1,
                          "first": "2026-11-02T10:00:00+00:00", "last": "2026-11-30T10:00:00+00:00",
                          "minutes_median": 25.0, "flagged_obs": 2}
    r = db["rent"]
    assert (r["n"], r["active"], r["gone"], r["sightings"]) == (4, 2, 2, 16)
    assert r["since"] == "2026-11-02T10:00:00+00:00"
    assert r["multi_portal"] == 1
    assert r["portals"] == [{"portal": "homegate", "n": 4, "active": 2}, {"portal": "flatfox", "n": 1, "active": 1}]
    # now = latest sighting (Nov 30): d first seen Nov 25 (within 7 days), gone Nov 25.
    assert (r["added_7d"], r["gone_7d"]) == (1, 1)
    # c (4 days) and d (0 days) appeared after tracking started and are gone.
    assert r["days_online_n"] == 2 and r["days_online_median"] == 2.0
    # seen twice or more: a, b, c; b changed and cut, c changed.
    assert r["tracked"] == 3
    assert round(r["changed_share"], 3) == round(200 / 3, 3)
    assert round(r["cut_share"], 3) == round(100 / 3, 3) and r["cut_median_pct"] == -10.0
    weeks = {w["week"]: w for w in r["weeks"]}
    assert weeks["2026-11-02"] == {"week": "2026-11-02", "new": 2, "gone": 0, "first": True}
    assert weeks["2026-11-09"] == {"week": "2026-11-09", "new": 1, "gone": 1}
    assert weeks["2026-11-23"] == {"week": "2026-11-23", "new": 1, "gone": 1}
    assert "2026-10-26" not in weeks  # before tracking started
    # Sales are tracked from their own first sighting.
    b = db["buy"]
    assert b["n"] == 1 and b["since"] == "2026-11-29T10:00:00+00:00"
    assert [w["week"] for w in b["weeks"]] == ["2026-11-23", "2026-11-30"] and b["weeks"][0]["first"]
    assert b["days_online_median"] is None


def test_database_stats_alt_ids_parsed():
    # load_frame gives alt_ids as dicts, not JSON text.
    f = _frame()
    f["alt_ids"] = [{}, {"homegate": "9"}, {}, {}, {}]
    r = database_stats(f, _runs())["rent"]
    assert r["multi_portal"] == 1 and r["portals"][0] == {"portal": "homegate", "n": 4, "active": 2}


def test_database_stats_empty():
    empty = _frame().iloc[:0]
    assert database_stats(empty, None, now="2026-11-30") == {"runs": {"n": 0}}
