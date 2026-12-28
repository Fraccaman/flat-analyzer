"""Collapse cross-portal duplicates: the same physical flat listed on several portals.

Four rules link rows of the Store frame (one row per portal listing). The first three
are cross-portal, and (b) and (c) never link a pair whose stated floors
differ or that an alt_id contradicts (the row says it is a *different* listing
on the other portal):

(a) "id": a row's ``alt_ids`` (e.g. Flatfox ``{"homegate": "<smg_id>"}``) names
    another row's key ``<portal>:<portal_id>``.
(b) "geo": distance < 40 m AND same rooms AND m² within ±5% (or both missing)
    AND matching price. On a shared fallback point (``loc_approx``, see
    flatprice.geo) being "close" says nothing, so there the price must be
    within 0.5% and the title or street must match too.
(c) "text": no distance limit (portals put an ad without an address on
    different postcode centres, ~230 m apart): same rooms, m² within 2% (or both
    missing and the very same title), matching price (1%) and the same distinctive
    title or the same numbered street, and only when the match is one to one among
    the ads online at the same time.
(d) "copy": the same ``flat_id`` (flatprice.analysis.identity; the rule is off before it is
    known), also on one portal: price, rooms and m² are equal, no floor differs, exact points
    are not more than MAX_DIST_M apart, and the floor, the title or the street says so too.
    Two agencies often advertise one flat.

Matching price: the gross rents agree (±3% in rule b), or one copy shows only
one figure and it is the other copy's *net* rent (within CHF 5). Homegate and
Flatfox often carry the net rent of an ad as if it were the gross one, while
tutti's text states the charges.

Linked rows form groups (union-find; a (b) or (c) link that would bring together
two ads of one portal with different titles and a different price or m² is
refused). Each group keeps one canonical row: active first, then the most
complete data, then portal priority (homegate first: longest history), then
key, so the choice is deterministic. Missing descriptive fields of the
canonical row are filled from its duplicates.

Prices are not cross-filled, with two exceptions:

1. Net shown as gross. When a copy states gross and net and the canonical
   row's only figure is that net rent, the canonical row takes gross, net and
   price history from that copy: ``data_corrected = "gross_from_twin"``. When its
   only figure is the copy's gross rent, it just learns the net one.
2. A trusted portal (Flatfox, the API serving the original syndicated data):
   when the canonical row is from another portal and disagrees with the Flatfox
   copy (gross rent more than 3% apart, different rooms, or its latest data
   flagged by flatprice.quality), the canonical row takes Flatfox's rent,
   rooms, m² and title, and gets ``data_corrected = "flatfox"`` and
   ``data_suspect = False``. Flatfox's rent is not used when it looks like the net rent of
   a copy that states both (see `_trusted_rent`): it is trusted
   to be unperturbed, not to be gross.

The canonical row gets:

- ``sources``: [{portal, key, url, price, active[, flag][, basis]}] for every member,
  canonical first then by rent; price is the price the ad currently shows
  (``price_observed`` when present), ``flag`` its data-quality flag, if any, and
  ``basis`` "net" when that price is the flat's net rent, so it is not a
  cheaper offer than the others;
- ``n_sources``: number of members;
- ``first_seen``: the earliest, ``last_seen``: the latest;
- ``days_on_market``, ``n_relists``: the maximum; ``price_drop_pct``: the canonical row's;
- ``active``: any member active.

Less certain copies stay in the list; their shared ``flat_id`` keeps them in one CV
fold and out of each other's comparables.
"""

from __future__ import annotations

import math
import re
import unicodedata
from typing import Any

import numpy as np
import pandas as pd

MAX_DIST_M = 40.0
M2_TOL = 0.05
PRICE_TOL = 0.03
APPROX_PRICE_TOL = 0.005  # rule (b) on a shared fallback point
TEXT_M2_TOL = 0.02  # rule (c)
TEXT_PRICE_TOL = 0.01
NET_TOL_CHF = 5.0  # a rent "is" another copy's net rent
MAX_CHARGES_SHARE = 0.60  # charges above this share of the net rent are not charges
# An unsplit Flatfox rent this far below a copy's gross rent is that copy's rent without charges
# (99% of the ads that state both are below 33%; the x1.366 perturbation is above).
PLAUSIBLE_CHARGES = 0.35
# Two ads of one portal are joined through a third portal's copy only within these, unless titles agree.
SAME_PORTAL_PRICE_TOL = 0.01
SAME_PORTAL_M2_TOL = 0.03
PORTAL_PRIORITY = {"homegate": 0, "flatfox": 1, "tutti": 2}
TRUSTED_PORTALS = ("flatfox",)  # see flatprice.quality
# Taken from the trusted copy when the canonical row disagrees with it.
TRUSTED_FIELDS = ["price", "price_net", "rooms", "living_space_m2", "title"]

# Fields counted for "more complete data" and filled from duplicates when missing.
COMPLETENESS_FIELDS = [
    "price", "price_net", "rooms", "living_space_m2", "floor", "year_built",
    "latitude", "longitude", "street", "image_url", "title",
    "has_balcony", "has_parking", "has_elevator", "pets_allowed",
]
FILL_FIELDS = [
    "rooms", "living_space_m2", "floor", "year_built", "latitude", "longitude",
    "street", "postal_code", "image_url", "has_balcony", "has_parking", "has_elevator",
    "pets_allowed",
]


# Titles made only of these words (and numbers) describe thousands of flats.
GENERIC_WORDS = set("""
    affittare affittasi affitta affitto affittiamo appartamenti appartamento apartment app appt arredato
    attico attica bilocale bright camera camere cercasi con da di e flat for furnished immobile in la lago
    grande luminosa luminosi luminoso lugano locale locali loc massagno mieten mit miete moderno moderna monolocale nel nuovo
    paradiso porza bioggio sorengo piano rent rental room rooms sale spazioso stanza studio the to trilocale
    vendere vendesi vendita vendiamo vista zimmer zu zona a al balcone terrazza parcheggio posteggio con und wohnung
    centro centrale ticino schweiz svizzera chf fr mq m2 m bel bello bellissimo ampio elegante
""".split())
MIN_TITLE_LEN = 15
# Titles are "similar" with this share of their words in common, of at least so many each.
TITLE_OVERLAP, TITLE_MIN_WORDS = 0.6, 4
STREET_WORDS = (r"via|viale|vicolo|strada|stradone|piazza|piazzale|piazzetta|corso|contrada|salita|riva|lungolago|"
                r"gradinata|sentiero|residenza")
_NUMBERED_STREET = re.compile(rf"\b(?:{STREET_WORDS}) ([a-z0-9 ]*?[a-z]{{3,}}) (\d{{1,3}}) ?([a-z]?)\b")


def normalize_text(v: Any) -> str:
    """Lower-case ASCII words separated by single spaces ("Via Brè, 7" -> "via bre 7")."""
    s = "" if _missing(v) else str(v).lower()
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def title_key(title: Any) -> str:
    """Normalised title when it is distinctive enough to recognise one ad's copies, else ""."""
    t = normalize_text(title)
    if len(t) < MIN_TITLE_LEN or all(w.isdigit() or w in GENERIC_WORDS for w in t.split()):
        return ""
    return t


def title_words(title: Any) -> frozenset[str]:
    return frozenset(w for w in normalize_text(title).split() if len(w) > 1)


def similar_titles(a: frozenset[str], b: frozenset[str]) -> bool:
    return min(len(a), len(b)) >= TITLE_MIN_WORDS and len(a & b) >= TITLE_OVERLAP * len(a | b)


def street_key(street: Any) -> str:
    """"via cantonale 12a" for an address with a street name and house number, else ""."""
    m = _NUMBERED_STREET.search(normalize_text(street))
    return f"{m.group(1)} {m.group(2)}{m.group(3)}" if m else ""


def _missing(v: Any) -> bool:
    if v is None or v is pd.NA:
        return True
    if isinstance(v, float) and math.isnan(v):
        return True
    return isinstance(v, str) and not v.strip()


def to_bool(v: Any) -> bool:
    if _missing(v):
        return False
    if isinstance(v, str):
        return v.strip().lower() in {"1", "true", "yes", "y", "t"}
    return bool(v)


class UnionFind:
    def __init__(self, n: int):
        self.parent = list(range(n))

    def find(self, i: int) -> int:
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def listing_keys(df: pd.DataFrame) -> pd.Series:
    if "key" in df.columns:
        return df["key"].astype(str)
    return df["portal"].astype(str) + ":" + df["portal_id"].astype(str)


def _alt_ids(v: Any) -> dict:
    if isinstance(v, dict):
        return {str(k): str(x) for k, x in v.items() if not _missing(x)}
    if isinstance(v, str) and v.strip():
        import json

        try:
            d = json.loads(v)
        except ValueError:
            return {}
        return _alt_ids(d) if isinstance(d, dict) else {}
    return {}


def numbers(df: pd.DataFrame, col: str) -> np.ndarray:
    if col not in df.columns:
        return np.full(len(df), np.nan)
    return pd.to_numeric(df[col], errors="coerce").to_numpy(dtype=float)


def within(a: float, b: np.ndarray, tol: float) -> np.ndarray:
    """|a - b| <= tol * max(a, b), elementwise; False where either is missing."""
    with np.errstate(invalid="ignore"):
        return np.abs(a - b) <= tol * np.maximum(a, b)


def states_split(gross: np.ndarray, net: np.ndarray) -> np.ndarray:
    """The ad states both rents: a net rent below the gross one."""
    with np.errstate(invalid="ignore"):
        return np.isfinite(net) & (gross > net)


def is_net_of(price: Any, gross: Any, net: Any) -> Any:
    """`price` is the net rent (within CHF 5) of a copy asking `gross` with `net`; elementwise."""
    with np.errstate(invalid="ignore"):
        return (np.abs(price - net) <= NET_TOL_CHF) & (gross > net + NET_TOL_CHF) \
            & (gross <= net * (1 + MAX_CHARGES_SHARE))


def link_pairs(df: pd.DataFrame) -> list[tuple[int, int, str]]:
    """(i, j, rule) positional pairs of rows that are the same flat; rule is "id", "geo" or "text"."""
    n = len(df)
    if n < 2:
        return []
    keys = listing_keys(df).tolist()
    pos = {k: i for i, k in enumerate(keys)}
    portals = df["portal"].astype(str).str.lower().tolist()
    pids = df["portal_id"].astype(str).tolist() if "portal_id" in df.columns else [k.split(":", 1)[-1] for k in keys]
    alts = [_alt_ids(v) for v in df["alt_ids"]] if "alt_ids" in df.columns else [{} for _ in range(n)]

    pairs: list[tuple[int, int, str]] = []
    linked: set[tuple[int, int]] = set()
    for i, alt in enumerate(alts):
        for portal, pid in alt.items():
            j = pos.get(f"{portal.lower()}:{pid}")
            if j is not None and j != i:
                pairs.append((min(i, j), max(i, j), "id"))
                linked.add((min(i, j), max(i, j)))

    lat, lon = numbers(df, "latitude"), numbers(df, "longitude")
    rooms, m2, floor = numbers(df, "rooms"), numbers(df, "living_space_m2"), numbers(df, "floor")
    price, net = numbers(df, "price"), numbers(df, "price_net")
    split = states_split(price, net)
    approx = df["loc_approx"].map(to_bool).to_numpy(bool) if "loc_approx" in df.columns else np.zeros(n, bool)
    titles = np.array([title_key(v) for v in df["title"]] if "title" in df.columns else [""] * n, dtype=object)
    plain = np.array([normalize_text(v) for v in df["title"]] if "title" in df.columns else [""] * n, dtype=object)
    streets = np.array([street_key(v) for v in df["street"]] if "street" in df.columns else [""] * n, dtype=object)
    words = [title_words(v) for v in df["title"]] if "title" in df.columns else [frozenset()] * n
    start, end = online_days(df)
    idx = np.flatnonzero(np.isfinite(rooms) & np.isfinite(price))
    if len(idx) < 2:
        return pairs
    portal_arr = np.array(portals, dtype=object)
    ky = 111_195.0  # metres per degree latitude
    mean_lat = float(np.nanmean(lat[idx])) if np.isfinite(lat[idx]).any() else 46.0
    kx = ky * math.cos(math.radians(mean_lat))
    text: list[tuple[int, int]] = []
    for a_pos, i in enumerate(idx):
        cand = idx[a_pos + 1:]
        with np.errstate(invalid="ignore"):
            floors_differ = np.abs(floor[cand] - floor[i]) > 0  # False where either is missing
        cand = cand[(portal_arr[cand] != portals[i]) & (rooms[cand] == rooms[i]) & ~floors_differ]  # cross-portal only
        if not len(cand):
            continue
        dist = np.hypot((lon[cand] - lon[i]) * kx, (lat[cand] - lat[i]) * ky)
        no_m2 = np.isnan(m2[cand]) & np.isnan(m2[i])
        same_title = (titles[cand] == titles[i]) & (titles[i] != "")
        same_street = (streets[cand] == streets[i]) & (streets[i] != "")
        net_match = (~split[i] & split[cand] & is_net_of(price[i], price[cand], net[cand])) \
            | (~split[cand] & split[i] & is_net_of(price[cand], price[i], net[i]))
        # (b)
        near = (dist < MAX_DIST_M) & (no_m2 | within(m2[i], m2[cand], M2_TOL))
        exact = ~approx[cand] & ~approx[i]
        # an equal plain title or a similar one will do when m2 agrees as well
        words_equal = (plain[cand] == plain[i]) & (plain[i] != "")
        said = same_street | same_title | (~no_m2 & words_equal)
        for k in np.flatnonzero(near & ~exact & ~no_m2 & ~said):
            said[k] = similar_titles(words[i], words[cand[k]])
        geo = near & np.where(exact, within(price[i], price[cand], PRICE_TOL) | net_match,
                              (within(price[i], price[cand], APPROX_PRICE_TOL) | net_match) & said)
        # (c) candidates
        size_known = within(m2[i], m2[cand], TEXT_M2_TOL)
        same_text = (same_title | same_street) & (size_known | (no_m2 & words_equal)) \
            & (within(price[i], price[cand], TEXT_PRICE_TOL) | net_match) \
            & (start[cand] <= end[i]) & (start[i] <= end[cand])
        for j, is_geo, is_text in zip(cand.tolist(), geo.tolist(), same_text.tolist()):
            if not (is_geo or is_text):
                continue
            pair = (int(i), int(j))
            if is_text:
                text.append(pair)
            if not is_geo or pair in linked:
                continue
            # contradicted: one row names a different listing on the other's portal
            if alts[i].get(portals[j], pids[j]) != pids[j] or alts[j].get(portals[i], pids[i]) != pids[i]:
                continue
            pairs.append((pair[0], pair[1], "geo"))
            linked.add(pair)

    # (c) one to one: each ad has this single match on the other's portal, whatever linked it
    matches: dict[tuple[int, str], set[int]] = {}
    for i, j in [*text, *linked]:
        matches.setdefault((i, portals[j]), set()).add(j)
        matches.setdefault((j, portals[i]), set()).add(i)
    for i, j in text:
        if (i, j) in linked or len(matches[(i, portals[j])]) > 1 or len(matches[(j, portals[i])]) > 1:
            continue
        if alts[i].get(portals[j], pids[j]) != pids[j] or alts[j].get(portals[i], pids[i]) != pids[i]:
            continue
        pairs.append((i, j, "text"))
    return pairs + _copies(df, {(i, j) for i, j, _ in pairs})


def _copies(df: pd.DataFrame, linked: set[tuple[int, int]]) -> list[tuple[int, int, str]]:
    """Rule (d) of the module doc: pairs not yet in `linked`."""
    if "flat_id" not in df.columns:
        return []
    price, rooms, m2, floor = (numbers(df, c) for c in ("price", "rooms", "living_space_m2", "floor"))
    text = lambda c: df[c].tolist() if c in df.columns else [None] * len(df)  # noqa: E731
    plain, street = ([normalize_text(v) for v in text(c)] for c in ("title", "street"))
    words = [title_words(v) for v in text("title")]
    same = lambda a, b: a == b or (math.isnan(a) and math.isnan(b))  # noqa: E731
    approx = df["loc_approx"].map(to_bool).to_numpy(bool) if "loc_approx" in df.columns else np.zeros(len(df), bool)
    y = numbers(df, "latitude") * 111_195.0
    x = numbers(df, "longitude") * 111_195.0 * math.cos(math.radians(46.0))
    out = []
    for rows in df.reset_index(drop=True).groupby("flat_id").indices.values():
        for k, i in enumerate(rows):
            for j in rows[k + 1:]:
                apart = not approx[i] and not approx[j] and math.hypot(x[i] - x[j], y[i] - y[j]) > MAX_DIST_M
                if apart or (i, j) in linked or price[i] != price[j] or not same(rooms[i], rooms[j]) \
                        or not same(m2[i], m2[j]) or abs(floor[i] - floor[j]) > 0:
                    continue
                if floor[i] == floor[j] or (plain[i] and plain[i] == plain[j]) or similar_titles(words[i], words[j]) \
                        or (len(street[i].split()) > 1 and street[i] == street[j]):
                    out.append((int(i), int(j), "copy"))
    return out


def online_days(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """First and last sighting per row in days (unbounded where unknown)."""
    def days(col: str, missing: float) -> np.ndarray:
        if col not in df.columns:
            return np.full(len(df), missing)
        t = pd.to_datetime(df[col], utc=True, errors="coerce", format="ISO8601")
        d = (t - pd.Timestamp(0, tz="UTC")).dt.total_seconds() / 86400.0
        return d.fillna(missing).to_numpy(float)

    return days("first_seen", -np.inf), days("last_seen", np.inf)


def link_groups(df: pd.DataFrame, pairs: list[tuple[int, int, str]]) -> tuple[np.ndarray, list[tuple[int, int, str]]]:
    """(group root per row, pairs used). "id" links come first, then the pairs that agree
    best on title, price and m² (two similar units of one building: each gets its own copy). A
    heuristic link is dropped when it would join two ads of one portal that look like different flats:
    other title and another price or m²."""
    n = len(df)
    portals = df["portal"].astype(str).str.lower().tolist() if "portal" in df.columns else [""] * n
    price, net, m2 = numbers(df, "price"), numbers(df, "price_net"), numbers(df, "living_space_m2")
    titles = [normalize_text(v) for v in df["title"]] if "title" in df.columns else [""] * n

    def differ(a: int, b: int) -> bool:
        if portals[a] != portals[b]:
            return False
        if titles[a] == titles[b] and not abs(m2[a] - m2[b]) > 0:  # one title, two sizes: units of a project
            return False
        p = within(price[a], price[[b]], SAME_PORTAL_PRICE_TOL)[0] \
            or is_net_of(price[a], price[b], net[b]) or is_net_of(price[b], price[a], net[a])
        size = (np.isnan(m2[a]) and np.isnan(m2[b])) or within(m2[a], m2[[b]], SAME_PORTAL_M2_TOL)[0]
        return not (p and size)

    def rank(pair: tuple[int, int, str]) -> tuple:
        i, j, rule = pair
        net_match = is_net_of(price[i], price[j], net[j]) or is_net_of(price[j], price[i], net[i])
        gap = 0.0 if net_match else abs(price[i] - price[j]) / max(price[i], price[j], 1.0)
        size = abs(m2[i] - m2[j]) if np.isfinite(m2[i]) and np.isfinite(m2[j]) else 0.0
        return ({"id": 0, "geo": 1, "text": 2, "copy": 3}[rule], titles[i] != titles[j], np.nan_to_num(gap), size, i, j)

    uf = UnionFind(n)
    members = {i: [i] for i in range(n)}
    used = []
    for i, j, rule in sorted(pairs, key=rank):
        a, b = uf.find(i), uf.find(j)
        if a != b:
            if rule != "id" and any(differ(x, y) for x in members[a] for y in members[b]):
                continue
            uf.union(a, b)
            members[min(a, b)] = members[a] + members[b]
        used.append((i, j, rule))
    return np.array([uf.find(i) for i in range(n)], dtype=np.int64), used


def _completeness(row: pd.Series) -> int:
    return sum(0 if _missing(row.get(f)) else 1 for f in COMPLETENESS_FIELDS if f in row.index)


def disagrees(df: pd.DataFrame, i: int, j: int, rent: int | None = None) -> bool:
    """Row i vs trusted row j: data flagged / suspect, rooms differ, or the gross rent is beyond
    PRICE_TOL of that of row `rent` (default j; showing its net rent instead is no disagreement)."""
    if not _missing(df.at[i, "data_flag"] if "data_flag" in df.columns else None):
        return True
    if "data_suspect" in df.columns and to_bool(df.at[i, "data_suspect"]):
        return True
    k = j if rent is None else rent
    price, net = numbers(df, "price"), numbers(df, "price_net")
    a, b = price[i], price[k]
    if np.isfinite(a) and np.isfinite(b) and not within(a, np.array([b]), PRICE_TOL)[0] \
            and not is_net_of(a, b, net[k]):
        return True
    ra, rb = numbers(df, "rooms")[[i, j]]
    return bool(np.isfinite(ra) and np.isfinite(rb) and ra != rb)


def _splits(df: pd.DataFrame, members: list[int]) -> list[int]:
    """Members that state gross and net rent, in unsuspected data."""
    price, net = numbers(df, "price"), numbers(df, "price_net")
    ok = states_split(price, net)

    def suspect(i: int) -> bool:
        return ("data_flag" in df.columns and not _missing(df.at[i, "data_flag"])) \
            or ("data_suspect" in df.columns and to_bool(df.at[i, "data_suspect"]))

    return [i for i in members if ok[i] and not suspect(i)]


def _trusted_rent(df: pd.DataFrame, t: int, splits: list[int]) -> int:
    """Row whose rent to use in place of trusted copy t's.

    t itself, unless its rent has no net/gross split and is a net rent: it equals
    the net rent of a copy that states both, or lies below that copy's gross
    rent by no more than plausible charges."""
    price, net = numbers(df, "price"), numbers(df, "price_net")
    if states_split(price[[t]], net[[t]])[0]:
        return t
    for i in splits:
        if is_net_of(price[t], price[i], net[i]):
            return i
    first = numbers(df, "first_price")[t]
    if first > price[t] + NET_TOL_CHF:  # its own rent was cut: the copy is out of date
        return t
    for i in splits:
        if 0 < price[i] - price[t] <= PLAUSIBLE_CHARGES * price[t]:
            return i
    return t


# Taken with the gross rent: the net copy's own history would read as a rent rise.
HISTORY_FIELDS = ["first_price", "min_price", "price_history", "price_change_pct", "price_drop_pct"]


def _take(df: pd.DataFrame, c: int, i: int, fields: list[str]) -> None:
    for f in fields:
        if f in df.columns:
            df.at[c, f] = df.at[i, f]


def _gross_from_twin(df: pd.DataFrame, c: int, splits: list[int]) -> None:
    """Exception 1 of the module doc: canonical row c shows one figure, a copy states both."""
    price, net = numbers(df, "price"), numbers(df, "price_net")
    if c in splits or states_split(price[[c]], net[[c]])[0]:
        return
    for i in splits:
        if is_net_of(price[c], price[i], net[i]):
            _take(df, c, i, ["price", "price_net", *HISTORY_FIELDS])
            df.at[c, "data_corrected"] = "gross_from_twin"
            return
    for i in splits:
        if abs(price[c] - price[i]) <= NET_TOL_CHF and net[i] < price[c]:
            _take(df, c, i, ["price_net"])
            return


def _correct_from_trusted(df: pd.DataFrame, c: int, members: list[int], portals: pd.Series,
                          splits: list[int]) -> None:
    """Exception 2 of the module doc: canonical row c takes the trusted copy's
    price/rooms/m²/title when they disagree, but never a net rent (`_trusted_rent`).

    If c is itself the trusted copy, it is only labelled when another member disagrees."""
    if portals.iat[c] in TRUSTED_PORTALS:
        rent = _trusted_rent(df, c, splits)
        if rent != c:
            _take(df, c, rent, ["price", "price_net", *HISTORY_FIELDS])
            df.at[c, "data_corrected"] = "gross_from_twin"
        elif df.at[c, "data_corrected"] != "gross_from_twin" and any(
                portals.iat[i] not in TRUSTED_PORTALS and disagrees(df, i, c) for i in members):
            df.at[c, "data_corrected"] = "flatfox"
        return
    trusted = [i for i in members if portals.iat[i] in TRUSTED_PORTALS
               and not _missing(df.at[i, "price"] if "price" in df.columns else None)]
    if not trusted:
        return
    t = trusted[0]
    rent = _trusted_rent(df, t, splits)
    if not disagrees(df, c, t, rent):
        return
    _take(df, c, rent, ["price", "price_net"] + (HISTORY_FIELDS if rent != t else []))
    for f in TRUSTED_FIELDS:
        if f not in ("price", "price_net") and f in df.columns and not _missing(df.at[t, f]):
            df.at[c, f] = df.at[t, f]
    _take(df, c, t, ["rooms_conflict"])
    if df.at[c, "data_corrected"] != "gross_from_twin":
        df.at[c, "data_corrected"] = "flatfox"
    if "data_suspect" in df.columns:
        df.at[c, "data_suspect"] = False


def rebase_history(df: pd.DataFrame, i: int) -> None:
    """Restate row i's price history on its gross rent.

    A past price equal to today's net rent is the same rent advertised without charges, not
    a cheaper one, so a gross / net switch is neither a price cut nor a rise."""
    price, net = numbers(df, "price")[i], numbers(df, "price_net")[i]
    if "first_price" not in df.columns or not np.isfinite(price):
        return

    def gross(p: Any) -> Any:
        return p if _missing(p) else (price if is_net_of(float(p), price, net) else p)

    first = gross(df.at[i, "first_price"])
    if _missing(first):
        return
    df.at[i, "first_price"] = first
    if "min_price" in df.columns:
        df.at[i, "min_price"] = gross(df.at[i, "min_price"])
    if "price_history" in df.columns and isinstance(df.at[i, "price_history"], list):
        points = [[d, gross(p)] for d, p in df.at[i, "price_history"]]
        last = len(points) - 1
        df.at[i, "price_history"] = [x for k, x in enumerate(points)
                                     if k in (0, last) or x[1] != points[k - 1][1]]
    change = (price - float(first)) / float(first) * 100.0
    if "price_change_pct" in df.columns:
        df.at[i, "price_change_pct"] = change
    if "price_drop_pct" in df.columns:
        df.at[i, "price_drop_pct"] = max(0.0, -change)


def dedupe(frame: pd.DataFrame) -> pd.DataFrame:
    """Return `frame` with the copies of a flat collapsed (see module doc).

    Adds ``sources``, ``n_sources``, ``dup_rule`` ("id", "geo", "text", "copy", joined by "+", or None)
    to every row. Row order follows the canonical rows' original order.
    """
    df = frame.reset_index(drop=True).copy()
    n = len(df)
    keys = listing_keys(df)
    if "key" not in df.columns:
        df["key"] = keys
    portals = df["portal"].astype(str).str.lower() if "portal" in df.columns else pd.Series("", index=df.index)
    active = df["active"].map(to_bool) if "active" in df.columns else pd.Series(True, index=df.index)

    roots, used = link_groups(df, link_pairs(df))
    rules: dict[int, set] = {}
    for i, j, rule in used:
        rules.setdefault(i, set()).add(rule)
        rules.setdefault(j, set()).add(rule)
    price0, net0 = numbers(df, "price"), numbers(df, "price_net")
    own_split = states_split(price0, net0)

    def source(i: int) -> dict:
        r = df.iloc[i]
        price = r.get("price_observed")
        if _missing(price):
            price = r.get("price")
        if _missing(price):
            price = r.get("price_net")
        out = {
            "portal": str(r.get("portal") or ""),
            "key": str(keys.iat[i]),
            "url": str(r.get("url") or ""),
            "price": None if _missing(price) else float(price),
            "active": bool(active.iat[i]),
        }
        if not _missing(r.get("data_flag")):
            out["flag"] = str(r.get("data_flag"))
        return out

    sources_raw = [source(i) for i in range(n)]  # before any correction below
    if "data_corrected" in df.columns:  # its gross rent is another ad's (identity.gross_from_other_ads)
        own_split = own_split & (df["data_corrected"] != "gross_from_twin").to_numpy(bool)

    def mark_net(rows: list[int], gross: float, net: float) -> None:
        for i in rows:
            shown = sources_raw[i]["price"]
            if shown is not None and not own_split[i] and is_net_of(shown, gross, net):
                sources_raw[i]["basis"] = "net"

    for i in np.flatnonzero(own_split):
        rebase_history(df, int(i))
    if "data_corrected" not in df.columns:
        df["data_corrected"] = None
    df["data_corrected"] = df["data_corrected"].astype(object)
    if "data_suspect" in df.columns:
        df["data_suspect"] = df["data_suspect"].map(to_bool).astype(bool)

    keep = np.ones(n, dtype=bool)
    sources: list = [None] * n
    n_sources = np.ones(n, dtype=np.int64)
    dup_rule: list = [None] * n
    for root in np.unique(roots):
        members = np.flatnonzero(roots == root).tolist()
        if len(members) == 1:
            mark_net(members, price0[members[0]], net0[members[0]])
            sources[members[0]] = [sources_raw[members[0]]]
            continue
        ranked = sorted(members, key=lambda i: (
            not active.iat[i],
            -_completeness(df.iloc[i]),
            PORTAL_PRIORITY.get(portals.iat[i], len(PORTAL_PRIORITY)),
            keys.iat[i],
        ))
        c = ranked[0]
        for i in ranked[1:]:
            keep[i] = False
        for f in FILL_FIELDS:
            if f in df.columns and _missing(df.at[c, f]):
                for i in ranked[1:]:
                    if not _missing(df.at[i, f]):
                        df.at[c, f] = df.at[i, f]
                        break
        splits = _splits(df, ranked)
        _gross_from_twin(df, c, splits)
        _correct_from_trusted(df, c, ranked, portals, splits)
        rebase_history(df, c)
        mark_net(ranked, numbers(df, "price")[c], numbers(df, "price_net")[c])
        others = sorted(ranked[1:], key=lambda i: (sources_raw[i]["price"] is None,
                                                   sources_raw[i]["price"] or 0, keys.iat[i]))
        sources[c] = [sources_raw[c]] + [sources_raw[i] for i in others]
        n_sources[c] = len(members)
        group_rules = set().union(*(rules.get(i, set()) for i in members))
        dup_rule[c] = "+".join(r for r in ("id", "geo", "text", "copy") if r in group_rules)
        if "first_seen" in df.columns:
            vals = [df.at[i, "first_seen"] for i in members if not _missing(df.at[i, "first_seen"])]
            if vals:
                df.at[c, "first_seen"] = min(vals, key=lambda v: pd.Timestamp(v))
        if "last_seen" in df.columns:
            vals = [df.at[i, "last_seen"] for i in members if not _missing(df.at[i, "last_seen"])]
            if vals:
                df.at[c, "last_seen"] = max(vals, key=lambda v: pd.Timestamp(v))
        for f in ("days_on_market", "n_relists"):
            if f in df.columns:
                d = pd.to_numeric(df.loc[members, f], errors="coerce")
                if d.notna().any():
                    df.at[c, f] = d.max()
        if "active" in df.columns:
            df.at[c, "active"] = bool(active.iloc[members].any())

    df["sources"] = sources
    df["n_sources"] = n_sources
    df["dup_rule"] = dup_rule
    return df[keep].reset_index(drop=True)


def summary(before: pd.DataFrame, after: pd.DataFrame) -> dict:
    """Counts for logging/site stats."""
    multi = after[after["n_sources"] > 1] if "n_sources" in after.columns else after.iloc[0:0]
    rules = multi["dup_rule"].value_counts().to_dict() if len(multi) else {}
    return {
        "input": int(len(before)),
        "output": int(len(after)),
        "collapsed": int(len(before) - len(after)),
        "groups": int(len(multi)),
        "groups_by_rule": {str(k): int(v) for k, v in rules.items()},
    }
