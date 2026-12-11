"""Tutti.ch adapter (rentals and flats for sale, plain HTTP: no browser needed).

Tutti is a general classifieds site (SMG). Its web app talks to a GraphQL API
(verified Dec 2026; no cookie or CSRF token needed, but datacenter IPs
such as GitHub's runners get HTTP 403, so it goes through PROXY_URL; see `_proxy_url`):

    POST https://www.tutti.ch/api/v10/graphql
    headers X-Tutti-Hash: <uuid4>, X-Tutti-Source, X-Tutti-Client-Identifier
            (without them the `listings` resolver answers "Internal Server Error")
    searchListingsByQuery(category: "realEstate", constraints: {
        strings:   [{key: "listingType", value: ["apartment"]},
                    {key: "priceType",   value: ["RENT" | "BUY"]},
                    {key: "organic",     value: ["tutti"]},
                    {key: "companyAd",   value: ["company" | "private"]}],
        locations: [{key: "location", localities: ["geo-canton-ticino"], radius: null}]})
      { listings(first: <=100, offset: N, sort: TIMESTAMP, direction: ASCENDING) {...} }

Search results are full `Listing` objects: coordinates, address, numeric
price, rooms and m² (`properties`), title and the whole description, so no
detail requests are needed. Introspection is off and validation errors are
masked as "Internal Server Error".

- `organic: tutti` keeps tutti's own ads. Without it about a quarter of the
  rentals (and most sales) are homegate ads re-published by tutti under ids of
  their own, with no link back to the homegate id; we already scrape homegate.
- Locality ids look like `geo-city-<name>` / `geo-canton-<name>`. An unknown id
  is silently ignored (the search covers all of Switzerland), so the response's
  selected localities are checked. Locality matching goes by postal locality,
  not municipality ("geo-city-lugano" misses Pregassona, Viganello, ...), so the
  whole canton is fetched once per run and offer type (`CantonCache`; Dec 2026:
  1,553 rentals in 17 pages, 787 sales in 9) and each search keeps the ads
  inside its municipality polygons, like the flatfox adapter.
- Ads are free text with few fields; flatprice.portals.adtext reads utilities
  (`split_charges`), balcony, elevator, parking, pets, furnished, floor, lease
  takeovers (category "TAKEOVER", honoured by fair_price.listing_kind), the
  half room the rooms field drops ("3½ locali" entered as 3), and skips ads
  filed as flats that are not (`not_a_flat`).
- Ads without a street address are placed at the centroid of the postcode the
  seller picked, for agencies often their office's (Lugano 6900 carried 85
  sale ads in Dec 2026, from Soazza GR to Italy). The canton is fetched per
  seller kind (`companyAd`) to tell agencies apart, and `misplaced` drops an ad
  whose point is probably not the flat's (see there).
- Private sellers often repost the same flat under a new id. Ads at the same
  spot with the same price, rooms and m² are collapsed to the oldest id.
"""

from __future__ import annotations

import os
import sys
import time
import uuid
from dataclasses import dataclass
from typing import Callable, Iterator, Optional

from flatprice.config import ScrapeConfig
from flatprice.models import Listing, SearchSpec
from flatprice.portals import adtext
from flatprice.portals.base import ScrapeError
from flatprice.portals.common import municipality_regions, num, passes_filters, positive
from flatprice.portals.http import PoliteClient, Retry
from flatprice.proxy import proxy_url

BASE = "https://www.tutti.ch"
GRAPHQL_PATH = "/api/v10/graphql"
CANTON_LOCALITY = "geo-canton-ticino"
PAGE_SIZE = 100  # the API's cap per call
CACHE_TTL_S = 3600.0

OFFER_TYPES = {"rent": "RENT", "buy": "BUY"}
SELLER_KINDS = ("company", "private")
ROOMS_PROP = "apartment_realEstateRooms"
SIZE_PROP = "apartment_realEstateSize"
# GraphQL error codes that mean our query no longer fits the schema: not worth retrying.
SCHEMA_ERRORS = {"GRAPHQL_VALIDATION_FAILED", "GRAPHQL_PARSE_FAILED"}

SEARCH_QUERY = """
query SearchListings($constraints: ListingSearchConstraints, $first: Int!, $offset: Int!) {
  searchListingsByQuery(category: "realEstate", constraints: $constraints) {
    listings(first: $first, offset: $offset, sort: TIMESTAMP, direction: ASCENDING) {
      totalCount
      edges { node {
        listingID timestamp
        source { id }
        address
        coordinates { latitude longitude }
        formattedPrice
        seoInformation { numericPrice itSlug: slug(language: IT) }
        localization(language: IT) { title body }
        postcodeInformation { postcode locationName canton { shortName } }
        properties { ... on ListingPropertyText { listingPropertyID text } }
        thumbnail { rendition(width: 470, height: 334) { src } }
      } }
    }
    filters { ... on ListingLocationFilter { name value { selectedLocalities { localityID } } } }
  }
}
"""


# --------------------------------------------------------------------------- #
# Normalisation (testable offline)
# --------------------------------------------------------------------------- #

def _title(node: dict) -> str:
    return ((node.get("localization") or {}).get("title") or "").strip()


def _body(node: dict) -> str:
    return (node.get("localization") or {}).get("body") or ""


def _price(node: dict) -> Optional[float]:
    return positive(num((node.get("seoInformation") or {}).get("numericPrice")))


def properties(node: dict) -> dict[str, str]:
    return {p["listingPropertyID"]: p.get("text") for p in (node.get("properties") or [])
            if isinstance(p, dict) and p.get("listingPropertyID")}


def accepts(node: dict) -> bool:
    """Tutti's own flat ads with a numeric price and coordinates."""
    if (node.get("source") or {}).get("id") not in (None, "tutti"):
        return False
    if adtext.not_a_flat(_title(node)):
        return False
    coords = node.get("coordinates") or {}
    return _price(node) is not None and num(coords.get("latitude")) is not None \
        and num(coords.get("longitude")) is not None


def listing_url(node: dict) -> str:
    slug = (node.get("seoInformation") or {}).get("itSlug") or "immobili"
    return f"{BASE}/it/vi/{slug}/{node['listingID']}"


def normalize(node: dict, search_label: str, offer_type: str = "rent") -> Listing:
    lid = node.get("listingID")
    if not lid:
        raise ValueError("tutti node without listingID")
    title, body = _title(node), _body(node)
    price = _price(node)
    gross, net = (price, None) if offer_type == "buy" else adtext.split_charges(body, price)
    props = properties(node)
    coords = node.get("coordinates") or {}
    pc = node.get("postcodeInformation") or {}
    categories = ["APARTMENT"]
    # A takeover named in the title is left to fair_price.listing_kind's title regex.
    if offer_type == "rent" and adtext.is_takeover(body) and not adtext.is_takeover(title):
        categories.append("TAKEOVER")
    return Listing(
        portal="tutti",
        portal_id=str(lid),
        url=listing_url(node),
        search=search_label,
        offer_type=offer_type,
        title=title,
        street=str(node.get("address") or "").strip(),
        postal_code=str(pc.get("postcode") or ""),
        locality=str(pc.get("locationName") or ""),
        latitude=num(coords.get("latitude")),
        longitude=num(coords.get("longitude")),
        price=gross,
        price_net=net,
        rooms=positive(adtext.fix_half_room(num(props.get(ROOMS_PROP)), title)),
        living_space_m2=positive(num(props.get(SIZE_PROP))),
        categories=categories,
        image_url=((node.get("thumbnail") or {}).get("rendition") or {}).get("src"),
        raw=node,
        **adtext.text_flags(title, body),
    )


# --------------------------------------------------------------------------- #
# Location checks
# --------------------------------------------------------------------------- #

@dataclass
class Ad:
    """A normalised ad plus what the location checks need besides the Listing."""

    listing: Listing
    company: bool = False  # posted by an agency (companyAd), not a private seller
    body: str = ""


def misplaced(ad: Ad, bfs: int) -> Optional[str]:
    """Why the ad's point is probably not the flat's, which would be in
    municipality `bfs`, or None:

    - "abroad": title or address place it in Italy or Mesolcina (GR);
    - "names another place": title or address name another municipality (or
      former comune) and not `bfs`. "Lugano" alone does not count: it is used
      as a region name ("Lugano-Paradiso", "vista su Lugano"), nor does a place
      in a street name ("Via Massagno" is in Lugano);
    - "agency, no street": an agency ad without a street that does not name
      `bfs` (agencies give their office's postcode). Private owners usually
      give their own postcode, so their ads are kept;
    - "description names another place": no street, nothing named in title or
      address, and the description names another municipality but not `bfs`.
    """
    from flatprice.geo import LUGANO_BFS, mentioned_municipalities

    l = ad.listing
    text = adtext.without_street_names(f"{l.title}\n{l.street}")
    if adtext.names_abroad(text):
        return "abroad"
    if bfs in mentioned_municipalities(text, ambiguous=True):
        return None
    if mentioned_municipalities(text) - {LUGANO_BFS}:
        return "names another place"
    if adtext.has_street(l.street):
        return None
    if ad.company:
        return "agency, no street"
    body = adtext.without_street_names(ad.body)
    if mentioned_municipalities(body) - {LUGANO_BFS} and bfs not in mentioned_municipalities(body, ambiguous=True):
        return "description names another place"
    return None


def in_regions(ads: list[Ad], regions: list[tuple[int, object]]) -> list[tuple[Ad, int]]:
    """(ad, bfs) for ads whose point falls inside (or on the border of) one of
    the `regions` [(bfs, polygon)]; the first region wins."""
    import shapely
    from shapely import points

    if not ads:
        return []
    pts = points([a.listing.longitude for a in ads], [a.listing.latitude for a in ads])
    where: list[Optional[int]] = [None] * len(ads)
    for bfs, geom in regions:
        for i, hit in enumerate(shapely.intersects(geom, pts)):
            if hit and where[i] is None:
                where[i] = bfs
    return [(a, b) for a, b in zip(ads, where) if b is not None]


def _id_order(pid: str) -> tuple:
    return (0, int(pid)) if pid.isdigit() else (1, pid)


def collapse_reposts(listings: list[Listing]) -> list[Listing]:
    """One listing per flat: same spot (~10 m), price, rooms and m² -> the oldest id.
    Order is kept."""
    best: dict[tuple, Listing] = {}
    for l in listings:
        key = (round(l.latitude or 0, 4), round(l.longitude or 0, 4), l.price, l.rooms, l.living_space_m2)
        cur = best.get(key)
        if cur is None or _id_order(l.portal_id) < _id_order(cur.portal_id):
            best[key] = l
    keep = {id(l) for l in best.values()}
    return [l for l in listings if id(l) in keep]


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #

def _proxy_url() -> Optional[str]:
    """Proxy for the tutti API: TUTTI_PROXY_URL, else the browser's PROXY_URL.

    Tutti answers 403 to GitHub's datacenter IPs (Dec 2026), so CI goes through
    the residential proxy. "{session}" gets a new random id (flatprice.proxy).
    TUTTI_PROXY_URL=direct skips the proxy even when PROXY_URL is set.
    """
    raw = os.environ.get("TUTTI_PROXY_URL") or os.environ.get("PROXY_URL")
    if not raw or raw.strip().lower() == "direct":
        return None
    url = proxy_url(raw.strip())
    return url if "://" in url else "http://" + url


class GraphQLClient(PoliteClient):
    """tutti.ch's GraphQL API, with the headers of its web app."""

    def __init__(self, delay: tuple[float, float] = (1.0, 2.5), retries: int = 4,
                 backoff_s: float = 5.0, timeout_s: float = 30.0, label: str = "tutti"):
        super().__init__(
            BASE,
            {"Accept": "application/json",
             "Accept-Language": "it-CH,it;q=0.9",
             "Origin": BASE,
             "Referer": f"{BASE}/it/q/immobili-svizzera/Ak8CqcmVhbEVzdGF0ZZTAwMDA",
             "X-Tutti-Source": "web 1.0.0",
             "X-Tutti-Client-Identifier": "web/1.0.0+env-prod"},
            label, delay=delay, retries=retries, backoff_s=backoff_s, timeout_s=timeout_s,
            proxy=_proxy_url(),
        )

    def _data(self, r) -> dict:
        payload = self.json(r)
        errors = payload.get("errors") if isinstance(payload, dict) else None
        data = payload.get("data") if isinstance(payload, dict) else None
        if not errors and isinstance(data, dict):
            return data
        first = (errors or [{}])[0]
        codes = {(e.get("extensions") or {}).get("code") for e in errors or [] if isinstance(e, dict)}
        if codes & SCHEMA_ERRORS:
            raise ScrapeError(f"tutti rejected the query (schema changed?): {first}")
        raise Retry(f"GraphQL error {first}")  # tutti masks transient failures the same way

    def query(self, query: str, variables: dict) -> dict:
        """The response's `data`; GraphQL errors are retried, schema errors raise ScrapeError."""
        return self.request("POST", GRAPHQL_PATH, self._data,
                            json={"query": query, "variables": variables},
                            fresh_headers=lambda: {"X-Tutti-Hash": str(uuid.uuid4())})


# --------------------------------------------------------------------------- #
# Portal
# --------------------------------------------------------------------------- #

def constraints(offer_type: str, locality: str = CANTON_LOCALITY, seller: Optional[str] = None) -> dict:
    strings = [{"key": "listingType", "value": ["apartment"]},
               {"key": "priceType", "value": [OFFER_TYPES[offer_type]]},
               {"key": "organic", "value": ["tutti"]}]
    if seller:
        strings.append({"key": "companyAd", "value": [seller]})
    return {"strings": strings,
            "locations": [{"key": "location", "localities": [locality], "radius": None}]}


def selected_localities(result: dict) -> list[str]:
    return [loc.get("localityID") for f in result.get("filters") or []
            if isinstance(f, dict) and f.get("name") == "location"
            for loc in ((f.get("value") or {}).get("selectedLocalities") or [])]


Node = tuple[dict, bool]  # (GraphQL listing node, posted by an agency)


class CantonCache:
    """Fetched nodes by (locality, offer type), shared by the searches of a run."""

    def __init__(self) -> None:
        self._data: dict[tuple[str, str], tuple[float, list[Node]]] = {}

    def get(self, key: tuple[str, str], ttl_s: float) -> Optional[list[Node]]:
        hit = self._data.get(key)
        return hit[1] if hit and time.monotonic() - hit[0] < ttl_s else None

    def put(self, key: tuple[str, str], nodes: list[Node]) -> None:
        self._data[key] = (time.monotonic(), nodes)

    def clear(self) -> None:
        self._data.clear()


CACHE = CantonCache()


def clear_cache() -> None:
    CACHE.clear()


class Tutti:
    name = "tutti"
    needs_browser = False

    def __init__(self, client_factory: Optional[Callable[..., object]] = None,
                 locality: str = CANTON_LOCALITY, cache: CantonCache = CACHE,
                 cache_ttl_s: float = CACHE_TTL_S):
        self.client_factory = client_factory or GraphQLClient
        self.locality = locality
        self.cache = cache
        self.cache_ttl_s = cache_ttl_s

    def regions(self, spec: SearchSpec) -> list[tuple[int, str, object]]:
        """(bfs, name, polygon) of the spec's municipalities."""
        return municipality_regions(spec, self.name)

    def build_url(self, spec: SearchSpec) -> str:
        return f"{BASE}{GRAPHQL_PATH}"

    def fetch_kind(self, client, offer_type: str, seller: Optional[str], max_pages: int) -> list[dict]:
        """Every node of the locality for `offer_type` and `seller`, paging by offset."""
        nodes: dict[str, dict] = {}
        offset, total, page = 0, None, 0
        while total is None or offset < total:
            if page >= max_pages:
                print(f"[tutti] page cap {max_pages} reached ({total} ads)", file=sys.stderr)
                break
            data = client.query(SEARCH_QUERY, {"constraints": constraints(offer_type, self.locality, seller),
                                               "first": PAGE_SIZE, "offset": offset})
            result = data.get("searchListingsByQuery") or {}
            selected = selected_localities(result)
            if self.locality not in selected:
                raise ScrapeError(f"tutti ignored the locality {self.locality!r} (selected: {selected})")
            listings = result.get("listings") or {}
            total = int(listings.get("totalCount") or 0)
            edges = listings.get("edges") or []
            for e in edges:
                node = (e or {}).get("node") or {}
                if node.get("listingID"):
                    nodes.setdefault(str(node["listingID"]), node)
            page += 1
            if not edges:
                break
            offset += len(edges)
        print(f"[tutti] {self.locality} {offer_type} {seller or 'all'}: {len(nodes)} ads "
              f"({total} reported, {page} pages)", file=sys.stderr)
        return list(nodes.values())

    def fetch_all(self, client, offer_type: str, max_pages: int) -> list[Node]:
        """Every node of the locality for `offer_type`, agencies' then private sellers'."""
        seen: set[str] = set()
        out: list[Node] = []
        for seller in SELLER_KINDS:
            for node in self.fetch_kind(client, offer_type, seller, max_pages):
                if str(node["listingID"]) not in seen:
                    seen.add(str(node["listingID"]))
                    out.append((node, seller == "company"))
        return out

    def nodes(self, offer_type: str, cfg: ScrapeConfig) -> list[Node]:
        key = (self.locality, offer_type)
        cached = self.cache.get(key, self.cache_ttl_s)
        if cached is not None:
            return cached
        client = self.client_factory(delay=tuple(cfg.api_delay_seconds))
        try:
            nodes = self.fetch_all(client, offer_type, max(1, cfg.max_pages_per_search))
        finally:
            close = getattr(client, "close", None)
            if close:
                close()
        self.cache.put(key, nodes)
        return nodes

    def ads(self, nodes: list[Node], spec: SearchSpec) -> tuple[list[Ad], int]:
        """Accepted, normalised ads and the number of skipped nodes."""
        ads: list[Ad] = []
        skipped = 0
        for node, company in nodes:
            if not accepts(node):
                skipped += 1
                continue
            try:
                ads.append(Ad(normalize(node, spec.label, spec.offer_type), company, _body(node)))
            except Exception as exc:  # noqa: BLE001
                skipped += 1
                print(f"[tutti:{spec.label}] skip malformed item: {exc}", file=sys.stderr)
        return ads, skipped

    def scrape(self, page, spec: SearchSpec, cfg: ScrapeConfig) -> Iterator[Listing]:
        regions = self.regions(spec)
        ads, skipped = self.ads(self.nodes(spec.offer_type, cfg), spec)
        located = in_regions(ads, [(b, g) for b, _, g in regions])
        reasons: dict[str, int] = {}
        inside: list[Listing] = []
        for ad, bfs in located:
            why = misplaced(ad, bfs)
            if why:
                reasons[why] = reasons.get(why, 0) + 1
            else:
                inside.append(ad.listing)
        unique = collapse_reposts(inside)
        kept = [l for l in unique if passes_filters(l, spec)]
        dropped = ", ".join(f"{n} {why}" for why, n in sorted(reasons.items())) or "none"
        print(f"[tutti:{spec.label}] {len(located)} in {', '.join(n for _, n, _ in regions)}; "
              f"misplaced: {dropped}; {len(inside) - len(unique)} reposts; {len(kept)} kept "
              f"({skipped} of the canton skipped: not a flat, no price or coords)", file=sys.stderr)
        yield from kept
