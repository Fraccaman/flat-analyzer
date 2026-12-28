"""One static page per flat, made to be shared: dist/flat/<offer type>/<key>.html.

Each page is web/flat.html with the flat's title, description and photo in the
<head> (chat apps show them as the link preview and do not run JavaScript) and
its data embedded as JSON, so opening it does not load the whole data file.
web/flat-page.js renders it.

The figures are the ones in the data file, computed with the site's default tax
profile: a page reads the same for everyone, and its link never carries the
sender's income.
"""

from __future__ import annotations

import html
import json
import re
import shutil
from collections import defaultdict
from pathlib import Path
from statistics import median
from typing import Any

from flatprice.geo import haversine_km

TEMPLATE = "flat.html"

# What a page shows of the comparables (the flat itself is embedded whole).
COMP_FIELDS = ("key", "title", "street", "locality", "municipality", "area", "latitude", "longitude",
               "price", "rooms", "living_space_m2", "loc_approx")
# ... and of the alternatives, shown as small cards.
ALTERNATIVE_FIELDS = (*COMP_FIELDS, "image_url", "verdict", "deal_pct", "scorable")
MAX_ALTERNATIVES = 4
NEARBY_KM = 5
MIN_MARKET = 5  # fewer flats than this do not make a market level
VERDICTS = {"great": "Very low price", "good": "Low price", "fair": "Fair price", "pricey": "Pricey", "over": "Overpriced"}


def page_name(key: str) -> str:
    """File name of a flat's page. Mirrored by flatHref() in web/offers.js."""
    return re.sub(r"[^A-Za-z0-9_-]+", "-", key) + ".html"


def _chf(v: float) -> str:
    return f"CHF {v:,.0f}".replace(",", "'")


def _place(rec: dict) -> str:
    town, area = rec.get("municipality") or rec.get("locality"), rec.get("area")
    return ", ".join(p for p in (area if area != town else None, town) if p)


def preview(rec: dict, offer_type: str) -> tuple[str, str]:
    """(title, description) of a flat's link preview."""
    per = "" if offer_type == "buy" else "/mo"
    price, rooms, area = rec.get("price"), rec.get("rooms"), rec.get("living_space_m2")
    facts = [f"{rooms:g} rooms" if rooms else None, f"{area:g} m²" if area else None, _place(rec) or None]
    title = ", ".join(f for f in facts if f) or rec.get("title") or "Flat"
    if price:
        title += f" · {_chf(price)}{per}"
    # No verdict on data we do not trust.
    fair, verdict = rec.get("fair_price"), VERDICTS.get(rec.get("verdict") or "")
    parts = []
    if fair and verdict and not rec.get("suspicious") and not rec.get("data_suspect"):
        parts.append(f"{verdict}: estimated fair {'price' if offer_type == 'buy' else 'rent'} {_chf(fair)}{per}.")
    if rec.get("title"):
        parts.append(rec["title"])
    return title, " ".join(parts) or "Flat in Ticino"


def _comps(rec: dict, by_key: dict[str, dict]) -> list[dict]:
    """The comparables that are still listed, with their price adjusted to this flat's size.
    None for an ad without a verdict: a room is not comparable with whole flats."""
    if not rec.get("scorable", True):
        return []
    return [{**{f: by_key[c["key"]].get(f) for f in COMP_FIELDS}, "adjusted": c.get("adjusted")}
            for c in rec.get("comps_detail") or [] if c["key"] in by_key]


def _trusted(rec: dict) -> bool:
    return bool(rec.get("scorable", True) and rec.get("price") and not rec.get("suspicious") and not rec.get("data_suspect"))


class Market:
    """Asking prices of the listed flats, by quarter, municipality and overall."""

    def __init__(self, listings: list[dict]):
        self.per_m2: dict[tuple, list[float]] = defaultdict(list)
        self.by_rooms: dict[tuple, list[float]] = defaultdict(list)
        for rec in filter(_trusted, listings):
            for place in self._places(rec):
                if rec.get("chf_per_m2"):
                    self.per_m2[place].append(rec["chf_per_m2"])
                if rec.get("rooms"):
                    self.by_rooms[(*place, rec["rooms"])].append(rec["price"])

    @staticmethod
    def _places(rec: dict) -> list[tuple]:
        """Smallest first; a quarter named like its town is the town."""
        town, area = rec.get("municipality"), rec.get("area")
        return [p for p in (("area", town, area) if area and area != town else None,
                            ("town", town) if town else None, ("all",)) if p]

    def around(self, rec: dict) -> dict:
        """Median CHF/m² of each place the flat is in, and the median price for its number of rooms
        in the smallest place with enough flats. `name` is None for all the listings."""
        def level(values: list[float], place: tuple) -> dict:
            return {"name": place[-1] if len(place) > 1 else None, "median": round(median(values), 2), "n": len(values)}

        places = self._places(rec)
        per_m2 = [level(v, p) for p in places if len(v := self.per_m2.get(p, [])) >= MIN_MARKET]
        same_rooms = next((level(v, p) for p in places
                           if len(v := self.by_rooms.get((*p, rec.get("rooms")), [])) >= MIN_MARKET), None)
        return {"per_m2": per_m2, "same_rooms": same_rooms}


def _alternatives(rec: dict, listings: list[dict]) -> list[dict]:
    """Low-priced flats like this one (within a room and 15% of the price at most) that score higher, nearby."""
    lat, lon, rooms, price = (rec.get(k) for k in ("latitude", "longitude", "rooms", "price"))
    if None in (lat, lon, rooms, price):
        return []
    score = (rec.get("score") or 0) if _trusted(rec) else 0
    found = [r for r in listings
             if r["key"] != rec["key"] and r.get("verdict") in ("great", "good") and _trusted(r)
             and (r.get("score") or 0) > score and r["price"] <= price * 1.15
             and r.get("rooms") is not None and abs(r["rooms"] - rooms) <= 1
             and r.get("latitude") is not None and r.get("longitude") is not None
             and haversine_km(r["latitude"], r["longitude"], lat, lon) <= NEARBY_KM]
    found.sort(key=lambda r: -r["score"])
    return [{f: r.get(f) for f in ALTERNATIVE_FIELDS} for r in found[:MAX_ALTERNATIVES]]


def _tax_row(tax: dict, canton: str, bfs: Any) -> dict | None:
    rows = ((tax.get("cantons") or {}).get(canton) or {}).get("municipalities") or []
    row = next((r for r in rows if r.get("bfs") == bfs), None)
    return {"name": row.get("name"), "multiplier": row.get("multiplier")} if row else None


def _fields(data: dict, offer_type: str) -> dict[str, str]:
    """What fills the {{fields}} of the template for one flat."""
    rec = data["listing"]
    title, description = preview(rec, offer_type)
    image = rec.get("image_url") or ""
    return {
        "offer": offer_type,
        "title": html.escape(title),
        "description": html.escape(description),
        "image": (f'<meta property="og:image" content="{html.escape(image)}">\n'
                  '  <meta name="twitter:card" content="summary_large_image">'
                  if re.match(r"https?://", image) else ""),
        # "<" escaped: ad text must not be able to close the <script>
        "data": json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c"),
    }


def _render(template: str, fields: dict[str, str]) -> str:
    # in one pass, so that braces in an ad's text are left alone
    return re.sub(r"\{\{(\w+)\}\}", lambda m: fields[m[1]], template)


def clear_flat_pages(dist: str | Path, offer_type: str) -> Path:
    """Remove the pages of an offer type (flats delisted since the last build); return their folder."""
    folder = Path(dist) / "flat" / offer_type
    if folder.is_dir():
        shutil.rmtree(folder)
    return folder


def write_flat_pages(payload: dict, dist: str | Path, template: Path) -> int:
    """Write the page of every flat in `payload` (the data file's content); return how many files."""
    offer_type, defaults, tax = payload["offer_type"], payload["defaults"], payload["tax"]
    folder = clear_flat_pages(dist, offer_type)
    folder.mkdir(parents=True)
    source = template.read_text(encoding="utf-8")
    by_key = {rec["key"]: rec for rec in payload["listings"]}
    profile = defaults["tax_profile"]
    shared = {
        "generated_at": payload["generated_at"],
        "modes": payload["modes"],
        "has_estimator": bool(payload["estimator"]),
        "defaults": defaults,
        "tax_reference": _tax_row(tax, profile["canton"], profile["reference_bfs"]),
    }
    market = Market(payload["listings"])
    pages: dict[str, str] = {}
    for rec in payload["listings"]:
        data = {
            **shared,
            "tax_here": _tax_row(tax, profile["canton"], rec.get("municipality_bfs")),
            "listing": rec,
            "comps": _comps(rec, by_key),
            "market": market.around(rec),
            "alternatives": _alternatives(rec, payload["listings"]),
        }
        page = _render(source, _fields(data, offer_type))
        # Also under the keys of its ads on other portals: which one represents the flat can
        # change from day to day, and shared links should survive that.
        for source_ad in rec.get("sources") or []:
            key = source_ad.get("key")
            if key and key not in by_key:
                pages.setdefault(page_name(key), page)
        pages[page_name(rec["key"])] = page
    for name, page in pages.items():
        (folder / name).write_text(page, encoding="utf-8")
    return len(pages)
