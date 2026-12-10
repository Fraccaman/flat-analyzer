"""Flatfox.ch adapter (rentals and flats for sale, plain HTTP: no browser needed).

Flatfox has a public JSON API (verified Nov 2026, Cloudflare in front but a
browser User-Agent gets through; robots.txt allows `/`):

    GET /api/v1/pin/?west=&east=&south=&north=&offer_type=RENT&max_count=400
        -> [{pk, smg_id, latitude, longitude, price_display, price_unit, ...}]
        Hard cap of 400 pins per call, so the bounding box is split
        recursively (quadtree) until every tile returns fewer than 400.
    GET /api/v1/public-listing/?pk=1&pk=2&...&expand=cover_image&limit=100
        -> {count, next, results: [listing, ...]}

A search's `locations` are municipality names/slugs. Each is mapped to its
polygon in data/geo/ti_municipalities.geojson; the polygon's bbox drives the
pin queries and only pins inside the polygon are kept. Unlike homegate's
"luogo-lugano" search this covers the whole municipality (Pregassona,
Viganello, ...).

The pin endpoint's price/room filters are not reliable (the price filter
targets a different field than `price_display`), so all SearchSpec filters
are applied client-side after normalisation.

Sales (`offer_type: buy`) query `offer_type=SALE`; their items have
`price_unit` "sell" and the price in `selling_price` or, with
`price_display_type` TOTAL, `price_display` (verified Dec 2026). It is stored
in `Listing.price` (see flatprice.models).

`smg_id` is the SMG (homegate / ImmoScout24) listing id of syndicated ads;
it is kept as `Listing.alt_ids["homegate"]` so flatprice.dedup can collapse
the two copies of the same flat.
"""

from __future__ import annotations

import os
import sys
from typing import Callable, Iterable, Iterator, Optional

from flatprice.config import ScrapeConfig
from flatprice.models import Listing, SearchSpec
from flatprice.portals.adtext import FURNISHED_RE
from flatprice.portals.base import ScrapeError
from flatprice.portals.common import municipality_regions, passes_filters  # noqa: F401 (re-export)
from flatprice.portals.common import num as _num
from flatprice.portals.common import to_int as _int
from flatprice.portals.http import PoliteClient

BASE = "https://flatfox.ch"
PIN_PATH = "/api/v1/pin/"
LISTING_PATH = "/api/v1/public-listing/"
MAX_PINS = 400
DETAIL_BATCH = 100
MAX_DEPTH = 10  # 4**10 tiles: never reached in practice

# Flatfox `price_unit` -> factor to CHF/month. Per-m2 units are skipped.
UNIT_TO_MONTHLY = {None: 1.0, "": 1.0, "monthly": 1.0, "yearly": 1 / 12, "weekly": 52 / 12}

# offer_type -> Flatfox offer_type
OFFER_TYPES = {"rent": "RENT", "buy": "SALE"}
SALE_UNIT = "sell"

# Apartment object types to keep (object_category APARTMENT minus rooms in a flat).
SKIP_OBJECT_TYPES = {"SINGLE_ROOM"}

# Flatfox attribute name -> Listing field.
ATTRIBUTE_FLAGS = {
    "balconygarden": "has_balcony",
    "lift": "has_elevator",
    "parkingspace": "has_parking",
    "garage": "has_parking",
    "petsallowed": "pets_allowed",
}

BBox = tuple[float, float, float, float]  # west, south, east, north


# --------------------------------------------------------------------------- #
# Pure helpers (testable offline)
# --------------------------------------------------------------------------- #

def _abs_url(u: Optional[str]) -> Optional[str]:
    if not u:
        return None
    return u if u.startswith("http") else BASE + (u if u.startswith("/") else "/" + u)


def is_rent_apartment(item: dict) -> bool:
    """Monthly-priceable apartment rentals only (no rooms, houses, offices, parking)."""
    if item.get("offer_type") not in (None, "RENT"):
        return False
    if item.get("object_category") not in (None, "APARTMENT"):
        return False
    if item.get("object_type") in SKIP_OBJECT_TYPES:
        return False
    return item.get("price_unit") in UNIT_TO_MONTHLY


def sale_price(item: dict) -> Optional[float]:
    """Asking price (CHF) of a sale item; None when not published."""
    price = _num(item.get("selling_price"))
    if price is None and item.get("price_display_type") in (None, "TOTAL"):
        price = _num(item.get("price_display"))
    return price if price and price > 0 else None


def is_sale_apartment(item: dict) -> bool:
    """Apartments for sale with a published total price."""
    if item.get("offer_type") != "SALE":
        return False
    if item.get("object_category") not in (None, "APARTMENT"):
        return False
    if item.get("object_type") in SKIP_OBJECT_TYPES:
        return False
    return item.get("price_unit") in (None, "", SALE_UNIT) and sale_price(item) is not None


def accepts(item: dict, offer_type: str = "rent") -> bool:
    return is_sale_apartment(item) if offer_type == "buy" else is_rent_apartment(item)


def normalize(item: dict, search_label: str, offer_type: str = "rent") -> Listing:
    """Convert one public-listing item into a canonical Listing (rent: CHF/month;
    buy: price in CHF)."""
    pk = item.get("pk")
    if pk is None:
        raise ValueError("flatfox item without pk")
    unit = item.get("price_unit")
    if offer_type == "buy":
        net, gross = None, sale_price(item)
    else:
        if unit not in UNIT_TO_MONTHLY:
            raise ValueError(f"flatfox item {pk}: unsupported price_unit {unit!r}")
        factor = UNIT_TO_MONTHLY[unit]

        def monthly(v):
            f = _num(v)
            return round(f * factor, 2) if f is not None else None

        net, charges = _num(item.get("rent_net")), _num(item.get("rent_charges"))
        gross = _num(item.get("rent_gross"))
        if gross is None and net is not None and charges is not None:
            gross = net + charges
        gross, net = monthly(gross), monthly(net)

    object_type = item.get("object_type") or ""
    title = (item.get("description_title") or item.get("public_title")
             or item.get("short_title") or "").strip()
    attrs = {a.get("name") for a in (item.get("attributes") or []) if isinstance(a, dict)}
    flags: dict[str, Optional[bool]] = {f: None for f in set(ATTRIBUTE_FLAGS.values())}
    for name, field in ATTRIBUTE_FLAGS.items():
        if name in attrs:
            flags[field] = True

    space = _num(item.get("surface_living")) or _num(item.get("livingspace"))
    smg = str(item.get("smg_id") or "").strip()
    cover = item.get("cover_image") if isinstance(item.get("cover_image"), dict) else {}
    zipcode = item.get("zipcode")

    return Listing(
        portal="flatfox",
        portal_id=str(pk),
        url=_abs_url(item.get("url")) or f"{BASE}/{pk}/",
        search=search_label,
        offer_type=offer_type,
        title=title,
        street=str(item.get("street") or ""),
        postal_code="" if zipcode is None else str(zipcode),
        locality=str(item.get("city") or ""),
        latitude=_num(item.get("latitude")),
        longitude=_num(item.get("longitude")),
        price=gross,
        price_net=net,
        rooms=_num(item.get("number_of_rooms")),
        living_space_m2=space if space else None,
        floor=_int(item.get("floor")),
        year_built=_int(item.get("year_built")),
        is_furnished=bool(item.get("is_furnished")) or object_type == "FURNISHED_FLAT"
        or bool(FURNISHED_RE.search(title)),
        categories=[object_type] if object_type else [],
        image_url=_abs_url(cover.get("url")),
        alt_ids={"homegate": smg} if smg else {},
        raw=item,
        **flags,
    )


def split_bbox(bbox: BBox) -> list[BBox]:
    """Four quadrants of `bbox` (west, south, east, north)."""
    w, s, e, n = bbox
    mx, my = (w + e) / 2, (s + n) / 2
    return [(w, s, mx, my), (mx, s, e, my), (w, my, mx, n), (mx, my, e, n)]


def fetch_pins(get_pins: Callable[[BBox], list], bbox: BBox, geom=None,
               max_pins: int = MAX_PINS, max_depth: int = MAX_DEPTH, _depth: int = 0) -> dict:
    """All pins in `bbox` as {pk: pin}, splitting tiles that hit the API cap.

    `get_pins(bbox)` performs one pin query. Tiles that do not intersect
    `geom` (a shapely geometry, optional) are not queried at all.
    """
    if geom is not None:
        from shapely.geometry import box

        if not geom.intersects(box(*bbox)):
            return {}
    pins = get_pins(bbox)
    if len(pins) >= max_pins and _depth < max_depth:
        out: dict = {}
        for quad in split_bbox(bbox):
            out.update(fetch_pins(get_pins, quad, geom, max_pins, max_depth, _depth + 1))
        return out
    if len(pins) >= max_pins:
        print(f"[flatfox] tile {bbox} still capped at depth {_depth}", file=sys.stderr)
    return {p["pk"]: p for p in pins if isinstance(p, dict) and p.get("pk") is not None}


def pins_in_polygon(pins: Iterable[dict], geom) -> list[dict]:
    """Pins whose coordinates fall inside (or on the border of) `geom`."""
    from shapely import points

    pins = [p for p in pins if _num(p.get("latitude")) is not None and _num(p.get("longitude")) is not None]
    if not pins:
        return []
    pts = points([float(p["longitude"]) for p in pins], [float(p["latitude"]) for p in pins])
    import shapely

    inside = shapely.intersects(geom, pts)
    return [p for p, ok in zip(pins, inside) if ok]


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #

def _proxy_url() -> Optional[str]:
    """Proxy for the flatfox API: FLATFOX_PROXY_URL only. Flatfox works without one,
    so the (paid, per-GB) PROXY_URL of the browser is not used here."""
    url = os.environ.get("FLATFOX_PROXY_URL")
    if not url:
        return None
    return url if "://" in url else "http://" + url


class HttpClient(PoliteClient):
    """Flatfox's JSON API, with the headers its own search page sends for its XHRs."""

    def __init__(self, delay: tuple[float, float] = (0.5, 1.5), retries: int = 4,
                 backoff_s: float = 5.0, timeout_s: float = 30.0, label: str = "flatfox"):
        super().__init__(
            BASE,
            {"Accept": "application/json, text/plain, */*",
             "Accept-Language": "it-CH,it;q=0.9,de-CH;q=0.8,en;q=0.7",
             "Referer": f"{BASE}/it/search/",
             "Sec-Fetch-Dest": "empty", "Sec-Fetch-Mode": "cors", "Sec-Fetch-Site": "same-origin"},
            label, delay=delay, retries=retries, backoff_s=backoff_s, timeout_s=timeout_s,
            proxy=_proxy_url(),
        )

    def get_json(self, path: str, params) -> object:
        return self.request("GET", path, self.json, params=params)


# --------------------------------------------------------------------------- #
# Portal
# --------------------------------------------------------------------------- #

class Flatfox:
    name = "flatfox"
    needs_browser = False

    def __init__(self, client_factory: Optional[Callable[[], object]] = None,
                 max_pins: int = MAX_PINS):
        self.client_factory = client_factory or HttpClient
        self.max_pins = max_pins

    @staticmethod
    def pin_params(bbox: BBox, max_pins: int = MAX_PINS, offer_type: str = "rent") -> dict:
        w, s, e, n = bbox
        return {"west": f"{w:.6f}", "east": f"{e:.6f}", "south": f"{s:.6f}", "north": f"{n:.6f}",
                "offer_type": OFFER_TYPES[offer_type], "object_category": "APARTMENT",
                "max_count": str(max_pins)}

    def regions(self, spec: SearchSpec) -> list[tuple[int, str, object]]:
        """(bfs, name, polygon) of the spec's municipalities."""
        return municipality_regions(spec, self.name)

    def build_url(self, spec: SearchSpec) -> str:
        from urllib.parse import urlencode

        _bfs, _name, geom = self.regions(spec)[0]
        w, s, e, n = geom.bounds
        params = self.pin_params((w, s, e, n), self.max_pins, spec.offer_type)
        return f"{BASE}{PIN_PATH}?{urlencode(params)}"

    def collect_pins(self, client, spec: SearchSpec) -> list[dict]:
        """Pins inside the spec's municipality polygons (deduplicated by pk)."""
        def get_pins(bbox: BBox) -> list:
            data = client.get_json(PIN_PATH, self.pin_params(bbox, self.max_pins, spec.offer_type))
            if not isinstance(data, list):
                raise ScrapeError(f"unexpected pin response: {type(data).__name__}")
            return data

        kept: dict = {}
        for _bfs, name, geom in self.regions(spec):
            pins = fetch_pins(get_pins, geom.bounds, geom, self.max_pins)
            inside = pins_in_polygon(pins.values(), geom)
            print(f"[flatfox:{spec.label}] {name}: {len(pins)} pins in bbox, {len(inside)} inside",
                  file=sys.stderr)
            for p in inside:
                kept.setdefault(p["pk"], p)
        return list(kept.values())

    def fetch_details(self, client, pks: list) -> list[dict]:
        out: list[dict] = []
        for i in range(0, len(pks), DETAIL_BATCH):
            chunk = pks[i:i + DETAIL_BATCH]
            params = [("pk", str(pk)) for pk in chunk] + [("expand", "cover_image"),
                                                          ("limit", str(DETAIL_BATCH))]
            data = client.get_json(LISTING_PATH, params)
            results = data.get("results") if isinstance(data, dict) else data
            if not isinstance(results, list):
                raise ScrapeError("unexpected public-listing response")
            out.extend(r for r in results if isinstance(r, dict))
        return out

    def scrape(self, page, spec: SearchSpec, cfg: ScrapeConfig) -> Iterator[Listing]:
        client = self.client_factory(delay=tuple(cfg.api_delay_seconds))
        try:
            pins = self.collect_pins(client, spec)
            items = self.fetch_details(client, [p["pk"] for p in pins])
            kept = skipped = 0
            for item in items:
                if not accepts(item, spec.offer_type):
                    skipped += 1
                    continue
                try:
                    listing = normalize(item, spec.label, spec.offer_type)
                except Exception as exc:  # noqa: BLE001
                    print(f"[flatfox:{spec.label}] skip malformed item: {exc}", file=sys.stderr)
                    continue
                if not passes_filters(listing, spec):
                    skipped += 1
                    continue
                kept += 1
                yield listing
            print(f"[flatfox:{spec.label}] {len(pins)} pins, {len(items)} details, {kept} kept, "
                  f"{skipped} skipped (type/unit/filters)", file=sys.stderr)
        finally:
            close = getattr(client, "close", None)
            if close:
                close()
