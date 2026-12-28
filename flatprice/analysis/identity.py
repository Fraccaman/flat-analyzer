"""Which ads are the same flat, before anything is modelled.

`annotate` runs on every row of one offer type (active and delisted, all
portals) before deduplication, so that both see repaired data. It adds:

- ``rooms`` from the title when it states exactly one room count (portals'
  rooms field is often half a room short), and ``rooms_conflict`` when the two
  differ by 1 or more: then one of them is wrong and nobody knows which;
- ``loc_approx``: the point is a portal's fallback pin (flatprice.geo);
- ``flat_id``: one id per physical flat, however often it is advertised;
- the gross rent, where the only figure an ad gives is the net rent of another ad
  of the flat (`gross_from_other_ads`; ``data_corrected`` = "gross_from_twin");
- ``n_relists`` and a ``first_seen`` / ``days_on_market`` / price history that
  span earlier ads of the flat (see `chain_relists`).

``flat_id`` is generous on purpose. It keeps a flat's own copies out of its
comparables, its CV fold and its history, where wrongly joining two similar
flats costs a comparable, while missing a copy lets a listing confirm its own
price. The published list is only collapsed for near-certain copies, which is
flatprice.dedup's job; its links are the first ones used here.

Sales have one more rule: agencies share a flat under different titles, and one of the
ads often has no address. The same price, m² and rooms are then enough (`pinned`).
In Dec 2026 there were 73 such pairs against 11-31 at neighbouring prices.
For rentals, whose prices are round and sizes alike, the count is what chance gives.

Ads are joined when they agree on rooms and m² and share evidence of place
(title, numbered street, exact point) within a price tolerance. Joining is
transitive, so every step also compares the two *groups*: a group never holds
two stated floors, and never spans different sizes. That is what stops an ad without
m² from chaining a 116 m² flat to a 180 m² one.
"""

from __future__ import annotations

import re
from typing import Any

import numpy as np
import pandas as pd

from flatprice import dedup, geo
from flatprice.dedup import is_net_of, numbers, states_split, to_bool, within

ANNOTATED = "flat_id"  # present once `annotate` has run

# --------------------------------------------------------------------------- rooms

_ROOM_WORD = r"(?:local[ei]|loc\b|vani|stanze|zimmer|zi\b|pi[eè]ces|rooms?\b)"  # not "camere": bedrooms
_FRACTION_RE = re.compile(r"(?<=\d)\s*(?:½|1/2(?!\d))")  # "3 1/2", "31/2", "3½" -> "3.5"
# "3.5", "3,5"; not the price "1.550", "3.5 km" or "1.5 mio"
_HALF_RE = re.compile(r"(?<![\d.,'’/])(\d)[.,]5(?!\d)(?!\s*(?:km|m\b|mq|m2|m²|mio|mil|%|min))", re.I)
_WHOLE_RE = re.compile(r"(?<![\d.,'’/-])(\d)(?:[.,]0)?\s*-?\s*" + _ROOM_WORD, re.I)
_RANGE_RE = re.compile(r"\d\s*(?:/|-|–|\be\b|\bo\b|\bund\b|\bbis\b|\ba\b)\s*\d(?:[.,]5)?\s*-?\s*" + _ROOM_WORD, re.I)
_SHARED_RE = re.compile(r"shared|condivi|\bstanza\b|\bwg\b|\broom (?:in|for)\b|coinquilin", re.I)
ROOMS_CONFLICT = 1.0


def title_rooms(title: Any) -> float | None:
    """The room count a title states, or None: no count, several of them ("2.5 - 3.5 locali",
    "3.5 e monolocale") or a room in a shared flat ("stanza in 3.5")."""
    if not isinstance(title, str) or _SHARED_RE.search(title) or "monolocal" in title.lower():
        return None
    text = _FRACTION_RE.sub(".5", title)
    counts = {int(m.group(1)) + 0.5 for m in _HALF_RE.finditer(text)}
    counts |= {float(m.group(1)) for m in _WHOLE_RE.finditer(text)}
    if len(counts) != 1 or _RANGE_RE.search(text):
        return None
    return counts.pop() or None


def repair_rooms(df: pd.DataFrame) -> pd.DataFrame:
    """Rooms from the title, and ``rooms_conflict`` (see module doc).

    "3 locali" for a flat entered as 3.5 is only less precise: the field stays."""
    df = df.copy()
    df["rooms_conflict"] = False
    if "title" not in df.columns or "rooms" not in df.columns:
        return df
    stated = pd.to_numeric(df["rooms"], errors="coerce").astype(float)
    titled = df["title"].map(title_rooms).astype(float)
    titled = titled.mask((titled % 1 == 0) & (titled + 0.5 == stated))
    df["rooms_conflict"] = ((titled - stated).abs() >= ROOMS_CONFLICT).fillna(False).astype(bool)
    df["rooms"] = titled.where(titled.notna() & stated.notna(), stated)
    return df


# --------------------------------------------------------------------------- same flat

SAME_POINT_M = 30.0  # units of one building, when both points are exact
SAME_PLACE_M = 3000.0  # a street name repeats in other towns
M2_TOL = 0.03
GROUP_M2_TOL = 0.05  # largest size spread within one flat_id
PRICE_GAP = 0.25  # the same flat advertised again at another price
POINT_PRICE_GAP = 0.15  # the point alone: units of one building look alike
SAME_PRICE = 0.005


class _Evidence:
    """Per-row arrays and the pairwise "same flat?" tests on them."""

    def __init__(self, df: pd.DataFrame):
        n = len(df)
        text = lambda c: df[c] if c in df.columns else pd.Series([None] * n)  # noqa: E731
        self.n = n
        self.sale = "offer_type" in df.columns and bool((df["offer_type"] == "buy").any())
        self.portal = np.array(text("portal").astype(str).str.lower().tolist(), dtype=object)
        self.rooms, self.m2, self.floor = (numbers(df, c) for c in ("rooms", "living_space_m2", "floor"))
        self.price, self.net = numbers(df, "price"), numbers(df, "price_net")
        self.split = states_split(self.price, self.net)
        self.lat, self.lon = numbers(df, "latitude"), numbers(df, "longitude")
        self.approx = df["loc_approx"].map(to_bool).to_numpy(bool) if "loc_approx" in df.columns \
            else np.zeros(n, bool)
        self.plain = np.array([dedup.normalize_text(v) for v in text("title")], dtype=object)
        self.title = np.array([dedup.title_key(v) for v in text("title")], dtype=object)
        self.words = [dedup.title_words(t) for t in self.title]
        # the last word of the street and the number: "Via Tomaso Rodari 12" = "via rodari 12"
        self.street = np.array([" ".join(k.split()[-2:]) for k in map(dedup.street_key, text("street"))],
                               dtype=object)
        self.start, self.end = dedup.online_days(df)

    def distance_m(self, i, j) -> np.ndarray:
        kx = 111_195.0 * np.cos(np.radians(46.0))
        return np.hypot((self.lon[i] - self.lon[j]) * kx, (self.lat[i] - self.lat[j]) * 111_195.0)

    def price_gap(self, i, j) -> np.ndarray:
        """Relative price difference; 0 when one shows the other's net rent as its only figure."""
        a, b = self.price[i], self.price[j]
        with np.errstate(invalid="ignore"):
            gap = np.abs(a - b) / np.fmax(a, b)
        net = (~self.split[i] & self.split[j] & is_net_of(a, b, self.net[j])) \
            | (~self.split[j] & self.split[i] & is_net_of(b, a, self.net[i]))
        return np.where(net, 0.0, np.nan_to_num(gap, nan=1.0))

    def same_flat(self, i: np.ndarray, j: np.ndarray) -> np.ndarray:
        """Strength of the evidence that rows i and j are one flat: 0 none, 1 with an unknown
        size, 2 similar, 3 same title, address or price as well as size."""
        rooms = (self.rooms[i] == self.rooms[j]) | (np.isnan(self.rooms[i]) & np.isnan(self.rooms[j]))
        with np.errstate(invalid="ignore"):
            floors_differ = np.abs(self.floor[i] - self.floor[j]) > 0
        ok = rooms & ~floors_differ
        i, j, at = i[ok], j[ok], np.flatnonzero(ok)
        d, gap = self.distance_m(i, j), self.price_gap(i, j)
        no_i, no_j = np.isnan(self.m2[i]), np.isnan(self.m2[j])
        size = within(self.m2[i], self.m2[j], M2_TOL)
        title = (self.title[i] == self.title[j]) & (self.title[i] != "")
        street = (self.street[i] == self.street[j]) & (self.street[i] != "") & ~(d > SAME_PLACE_M)
        near = d < SAME_POINT_M
        point = near & ~self.approx[i] & ~self.approx[j]
        same_price = gap <= SAME_PRICE
        same_title = (self.plain[i] == self.plain[j]) & (self.plain[i] != "") & ~(d > SAME_PLACE_M)
        # a generic title is evidence when everything else is equal too
        copy = same_price & (self.m2[i] == self.m2[j]) & same_title
        pinned = self.sale & (self.price[i] == self.price[j]) & (self.m2[i] == self.m2[j]) \
            & (self.approx[i] | self.approx[j]) & (d < SAME_PLACE_M)
        strong = copy | size & (((title | street) & (gap <= PRICE_GAP)) | (near & same_price & (self.m2[i] == self.m2[j])))
        maybe = size & ~strong & (gap <= PRICE_GAP) & (point | (d < SAME_PLACE_M))
        k = np.flatnonzero(maybe)
        weak = np.zeros(len(i), bool)
        alike = [dedup.similar_titles(self.words[a], self.words[b]) for a, b in zip(i[k], j[k])]
        weak[k] = (point[k] & (gap[k] <= POINT_PRICE_GAP)) | np.array(alike, bool)
        weak |= pinned | (no_i & no_j & title & ~same_price & (gap <= PRICE_GAP) & ~(d > SAME_PLACE_M))
        unsized = (no_i | no_j) & same_price & (title | street | (no_i & no_j & (point | same_title)))
        out = np.zeros(len(ok), np.int64)
        out[at] = np.select([strong, weak, unsized], [3, 2, 1], 0)
        return out


def _blocks(ev: _Evidence):
    """Row pairs (i < j) with equal rooms, one block at a time."""
    for rooms in [*np.unique(ev.rooms[np.isfinite(ev.rooms)]), np.nan]:
        rows = np.flatnonzero(np.isnan(ev.rooms) if np.isnan(rooms) else ev.rooms == rooms)
        if len(rows) > 1:
            a, b = np.triu_indices(len(rows), 1)
            yield rows[a], rows[b]


def _pairs(ev: _Evidence) -> list[tuple[int, int, int, float]]:
    """(i, j, strength, price gap) of every pair that looks like one flat."""
    out = []
    for i, j in _blocks(ev):
        s = ev.same_flat(i, j)
        k = np.flatnonzero(s)
        out += zip(i[k].tolist(), j[k].tolist(), s[k].tolist(), ev.price_gap(i[k], j[k]).tolist())
    return out


def flat_groups(df: pd.DataFrame, ev: _Evidence, pairs: list[tuple[int, int, int, float]]) -> np.ndarray:
    """Group root per row: dedup's links, then `pairs` from the strongest down, each only if the
    two groups agree on floor and size."""
    n = len(df)
    uf = dedup.UnionFind(n)
    floors = [{f} if np.isfinite(f) else set() for f in ev.floor]
    sizes = [(m, m) if np.isfinite(m) else None for m in ev.m2]

    def join(i: int, j: int, certain: bool) -> None:
        a, b = sorted((uf.find(i), uf.find(j)))
        if a == b:
            return
        span = sizes[a] or sizes[b]
        if sizes[a] and sizes[b]:
            span = (min(sizes[a][0], sizes[b][0]), max(sizes[a][1], sizes[b][1]))
        if not certain and (len(floors[a] | floors[b]) > 1
                            or (span and span[1] - span[0] > GROUP_M2_TOL * span[1])):
            return
        uf.union(a, b)
        floors[a], sizes[a] = floors[a] | floors[b], span

    # What the pipeline collapses (active and delisted rows separately) must share an id.
    active = df["active"].map(to_bool).to_numpy(bool) if "active" in df.columns else np.ones(n, bool)
    for part in (np.flatnonzero(active), np.flatnonzero(~active)):
        sub = df.iloc[part].reset_index(drop=True)
        if "portal" in sub.columns:
            for i, j, _ in dedup.link_groups(sub, dedup.link_pairs(sub))[1]:
                join(int(part[i]), int(part[j]), True)
    for i, j, _, _ in sorted(pairs, key=lambda p: (-p[2], p[3], p[0], p[1])):
        join(i, j, False)
    return np.array([uf.find(i) for i in range(n)], dtype=np.int64)


# --------------------------------------------------------------------------- net rents


def gross_from_other_ads(df: pd.DataFrame, ev: _Evidence, roots: np.ndarray) -> pd.DataFrame:
    """Give rentals that show only the net rent the gross one another ad of the flat states.

    dedup does this for copies online together; here the other ad may be delisted or on the
    same portal. The latest ad that states both counts."""
    if ev.sale or "price_net" not in df.columns:
        return df
    df["data_corrected"] = df["data_corrected"].astype(object) if "data_corrected" in df.columns \
        else pd.Series(None, index=df.index, dtype=object)
    suspect = df["data_suspect"].map(to_bool).to_numpy(bool) if "data_suspect" in df.columns \
        else np.zeros(ev.n, bool)
    split = np.flatnonzero(ev.split & ~suspect)
    for i in np.flatnonzero(~ev.split & np.isin(roots, roots[split])):
        twins = split[(roots[split] == roots[i]) & is_net_of(ev.price[i], ev.price[split], ev.net[split])]
        if len(twins):
            j = twins[np.argmax(ev.end[twins])]
            df.at[i, "price"], df.at[i, "price_net"] = ev.price[j], ev.net[j]
            df.at[i, "data_corrected"] = "gross_from_twin"
            dedup.rebase_history(df, int(i))
    return df


# --------------------------------------------------------------------------- relists

MAX_RELIST_GAP_DAYS = 45.0  # after a longer pause it is a new letting, not the same offer
SAME_RUN_DAYS = 1 / 24  # two ads seen within an hour were online in the same scrape
MIN_CHARGES = 0.05  # charges are at least this share of the net rent (99% of the ads that state both)


def _same_basis(ev: _Evidence, group: list[int], a: int, b: int) -> bool:
    """The prices of ads a and b can be compared. Rents can when both ads state gross and net,
    or both give the same figure for the two. Otherwise not if an ad of the flat shows one to
    be the net rent of the other, nor if they differ by what charges usually are: a new ad
    1'400 -> 1'200 is as likely to have left out the charges as to be a cut."""
    if ev.sale:
        return True
    if ev.split[a] != ev.split[b]:
        return False
    if ev.split[a] or (ev.price[a] == ev.net[a] and ev.price[b] == ev.net[b]):
        return True
    lo, hi = sorted((ev.price[a], ev.price[b]))
    if lo * (1 + MIN_CHARGES) <= hi <= lo * (1 + dedup.PLAUSIBLE_CHARGES):
        return False
    return not any(ev.split[k] and is_net_of(lo, ev.price[k], ev.net[k])
                   and hi > lo + dedup.NET_TOL_CHF for k in group)


def _predecessors(ev: _Evidence, pairs: list[tuple[int, int, int, float]], roots: np.ndarray) -> dict[int, int]:
    """{ad: the ad of the same portal it replaced}, one to one: the later ad began
    after the earlier one was last seen, with a size, title or address in common."""
    options = []
    for i, j, strength, gap in pairs:
        if ev.portal[i] != ev.portal[j] or roots[i] != roots[j] or strength == 2:
            continue
        old, new = (i, j) if ev.end[i] < ev.end[j] else (j, i)
        if np.isfinite(ev.end[old]) and SAME_RUN_DAYS < ev.start[new] - ev.end[old] <= MAX_RELIST_GAP_DAYS:
            options.append((ev.plain[i] != ev.plain[j], -strength, ev.start[new] - ev.end[old], gap, new, old))
    prev: dict[int, int] = {}
    replaced: set[int] = set()
    # nearest in time first, so A -> B -> C is not shortened to A -> C
    for _, _, _, _, new, old in sorted(options, key=lambda o: (o[2], *o)):
        if new not in prev and old not in replaced:
            prev[new] = old
            replaced.add(old)
    return prev


def chain_relists(df: pd.DataFrame, ev: _Evidence, pairs: list[tuple[int, int, int, float]],
                  roots: np.ndarray) -> pd.DataFrame:
    """Continue the history of ads that were taken down and posted again under a new id.

    ``n_relists`` = number of earlier ads; ``first_seen`` and ``days_on_market``
    count from the first of them. ``first_price``, ``price_history`` and the change
    since the first price reach back as far as the rents are comparable
    (`_same_basis`): a gross rent replaced by the net one is not a price cut."""
    df["n_relists"] = 0
    prev = _predecessors(ev, pairs, roots) if "first_seen" in df.columns and "last_seen" in df.columns else {}
    if not prev:
        return df
    members: dict[int, list[int]] = {}
    for i, r in enumerate(roots):
        members.setdefault(int(r), []).append(i)
    has_prices = {"first_price", "price_history"} <= set(df.columns)
    suspect = df["data_suspect"].map(to_bool).to_numpy(bool) if "data_suspect" in df.columns \
        else np.zeros(len(df), bool)
    cols = [c for c in ["n_relists", "first_seen", "days_on_market", "first_price", "min_price", "price_history",
                        "price_change_pct", "price_drop_pct"] if c in df.columns]
    new = {c: df[c].tolist() for c in cols}
    for i in sorted(prev, key=lambda k: ev.start[k]):  # earlier ads are final before they are used
        old = prev[i]
        new["n_relists"][i] = new["n_relists"][old] + 1
        new["first_seen"][i] = new["first_seen"][old]
        if "days_on_market" in new:
            began = ev.end[old] - float(new["days_on_market"][old])
            new["days_on_market"][i] = max(float(new["days_on_market"][i]), ev.end[i] - began)
        if not has_prices or suspect[i] or suspect[old] or not _same_basis(ev, members[int(roots[i])], old, i):
            continue
        first, h0, h1 = new["first_price"][old], new["price_history"][old], new["price_history"][i]
        if not (first and np.isfinite(first)) or not isinstance(h0, list) or not isinstance(h1, list):
            continue
        new["first_price"][i] = first
        # only the change points and the latest sighting are kept (Store.price_history)
        points = [*h0, *h1]
        new["price_history"][i] = [p for k, p in enumerate(points)
                                   if k in (0, len(points) - 1) or p[1] != points[k - 1][1]]
        change = (ev.price[i] - first) / first * 100.0
        for c, v in (("price_change_pct", change), ("price_drop_pct", max(0.0, -change))):
            if c in new and np.isfinite(change):
                new[c][i] = v
        if "min_price" in new:
            new["min_price"][i] = np.nanmin([new["min_price"][old], new["min_price"][i]])
    for c in cols:
        df[c] = pd.Series(new[c], index=df.index, dtype=object if c == "price_history" else None)
    return df


# --------------------------------------------------------------------------- entry point


def annotate(rows: pd.DataFrame) -> pd.DataFrame:
    """`rows` (every row of one offer type) with the columns listed in the module doc.

    Row order and index are kept; rows that already have a ``flat_id`` are returned as they are."""
    if ANNOTATED in rows.columns or rows.empty:
        return rows
    index = rows.index
    df = repair_rooms(rows.reset_index(drop=True))
    df["loc_approx"] = geo.approximate_points(df)
    ev = _Evidence(df)
    pairs = _pairs(ev)
    roots = flat_groups(df, ev, pairs)
    keys = dedup.listing_keys(df)
    # named after the group's lowest key, so an id survives from day to day
    df["flat_id"] = keys.groupby(roots).transform("min")
    df = gross_from_other_ads(df, ev, roots)
    df = chain_relists(df, _Evidence(df), pairs, roots)
    df.index = index
    return df
