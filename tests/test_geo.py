import numpy as np
import pandas as pd
import pytest

from flatprice import geo
from flatprice.geo import (approximate_points, assign_area, assign_municipality, haversine_km,
                           load_municipalities_geojson, place_conflict, street_name)


def test_haversine():
    assert haversine_km(46.0037, 8.9511, 46.0037, 8.9511) == pytest.approx(0)
    # Lugano -> Bellinzona ~ 21 km as the crow flies
    assert 18 < haversine_km(46.0037, 8.9511, 46.1946, 9.0244) < 24
    d = haversine_km(np.array([46.0, 46.1]), np.array([8.9, 9.0]), 46.0037, 8.9511)
    assert d.shape == (2,)


def test_geojson_shape():
    fc = load_municipalities_geojson()
    assert fc["type"] == "FeatureCollection"
    assert len(fc["features"]) >= 100
    p = fc["features"][0]["properties"]
    assert isinstance(p["bfs"], int) and isinstance(p["name"], str)


def _df(rows):
    return pd.DataFrame(rows, columns=["latitude", "longitude", "locality"])


def test_point_in_polygon():
    df = assign_municipality(
        _df(
            [
                (45.9885, 8.9475, ""),  # Paradiso lakefront
                (46.0050, 8.9520, ""),  # Lugano, Piazza della Riforma
                (46.1946, 9.0244, ""),  # Bellinzona
                (46.1700, 8.7950, ""),  # Locarno
            ]
        )
    )
    assert df["municipality_bfs"].tolist() == [5210, 5192, 5002, 5113]
    assert df["municipality"].tolist()[:2] == ["Paradiso", "Lugano"]
    assert str(df["municipality_bfs"].dtype) == "Int64"


def test_locality_fallback():
    df = assign_municipality(
        _df(
            [
                (None, None, "PARADISO"),
                (np.nan, np.nan, "Collina d’Oro"),
                (np.nan, np.nan, "Sant'Antonino"),
                (np.nan, np.nan, "Lugano-Paradiso"),
                (np.nan, np.nan, "Viganello"),
                (48.0, 2.0, "Massagno"),  # outside Ticino -> fallback
                (np.nan, np.nan, "Atlantis"),
            ]
        )
    )
    got = df["municipality_bfs"]
    assert got.iloc[:6].astype(int).tolist() == [5210, 5236, 5017, 5210, 5192, 5196]
    assert pd.isna(got.iloc[6])
    assert pd.isna(df["municipality"].iloc[6])


def test_assign_area():
    df = assign_area(
        _df(
            [
                (46.0050, 8.9520, ""),  # Lugano centre
                (46.0235, 8.9705, ""),  # Pregassona
                (45.9885, 8.9475, ""),  # Paradiso -> own municipality
                (46.0100, 8.9400, "Massagno"),
                (np.nan, np.nan, "Lugano"),
            ]
        )
    )
    assert df["area"].iloc[0] == "Centro"
    assert df["area"].iloc[1] == "Pregassona"
    assert df["area"].iloc[2] == "Paradiso"
    assert df["area"].iloc[4] == "Lugano"
    assert df["dist_center_km"].iloc[0] < 0.5
    assert pd.isna(df["dist_center_km"].iloc[4])
    assert (df["dist_lake_km"].iloc[:3] < 3).all()


def test_former_comuni_resolve():
    from flatprice import geo

    aliases = geo.place_aliases()  # raises KeyError on an unknown municipality
    assert aliases["maroggia"] == geo.municipality_shape("val-mara")[0]
    assert aliases["quartino"] == geo.municipality_shape("gambarogno")[0]
    assert aliases["viganello"] == geo.LUGANO_BFS  # LOCALITY_ALIASES still there


def test_mentioned_municipalities():
    from flatprice import geo

    m = geo.mentioned_municipalities
    assert m("3,5 a Quartino con giardino") == {geo.municipality_shape("gambarogno")[0]}
    assert m("Bre sopra Lugano") == {geo.LUGANO_BFS}
    assert m("un angolo di paradiso") == set()
    assert m("un angolo di paradiso", ambiguous=True) == {geo.municipality_shape("paradiso")[0]}
    assert m("") == set()


def test_assign_municipality_former_comune():
    import pandas as pd

    from flatprice import geo

    df = pd.DataFrame({"latitude": [None], "longitude": [None], "locality": ["Maroggia"]})
    assert geo.assign_municipality(df)["municipality"].tolist() == ["Val Mara"]


# --------------------------------------------------------------------------- approximate points


@pytest.mark.parametrize("address, name", [
    ("Via Clemente Maraini 12", "clemente maraini"), ("Franco Zorzi 17", "franco zorzi"),
    ("Loreto", ""), ("Lugano 6900", ""), ("Auf Anfrage", ""), ("Via su richiesta", ""), ("Via 1", ""), (None, ""),
    (float("nan"), ""),
])
def test_street_name(address, name):
    assert street_name(address) == name


def _points(streets, lat=46.0, lon=8.95):
    return pd.DataFrame({"street": streets, "latitude": lat, "longitude": lon})


def test_approximate_points():
    assert approximate_points(_points(["Via Maraini 1", None])).tolist() == [False, True]
    # one building with many flats is a real address ...
    assert not approximate_points(_points(["Via Maraini 1", "Via C. Maraini 1"] * 4)).any()
    # ... unless the ads there name no street, or four different ones
    assert approximate_points(_points(["Via Maraini 1"] * 3 + [None, ""])).all()
    assert approximate_points(_points(["Via Maraini 1", "Via Besso 2", "Via Zurigo 3", "Via Pico 4"])).all()
    assert not approximate_points(_points(["Via Maraini 1", "Via Besso 2", "Via Zurigo 3"])).any()
    assert not approximate_points(pd.DataFrame({"latitude": [46.0]})).any()  # nothing known


def test_locality_beats_an_approximate_point():
    df = _df([(46.0050, 8.9520, "Paradiso")] * 2 + [(45.9885, 8.9475, "Lugano"), (45.9885, 8.9475, "Nowhere")])
    df["loc_approx"] = [True, False, True, True]
    # an exact point wins; "Lugano" is also the region, so it moves nothing
    assert assign_municipality(df)["municipality"].tolist() == ["Paradiso", "Lugano", "Paradiso", "Paradiso"]


@pytest.mark.parametrize("title, street, conflict", [
    ("Appartamento a Massagno", None, "Massagno"),
    ("Appartamento luminoso", "Massagno", "Massagno"),
    ("Subentro Paradiso", None, "Paradiso"),
    ("Appartamento", "Via Gaggini da Bissone 3", None),    # a street in Lugano
    ("Appartamento", "Via Massagno 12", None),
    ("Vicino a Massagno", None, None),
    ("3.5 locali, vista su Paradiso", None, None),
    ("Un angolo di paradiso", None, None),
    ("Tra Massagno e Paradiso", None, None),
    ("Lugano-Massagno", None, "Massagno"),
    ("Appartamento a Lugano", None, None),
    (None, float("nan"), None),
])
def test_place_conflict(title, street, conflict):
    df = pd.DataFrame({"title": [title], "street": [street], "municipality_bfs": [5192]})
    assert place_conflict(df).tolist() == [conflict]


def test_place_conflict_needs_an_assigned_municipality():
    df = pd.DataFrame({"title": ["Casa a Massagno"], "street": [None], "municipality_bfs": pd.array([pd.NA], "Int64")})
    assert place_conflict(df).tolist() == [None]


def test_misplaced_point_moves_to_the_town_the_ad_names():
    df = pd.DataFrame({
        "title": ["Attico", "Appartamento a Massagno", "Appartamento a Massagno", "Bilocale a Massagno"],
        "street": ["Via X 1", "Via Motta 57a", None, "Via Y 2"],
        "latitude": [46.0118, 45.9800, 45.9800, 46.0090], "longitude": [8.9454, 8.9490, 8.9490, 8.9470],
        "loc_approx": [False, False, True, False], "locality": "Lugano"})
    df = geo.assign_municipality(df)
    df["place_conflict"] = geo.place_conflict(df)
    out = geo.relocate_misplaced(df)
    assert df["municipality"].tolist()[0] == "Massagno" and df["place_conflict"].tolist()[1:3] == ["Massagno"] * 2
    assert out["municipality"].tolist()[:2] == ["Massagno", "Massagno"]
    assert out.at[1, "latitude"] == pytest.approx(46.0118, abs=0.003) and out.at[1, "loc_approx"]
    assert out.at[1, "place_conflict"] is None
    assert out.at[2, "latitude"] == 45.98 and out.at[2, "place_conflict"] == "Massagno"  # a pin stays
    assert out.at[3, "latitude"] == 46.009  # in the town or next to it
