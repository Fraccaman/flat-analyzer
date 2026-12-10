"""Helpers shared by portal adapters: number parsing, client-side SearchSpec
filters and the municipality polygons of a search."""

from __future__ import annotations

from typing import Optional

from flatprice.models import Listing, SearchSpec
from flatprice.portals.base import ScrapeError


def num(v) -> Optional[float]:
    """float(v), also for "3,5" and "1'200"; None for missing, booleans and junk."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace("'", "").replace("’", "").replace(",", ".").strip())
    except ValueError:
        return None


def to_int(v) -> Optional[int]:
    f = num(v)
    return int(f) if f is not None else None


def positive(v: Optional[float]) -> Optional[float]:
    return v if v is not None and v > 0 else None


def passes_filters(listing: Listing, spec: SearchSpec) -> bool:
    """Client-side SearchSpec filters. A set filter excludes listings lacking the value."""
    price = listing.price if listing.price is not None else listing.price_net
    checks = [
        (listing.rooms, spec.rooms_min, spec.rooms_max),
        (price, spec.price_min, spec.price_max),
        (listing.living_space_m2, spec.size_min, spec.size_max),
    ]
    for value, lo, hi in checks:
        if lo is None and hi is None:
            continue
        if value is None:
            return False
        if lo is not None and value < lo:
            return False
        if hi is not None and value > hi:
            return False
    return True


def municipality_regions(spec: SearchSpec, portal: str) -> list[tuple[int, str, object]]:
    """(bfs, name, polygon) of the municipalities named in `spec.locations`."""
    from flatprice.geo import municipality_shape

    if not spec.locations:
        raise ScrapeError(f"search {spec.label!r}: {portal} needs `locations` (municipalities)")
    out = []
    for loc in spec.locations:
        try:
            out.append(municipality_shape(loc))
        except KeyError as exc:
            raise ScrapeError(f"search {spec.label!r}: {exc}") from None
    return out
