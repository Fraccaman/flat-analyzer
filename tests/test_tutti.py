import json
from pathlib import Path

import pandas as pd
import pytest

from flatprice.config import ScrapeConfig
from flatprice.models import Listing, SearchSpec
from flatprice.portals import tutti
from flatprice.portals.base import BlockedError, ScrapeError
from flatprice.portals.registry import get_portal
from flatprice.portals.tutti import (
    CANTON_LOCALITY,
    Ad,
    CantonCache,
    GraphQLClient,
    Tutti,
    accepts,
    collapse_reposts,
    misplaced,
    normalize,
)

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def nodes():
    return json.loads((FIXTURES / "tutti_search.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def _no_cache():
    tutti.clear_cache()
    yield
    tutti.clear_cache()


def by_id(nodes, lid):
    return next(n for n in nodes if n["listingID"] == lid)


# --------------------------------------------------------------------------- normalize


def test_normalize_rent(nodes):
    n = by_id(nodes["rent"], "78071914")
    l = normalize(n, "tutti-x")
    assert l.portal == "tutti" and l.key == "tutti:78071914" and l.search == "tutti-x"
    assert l.url == "https://www.tutti.ch/it/vi/" + n["seoInformation"]["itSlug"] + "/78071914"
    assert l.latitude == n["coordinates"]["latitude"] and l.longitude == n["coordinates"]["longitude"]
    assert l.street == n["address"] and l.postal_code == n["postcodeInformation"]["postcode"]
    assert l.locality == n["postcodeInformation"]["locationName"]
    assert l.title == n["localization"]["title"].strip()
    # "3.5 locali" in the title, 3 in the rooms field
    assert l.rooms == 3.5 and l.living_space_m2 == 50
    assert l.floor == 0  # "piano terra"
    assert l.categories == ["APARTMENT"]
    assert l.image_url.startswith("https://c.tutti.ch/")
    assert l.offer_type == "rent" and l.raw == n


def test_normalize_url_without_slug(nodes):
    n = by_id(nodes["rent"], "83461055")
    assert n["seoInformation"]["itSlug"] is None
    assert normalize(n, "x").url == "https://www.tutti.ch/it/vi/immobili/83461055"


def test_normalize_takeover_from_body(nodes):
    n = by_id(nodes["rent"], "83461055")
    assert "subentr" not in n["localization"]["title"].lower()
    l = normalize(n, "x")
    assert l.categories == ["APARTMENT", "TAKEOVER"]
    assert l.living_space_m2 is None  # no m² property
    # a takeover named in the title is left to listing_kind's title regex
    assert normalize(by_id(nodes["rent"], "83489849"), "x").categories == ["APARTMENT"]


def test_normalize_buy(nodes):
    n = nodes["buy"][1]
    l = normalize(n, "tutti-buy-x", "buy")
    assert l.offer_type == "buy" and l.price == n["seoInformation"]["numericPrice"] and l.price_net is None
    assert l.categories == ["APARTMENT"]  # no TAKEOVER on sales


def test_accepts(nodes):
    rent = {n["listingID"]: n for n in nodes["rent"]}
    assert accepts(rent["78071914"])
    assert not accepts(rent["83916061"])  # "su richiesta": no numeric price
    assert not accepts(rent["10011217203"])  # homegate ad re-published by tutti
    assert not accepts(nodes["buy"][2])  # no coordinates
    assert not accepts({**rent["78071914"], "seoInformation": {"numericPrice": 0}})


def test_listing_kind_honours_takeover_category(nodes):
    from flatprice.analysis.fair_price import listing_kind

    rows = [normalize(by_id(nodes["rent"], i), "x").model_dump() for i in ("83461055", "78071914")]
    df = pd.DataFrame(rows)
    assert listing_kind(df).tolist() == ["takeover", "regular"]
    df["offer_type"] = "buy"
    assert listing_kind(df).tolist() == ["regular", "regular"]


# --------------------------------------------------------------------------- free text (see test_adtext.py)


def test_fixture_charges(nodes):
    assert normalize(by_id(nodes["rent"], "65837896"), "x").price_net == 1200
    l = normalize(by_id(nodes["rent"], "83489849"), "x")
    assert l.price == 1850 and l.price_net is None


def test_collapse_reposts(nodes):
    a = normalize(by_id(nodes["rent"], "82220338"), "x")
    b = normalize(by_id(nodes["rent"], "76491950"), "x")
    other = normalize(by_id(nodes["rent"], "78071914"), "x")
    assert [l.portal_id for l in collapse_reposts([a, other, b])] == ["78071914", "76491950"]
    c = b.model_copy(update={"price": b.price + 100})
    assert len(collapse_reposts([a, c])) == 2


# --------------------------------------------------------------------------- scrape (mock API)


def _page(nodes, total, locality=CANTON_LOCALITY):
    return {"searchListingsByQuery": {
        "listings": {"totalCount": total, "edges": [{"node": n} for n in nodes]},
        "filters": [{}, {"name": "location", "value": {"selectedLocalities": [{"localityID": locality}]}}],
    }}


class FakeClient:
    """Pages of `nodes`; those in `company` are agency ads (companyAd), the rest private."""

    def __init__(self, nodes, page_size=4, locality=CANTON_LOCALITY, company=()):
        self.nodes, self.page_size, self.locality = nodes, page_size, locality
        self.company = set(company)
        self.calls = []
        self.closed = False

    def query(self, query, variables):
        self.calls.append(variables)
        assert variables["first"] == tutti.PAGE_SIZE
        c = variables["constraints"]
        assert {"key": "organic", "value": ["tutti"]} in c["strings"]
        assert c["locations"][0]["localities"] == [CANTON_LOCALITY]
        seller = next((s["value"][0] for s in c["strings"] if s["key"] == "companyAd"), None)
        nodes = [n for n in self.nodes if seller is None
                 or (n["listingID"] in self.company) == (seller == "company")]
        o = variables["offset"]
        return _page(nodes[o:o + self.page_size], len(nodes), self.locality)

    def close(self):
        self.closed = True


def _place(nodes, municipality):
    """Move every node into `municipality` (keeping reposts at one shared spot), with
    a title, address and description that name no place."""
    from flatprice import geo

    _, _, g = geo.municipality_shape(municipality)
    x, y = g.representative_point().coords[0]
    out = []
    for k, n in enumerate(nodes):
        if n.get("coordinates") is None:
            out.append(n)
            continue
        dx = 0 if n["listingID"] in ("82220338", "76491950") else k * 1e-5
        out.append({**n, "coordinates": {"latitude": y, "longitude": x + dx}, "address": "",
                    "localization": {**n["localization"], "title": f"Appartamento {k}",
                                     "body": "Bel appartamento."}})
    return out


def test_scrape_end_to_end_offline(nodes):
    placed = _place(nodes["rent"], "paradiso")
    outside = [{**nodes["rent"][0], "listingID": "999", "coordinates": {"latitude": 46.5, "longitude": 8.8}}]
    client = FakeClient(placed + outside)
    portal = Tutti(client_factory=lambda **_: client)
    spec = SearchSpec(label="tutti-paradiso", portal="tutti", locations=["paradiso"])
    got = list(portal.scrape(None, spec, ScrapeConfig()))
    ids = {l.portal_id for l in got}
    assert "999" not in ids  # outside the polygon
    assert "83916061" not in ids and "10011217203" not in ids  # not accepted
    assert "82220338" not in ids and "76491950" in ids  # repost collapsed to the oldest id
    assert len(got) == 8
    assert all(l.search == "tutti-paradiso" for l in got)
    assert client.closed
    # agencies (none here: one empty page), then private sellers
    assert [(c["constraints"]["strings"][-1]["value"][0], c["offset"]) for c in client.calls] == \
        [("company", 0), ("private", 0), ("private", 4), ("private", 8)]

    # second search of the run: served from the cache, filters applied
    rooms_spec = SearchSpec(label="tutti-paradiso-4", portal="tutti", locations=["paradiso"], rooms_min=4)
    got = list(portal.scrape(None, rooms_spec, ScrapeConfig()))
    assert len(client.calls) == 4
    assert got and all(l.rooms >= 4 for l in got)


def test_scrape_rejects_ignored_locality(nodes):
    client = FakeClient(nodes["rent"], locality="something-else")
    portal = Tutti(client_factory=lambda **_: client)
    with pytest.raises(ScrapeError, match="ignored the locality"):
        list(portal.scrape(None, SearchSpec(label="x", portal="tutti", locations=["lugano"]), ScrapeConfig()))


def test_scrape_page_cap(nodes):
    client = FakeClient(nodes["rent"], page_size=2)
    portal = Tutti(client_factory=lambda **_: client)
    assert len(portal.fetch_kind(client, "rent", "private", max_pages=3)) == 6
    assert len(client.calls) == 3


def test_regions_and_registry():
    p = get_portal("tutti")
    assert isinstance(p, Tutti) and p.needs_browser is False
    with pytest.raises(ScrapeError):
        p.regions(SearchSpec(label="x", portal="tutti"))
    with pytest.raises(ScrapeError):
        p.regions(SearchSpec(label="x", portal="tutti", locations=["atlantis"]))


# --------------------------------------------------------------------------- HTTP client


class _Resp:
    def __init__(self, status, body, ctype="application/json"):
        self.status_code, self.text = status, body
        self.content = body.encode()
        self.headers = {"content-type": ctype}

    def json(self):
        return json.loads(self.text)


def _client(monkeypatch, responses, tmp_path):
    from flatprice.portals import http

    monkeypatch.setattr(http.time, "sleep", lambda s: None)
    c = GraphQLClient(delay=(0, 0), backoff_s=0)
    c.debug_dir = tmp_path
    seq = iter(responses)
    sent = []

    def request(method, path, json=None, headers=None):
        assert method == "POST" and path == tutti.GRAPHQL_PATH
        sent.append(headers)
        return next(seq)

    monkeypatch.setattr(c.client, "request", request)
    return c, sent


def test_http_retries_then_succeeds(monkeypatch, tmp_path):
    ise = json.dumps({"errors": [{"message": "Internal Server Error"}], "data": None})
    c, sent = _client(monkeypatch, [_Resp(503, ""), _Resp(200, ise), _Resp(200, '{"data": {"a": 1}}')], tmp_path)
    assert c.query("q", {}) == {"a": 1}
    assert c.n_requests == 3
    assert len({h["X-Tutti-Hash"] for h in sent}) == 3  # a fresh hash per request
    assert c.client.headers["X-Tutti-Source"]


def test_http_schema_change_fails_fast(monkeypatch, tmp_path):
    bad = json.dumps({"errors": [{"message": "Internal Server Error",
                                  "extensions": {"code": "GRAPHQL_VALIDATION_FAILED"}}], "data": None})
    c, _ = _client(monkeypatch, [_Resp(200, bad)], tmp_path)
    with pytest.raises(ScrapeError, match="schema changed"):
        c.query("q", {})
    assert c.n_requests == 1


def test_http_blocked(monkeypatch, tmp_path):
    c, _ = _client(monkeypatch, [_Resp(403, "nope", "text/plain")], tmp_path)
    with pytest.raises(BlockedError):
        c.query("q", {})
    c, _ = _client(monkeypatch, [_Resp(200, "<html>captcha-delivery</html>", "text/html")], tmp_path)
    with pytest.raises(BlockedError):
        c.query("q", {})
    assert any("tutti-blocked" in p.name for p in tmp_path.iterdir())


def test_http_gives_up(monkeypatch, tmp_path):
    c, _ = _client(monkeypatch, [_Resp(500, "")] * 5, tmp_path)
    with pytest.raises(ScrapeError):
        c.query("q", {})


def test_listing_roundtrip(nodes):
    l = normalize(by_id(nodes["rent"], "83461055"), "x")
    assert Listing.model_validate(l.model_dump()).categories == ["APARTMENT", "TAKEOVER"]


def test_misplaced(nodes):
    from flatprice.geo import LUGANO_BFS

    paradiso = 5210
    base = normalize(by_id(nodes["rent"], "78071914"), "x")

    def ad(title, street="", company=False, body=""):
        return Ad(base.model_copy(update={"title": title, "street": street}), company, body)

    assert misplaced(ad("Bel 3.5 locali"), LUGANO_BFS) is None  # no place named
    assert misplaced(ad("8971_5.5 loc. in uno stabile d'epoca a Mendrisio"), LUGANO_BFS) == "names another place"
    assert misplaced(ad("Bellinzona Appartamento di 4.5 locali"), LUGANO_BFS) == "names another place"
    assert misplaced(ad("A Maroggia tra le mura si nasconde un capolavoro"), LUGANO_BFS) == "names another place"
    assert misplaced(ad("Vendesi 3 locali", "Carlazzo (CO), Italia"), LUGANO_BFS) == "abroad"
    assert misplaced(ad("PALAZZINA A SOAZZA"), LUGANO_BFS) == "abroad"
    assert misplaced(ad("3.5 a Viganello"), LUGANO_BFS) is None  # a Lugano quarter
    assert misplaced(ad("Parco Maraini", "Via Massagno 26"), LUGANO_BFS) is None  # a street name
    assert misplaced(ad("Lugano-Paradiso, vista lago"), paradiso) is None
    assert misplaced(ad("Vista lago su Lugano"), paradiso) is None  # "Lugano" as a region name
    assert misplaced(ad("Un angolo di paradiso"), LUGANO_BFS) is None  # common word
    assert misplaced(ad("Appartamento a Massagno"), paradiso) == "names another place"
    # agencies: no street -> must name the municipality
    assert misplaced(ad("Bel 3.5 locali", company=True), paradiso) == "agency, no street"
    assert misplaced(ad("Bel 3.5 locali", "Via Geretta 6", company=True), paradiso) is None
    assert misplaced(ad("Bel 3.5 locali a Paradiso", company=True), paradiso) is None
    # private, no street: the description decides when title and address name nothing
    assert misplaced(ad("Bel 3.5 locali", body="Bellissimo appartamento a Mendrisio"), paradiso) == \
        "description names another place"
    assert misplaced(ad("Bel 3.5 locali", body="A Paradiso, 5 minuti da Mendrisio"), paradiso) is None
    assert misplaced(ad("Bel 3.5 locali", "Via Geretta 6", body="vicino a Mendrisio"), paradiso) is None
    assert misplaced(ad("Bel 3.5 locali", body="Vista su Lugano"), paradiso) is None


def test_scrape_drops_ads_placed_elsewhere(nodes):
    placed = _place(nodes["rent"], "paradiso")

    def variant(lid, title, address=""):
        return {**placed[1], "listingID": lid, "address": address,
                "seoInformation": {"numericPrice": int(lid) * 3, "itSlug": None},  # no reposts
                "localization": {**placed[1]["localization"], "title": title}}

    extra = [variant("555", "3.5 locali a Mendrisio"),
             variant("556", "3.5 locali"),  # agency, no street: located by postcode only
             variant("557", "3.5 locali", "Via Geretta 6"),  # agency with a street
             variant("558", "3.5 locali a Paradiso")]  # agency naming the municipality
    client = FakeClient(placed + extra, company={"556", "557", "558"})
    got = list(Tutti(client_factory=lambda **_: client).scrape(
        None, SearchSpec(label="x", portal="tutti", locations=["paradiso"]), ScrapeConfig()))
    ids = {l.portal_id for l in got}
    assert "555" not in ids and "556" not in ids
    assert {"557", "558"} <= ids


def test_accepts_skips_non_flats(nodes):
    n = by_id(nodes["rent"], "78071914")
    assert not accepts({**n, "localization": {**n["localization"], "title": "CHIOSCO CON OTTIMA RESA"}})


def test_cache_is_keyed_by_locality_and_offer():
    cache = CantonCache()
    cache.put(("geo-canton-ticino", "rent"), [({"listingID": "1"}, False)])
    assert cache.get(("geo-canton-ticino", "rent"), 60) == [({"listingID": "1"}, False)]
    assert cache.get(("geo-canton-ticino", "buy"), 60) is None
    assert cache.get(("geo-city-lugano", "rent"), 60) is None
    assert cache.get(("geo-canton-ticino", "rent"), 0) is None  # expired


def test_proxy_env(monkeypatch):
    from flatprice.portals.tutti import _proxy_url

    monkeypatch.delenv("TUTTI_PROXY_URL", raising=False)
    monkeypatch.delenv("PROXY_URL", raising=False)
    assert _proxy_url() is None
    # the browser's proxy is used: tutti blocks datacenter IPs
    monkeypatch.setenv("PROXY_URL", "http://user-session-{session}:pw@paid:8080")
    url = _proxy_url()
    assert url.startswith("http://user-session-") and url.endswith(":pw@paid:8080") and "{session}" not in url
    monkeypatch.setenv("TUTTI_PROXY_URL", "user:pw@host:8080")
    assert _proxy_url() == "http://user:pw@host:8080"
    monkeypatch.setenv("TUTTI_PROXY_URL", "direct")
    assert _proxy_url() is None
