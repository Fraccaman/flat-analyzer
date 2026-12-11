"""SQLite persistence: runs, listings (latest state) and per-run observations."""

from __future__ import annotations

import csv
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

import numpy as np
import pandas as pd

from flatprice.models import Listing

SCHEMA_VERSION = 5

# Listing fields persisted as columns (order = column order in load_frame()).
LISTING_FIELDS = [
    "portal", "portal_id", "url", "search", "title", "street", "postal_code", "locality",
    "latitude", "longitude", "price", "price_net", "rooms", "living_space_m2", "floor",
    "year_built", "is_furnished", "has_balcony", "has_parking", "has_elevator",
    "pets_allowed", "categories", "image_url", "alt_ids", "offer_type",
]
BOOL_FIELDS = ["is_furnished", "has_balcony", "has_parking", "has_elevator", "pets_allowed"]
# Fields that keep their first-seen value on upsert (the search label that
# first found the listing wins; identity fields never change).
IMMUTABLE_FIELDS = {"portal", "portal_id", "search", "offer_type"}
ACTIVE_STATUSES = ("ok", "partial")
# A blocked or failed search keeps the listings of its last successful run for
# at most this many days (counted from the search's latest attempt).
STALE_AFTER_DAYS = 7

_MIGRATIONS = {
    1: """
    CREATE TABLE runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        status TEXT NOT NULL DEFAULT 'running',
        n_listings INTEGER,
        errors TEXT
    );
    CREATE TABLE listings (
        key TEXT PRIMARY KEY,
        portal TEXT NOT NULL,
        portal_id TEXT NOT NULL,
        url TEXT NOT NULL,
        search TEXT NOT NULL,
        title TEXT,
        street TEXT,
        postal_code TEXT,
        locality TEXT,
        latitude REAL,
        longitude REAL,
        rent_gross REAL,
        rent_net REAL,
        rooms REAL,
        living_space_m2 REAL,
        floor INTEGER,
        year_built INTEGER,
        is_furnished INTEGER NOT NULL DEFAULT 0,
        has_balcony INTEGER,
        has_parking INTEGER,
        has_elevator INTEGER,
        pets_allowed INTEGER,
        categories TEXT NOT NULL DEFAULT '[]',
        image_url TEXT,
        first_seen TEXT NOT NULL,
        last_seen TEXT NOT NULL
    );
    CREATE TABLE observations (
        run_id INTEGER NOT NULL REFERENCES runs(id),
        listing_key TEXT NOT NULL REFERENCES listings(key),
        seen_at TEXT NOT NULL,
        rent_gross REAL,
        rent_net REAL,
        PRIMARY KEY (run_id, listing_key)
    );
    CREATE INDEX observations_by_listing ON observations(listing_key, seen_at);
    CREATE TABLE run_searches (
        run_id INTEGER NOT NULL REFERENCES runs(id),
        search_label TEXT NOT NULL,
        status TEXT NOT NULL,
        n INTEGER,
        error TEXT,
        PRIMARY KEY (run_id, search_label)
    );
    """,
    # v2: cross-portal ids of the same flat (JSON object, see Listing.alt_ids).
    2: """
    ALTER TABLE listings ADD COLUMN alt_ids TEXT NOT NULL DEFAULT '{}';
    """,
    # v3: per-observation snapshot (rooms, m2, title, result page) and a data-quality
    # flag (flatprice/quality.py), plus the number of flagged observations per run.
    # Old observations get a snapshot only for the latest sighting of each listing
    # (the listings row holds exactly those values); `page` is inferred for old
    # homegate observations from insertion order (20 results per page, approximate).
    3: """
    ALTER TABLE observations ADD COLUMN rooms REAL;
    ALTER TABLE observations ADD COLUMN living_space_m2 REAL;
    ALTER TABLE observations ADD COLUMN title TEXT;
    ALTER TABLE observations ADD COLUMN page INTEGER;
    ALTER TABLE observations ADD COLUMN flag TEXT;
    ALTER TABLE runs ADD COLUMN n_flagged INTEGER;
    CREATE TEMP TABLE _latest AS
        SELECT listing_key, MAX(run_id) AS run_id FROM observations GROUP BY listing_key;
    UPDATE observations SET
        rooms = (SELECT l.rooms FROM listings l WHERE l.key = observations.listing_key),
        living_space_m2 = (SELECT l.living_space_m2 FROM listings l WHERE l.key = observations.listing_key),
        title = (SELECT COALESCE(l.title, '') FROM listings l WHERE l.key = observations.listing_key)
    WHERE run_id = (SELECT t.run_id FROM _latest t WHERE t.listing_key = observations.listing_key);
    CREATE TEMP TABLE _pages AS
        SELECT o.rowid AS rid,
               (ROW_NUMBER() OVER (PARTITION BY o.run_id, l.search ORDER BY o.rowid) - 1) / 20 + 1 AS page
        FROM observations o
        JOIN listings l ON l.key = o.listing_key
        JOIN runs r ON r.id = o.run_id
        WHERE l.portal = 'homegate' AND r.status <> 'seed';
    UPDATE observations SET page = (SELECT p.page FROM _pages p WHERE p.rid = observations.rowid)
    WHERE rowid IN (SELECT rid FROM _pages);
    DROP TABLE _latest;
    DROP TABLE _pages;
    """,
    # v4: flats for sale next to rentals (see flatprice.offers).
    4: """
    ALTER TABLE listings ADD COLUMN offer_type TEXT NOT NULL DEFAULT 'rent';
    """,
    # v5: one asking-price field for both offer types: rent (CHF/month) or sale price (CHF).
    5: """
    ALTER TABLE listings RENAME COLUMN rent_gross TO price;
    ALTER TABLE listings RENAME COLUMN rent_net TO price_net;
    ALTER TABLE observations RENAME COLUMN rent_gross TO price;
    ALTER TABLE observations RENAME COLUMN rent_net TO price_net;
    """,
}
# Listing fields that are also snapshotted per observation.
SNAPSHOT_FIELDS = ["rooms", "living_space_m2", "title"]


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _iso(ts: datetime | str | None) -> str:
    if ts is None:
        return _now()
    if isinstance(ts, str):
        ts = datetime.fromisoformat(ts)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def _to_db(field: str, value):
    if field == "categories":
        return json.dumps(list(value or []), ensure_ascii=False)
    if field == "alt_ids":
        return json.dumps(dict(value or {}), ensure_ascii=False, sort_keys=True)
    if field in BOOL_FIELDS and value is not None:
        return int(bool(value))
    return value


def _is_flat(categories: list[str]) -> bool:
    """Apartment-type ad (no houses, villas, ...); no categories counts as a flat."""
    return not categories or any("APARTMENT" in c or "FLAT" in c or c in ("STUDIO", "LOFT", "DUPLEX")
                                 for c in categories)


def price_history(obs: pd.DataFrame) -> dict[str, list[list]]:
    """Per listing key: [[YYYY-MM-DD, price], ...] at every price change, plus the
    latest sighting (so a step chart reaches the last day the ad was seen).

    `obs`: observations with key, seen_at and price, in time order (pass the
    trusted ones only). Unchanged sightings are dropped to keep the site data small.
    """
    out: dict[str, list[list]] = {}
    priced = obs[obs["price"].notna()]
    for key, grp in priced.groupby("key", sort=False):
        points: list[list] = []
        tail = None  # latest sighting at an unchanged price
        for seen, price in zip(grp["seen_at"], grp["price"]):
            day, value = str(seen)[:10], float(price)
            value = int(value) if value.is_integer() else round(value, 2)
            if points and points[-1][1] == value:
                tail = [day, value]
                continue
            points.append([day, value])
            tail = None
        if tail and tail[0] != points[-1][0]:
            points.append(tail)
        out[key] = points
    return out


class Store:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self._migrate()

    # -- schema ------------------------------------------------------------ #

    def _migrate(self) -> None:
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        for v in sorted(_MIGRATIONS):
            if v > version:
                try:
                    self.conn.executescript(
                        f"BEGIN;\n{_MIGRATIONS[v]}\nPRAGMA user_version = {v};\nCOMMIT;")
                except Exception:
                    if self.conn.in_transaction:
                        self.conn.rollback()
                    raise
        if version < 3 <= self.schema_version:
            has_obs = self.conn.execute("SELECT 1 FROM observations LIMIT 1").fetchone()
            if has_obs:
                # Backfill the quality flags of the existing history (default rules).
                from flatprice import quality

                quality.apply(self)

    @property
    def schema_version(self) -> int:
        return self.conn.execute("PRAGMA user_version").fetchone()[0]

    # -- runs -------------------------------------------------------------- #

    def start_run(self, started_at: datetime | str | None = None, status: str = "running") -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO runs (started_at, status) VALUES (?, ?)", (_iso(started_at), status)
            )
        return int(cur.lastrowid)

    def finish_run(self, run_id: int, status: str, n_listings: int,
                   errors: Optional[Iterable] = None,
                   finished_at: datetime | str | None = None) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE runs SET finished_at = ?, status = ?, n_listings = ?, errors = ? WHERE id = ?",
                (_iso(finished_at), status, n_listings,
                 json.dumps(list(errors or []), ensure_ascii=False, default=str), run_id),
            )

    def load_runs(self) -> pd.DataFrame:
        """Every scrape run (id, started_at, finished_at, status, n_listings, n_flagged)."""
        return pd.read_sql_query(
            "SELECT id, started_at, finished_at, status, n_listings, n_flagged FROM runs ORDER BY id",
            self.conn,
        )

    def record_search(self, run_id: int, label: str, status: str, n: int,
                      error: Optional[str] = None) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO run_searches (run_id, search_label, status, n, error) "
                "VALUES (?, ?, ?, ?, ?)",
                (run_id, label, status, n, error),
            )

    # -- listings ---------------------------------------------------------- #

    def record(self, run_id: int, listings: list[Listing],
               seen_at: datetime | str | None = None, *, update_listings: bool = True,
               quality_config=None) -> int:
        """Upsert listings and add one observation each for `run_id`.

        Each observation stores a snapshot (rent, rooms, m2, title, page) and is
        checked against the listing's earlier observations with the temporal
        data-quality rules (flatprice.quality). A flagged observation never
        overwrites the listing's mutable fields: the last trusted values stay.
        With `update_listings=False` existing listings only get `last_seen`
        updated (see `update_listing_fields`); new listings are always inserted.
        """
        from flatprice import quality

        cfg = quality.config_or_default(quality_config)
        trusted = {p.lower() for p in cfg.trusted_portals}
        seen = _iso(seen_at)
        cols = ["key", *LISTING_FIELDS, "first_seen", "last_seen"]
        mutable = [f for f in LISTING_FIELDS if f not in IMMUTABLE_FIELDS]
        insert = (
            f"INSERT INTO listings ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))}) "
            f"ON CONFLICT(key) DO UPDATE SET "
            "first_seen = MIN(listings.first_seen, excluded.first_seen)"
            ", last_seen = MAX(listings.last_seen, excluded.last_seen)"
        )
        upsert = insert + "".join(f", {f} = excluded.{f}" for f in mutable)
        obs = (
            "INSERT OR REPLACE INTO observations (run_id, listing_key, seen_at, price, price_net, "
            "rooms, living_space_m2, title, page, flag) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        )
        with self.conn:
            for l in listings:
                flag = None
                if l.portal.lower() not in trusted:
                    history = self.conn.execute(
                        "SELECT price, price_net, rooms, flag FROM observations "
                        "WHERE listing_key = ? AND run_id <> ? ORDER BY seen_at, run_id",
                        (l.key, run_id),
                    ).fetchall()
                    try:
                        flag = quality.record_flag([dict(r) for r in history], quality.snapshot(l), cfg)
                    except Exception as exc:  # noqa: BLE001 - a quality-rule bug must not lose the scrape
                        print(f"[store] data-quality check failed for {l.key} ({type(exc).__name__}: {exc}); "
                              "recorded unflagged", file=sys.stderr)
                values = [l.key, *(_to_db(f, getattr(l, f)) for f in LISTING_FIELDS), seen, seen]
                self.conn.execute(upsert if update_listings and flag is None else insert, values)
                self.conn.execute(obs, (run_id, l.key, seen, l.price, l.price_net, l.rooms,
                                        l.living_space_m2, l.title or "", l.page, flag))
        return len(listings)

    def update_listing_fields(self, run_id: int, listings: list[Listing]) -> int:
        """Write the mutable fields of `listings` whose observation in `run_id` is
        not flagged (used after a deferred `record(update_listings=False)`)."""
        mutable = [f for f in LISTING_FIELDS if f not in IMMUTABLE_FIELDS]
        sql = f"UPDATE listings SET {', '.join(f'{f} = ?' for f in mutable)} WHERE key = ?"
        n = 0
        with self.conn:
            for l in listings:
                row = self.conn.execute(
                    "SELECT flag FROM observations WHERE run_id = ? AND listing_key = ?", (run_id, l.key)
                ).fetchone()
                if row is None or row[0] is not None:
                    continue
                self.conn.execute(sql, [*(_to_db(f, getattr(l, f)) for f in mutable), l.key])
                n += 1
        return n

    def set_run_flag_counts(self, counts: dict[int, int]) -> None:
        with self.conn:
            self.conn.execute("UPDATE runs SET n_flagged = 0")
            self.conn.executemany("UPDATE runs SET n_flagged = ? WHERE id = ?",
                                  [(int(n), int(r)) for r, n in counts.items()])

    def load_frame(self, offer_type: Optional[str] = None) -> pd.DataFrame:
        """One row per listing with history-derived metrics.

        `offer_type` ("rent" / "buy") keeps only listings of that type.

        `active` (see `_active_keys`): found by the latest run of its search;
        delisted listings keep their row and history.

        Flagged observations (flatprice.quality) are ignored for current values:
        rent comes from the latest unflagged observation, rooms / m2 / title
        from the latest unflagged snapshot; `first_price`, `min_price`,
        `price_drop_pct`, `price_change_pct`, `price_history` and
        `days_on_market` use unflagged observations only.
        `price_change_pct` = (price - first_price) / first_price * 100, signed
        (negative = cheaper now); `price_drop_pct` is its decrease part (>= 0).
        `price_history` (see `price_history`): [[YYYY-MM-DD, price], ...] at
        every price change, plus the latest sighting.
        Extra columns: `price_observed` (latest raw rent, flagged or not),
        `data_flag` (flag of the latest observation), `n_flagged_obs`,
        `data_suspect` (latest observation flagged and no trusted rent or
        description to fall back on) and `data_corrected` ("history" when the
        flagged values were replaced by older trusted ones, "history_price" when
        only the rent could be: rooms / m2 then stay unverified and the row is
        data_suspect).
        """
        if offer_type is None:
            listings = pd.read_sql_query("SELECT * FROM listings", self.conn)
        else:
            listings = pd.read_sql_query("SELECT * FROM listings WHERE offer_type = ?", self.conn,
                                         params=(offer_type,))
        derived_cols = ["first_price", "min_price", "n_observations", "days_on_market",
                        "price_drop_pct", "price_change_pct", "price_history", "active", "price_observed", "data_flag", "n_flagged_obs",
                        "data_suspect", "data_corrected"]
        if listings.empty:
            return pd.DataFrame(columns=["key", *LISTING_FIELDS, "first_seen", "last_seen", *derived_cols])

        obs = pd.read_sql_query(
            "SELECT listing_key AS key, run_id, seen_at, price, price_net, rooms, living_space_m2, "
            "title, flag FROM observations ORDER BY listing_key, seen_at, run_id",
            self.conn,
        )
        obs["ok"] = obs["flag"].isna()
        g = obs.groupby("key", sort=False)
        last = g.tail(1).set_index("key")
        stats = pd.DataFrame({
            "n_observations": g.size(),
            "n_flagged_obs": (~obs["ok"]).groupby(obs["key"], sort=False).sum(),
            "data_flag": last["flag"],
            "price_observed": last["price"].fillna(last["price_net"]),
        })
        trusted = obs[obs["ok"]]
        tg = trusted.groupby("key", sort=False)
        last_t = tg.tail(1).set_index("key")
        priced = trusted[trusted["price"].notna()].groupby("key", sort=False)["price"]
        stats["first_price"] = priced.first()
        stats["min_price"] = priced.min()
        stats["_t_gross"] = last_t["price"]
        stats["_t_net"] = last_t["price_net"]
        stats["price_history"] = pd.Series(price_history(trusted), dtype=object)
        stats["_t_first"] = tg["seen_at"].first()
        stats["_t_last"] = last_t["seen_at"]
        snap = trusted[trusted["title"].notna()].groupby("key", sort=False).tail(1).set_index("key")
        for f in SNAPSHOT_FIELDS:
            stats[f"_s_{f}"] = snap[f]
        stats["_has_snap"] = stats.index.isin(snap.index)
        stats["_has_trusted"] = stats.index.isin(last_t.index)
        df = listings.merge(stats.rename_axis("key").reset_index(), on="key", how="left")
        df["n_observations"] = df["n_observations"].fillna(0).astype(int)
        df["n_flagged_obs"] = df["n_flagged_obs"].fillna(0).astype(int)
        df["data_flag"] = df["data_flag"].astype(object).where(df["data_flag"].notna(), None)
        has_trusted = df["_has_trusted"].fillna(False).astype(bool)
        has_snap = df["_has_snap"].fillna(False).astype(bool)
        latest_flagged = df["data_flag"].notna()

        # Current values = latest trusted observation / snapshot.
        df.loc[has_trusted, "price"] = df.loc[has_trusted, "_t_gross"]
        df.loc[has_trusted, "price_net"] = df.loc[has_trusted, "_t_net"]
        for f in SNAPSHOT_FIELDS:
            df.loc[has_snap, f] = df.loc[has_snap, f"_s_{f}"]
        # Without a trusted snapshot the listings row is trustworthy only if it was
        # written from an unflagged latest observation (pre-v3 history).
        descr_trusted = has_snap | ~latest_flagged
        df["data_suspect"] = (latest_flagged & ~(has_trusted & descr_trusted)).astype(bool)
        df["data_corrected"] = pd.Series(np.select(
            [latest_flagged & ~df["data_suspect"], latest_flagged & has_trusted],
            ["history", "history_price"], default=None), index=df.index, dtype=object)

        active_keys = self._active_keys()
        df["active"] = df["key"].isin(active_keys)

        for f in BOOL_FIELDS:
            df[f] = df[f].map(lambda v: None if pd.isna(v) else bool(v)).astype(object)
        df["is_furnished"] = df["is_furnished"].fillna(False).astype(bool)
        df["categories"] = df["categories"].map(lambda s: json.loads(s) if s else [])
        df["alt_ids"] = df["alt_ids"].map(lambda s: json.loads(s) if s else {})

        first = pd.to_datetime(df["_t_first"].where(has_trusted, df["first_seen"]), utc=True, format="ISO8601")
        last_seen = pd.to_datetime(df["_t_last"].where(has_trusted, df["last_seen"]), utc=True, format="ISO8601")
        df["days_on_market"] = (last_seen - first).dt.total_seconds() / 86400.0

        change = (df["price"] - df["first_price"]) / df["first_price"] * 100.0
        df["price_change_pct"] = change.astype(float)
        df["price_drop_pct"] = (-change).where(change < 0, 0.0).fillna(0.0).astype(float)
        df["price_history"] = df["price_history"].map(lambda h: h if isinstance(h, list) else [])
        return df.drop(columns=[c for c in df.columns if c.startswith("_")])

    def _active_keys(self) -> set[str]:
        """Keys still on the market, per search label.

        A label's listings come from its latest run where the search completed
        ('ok'), plus whatever later blocked / failed attempts still found. So a
        listing missing from a complete run is delisted at once, while a blocked
        search keeps its last complete snapshot, but only for STALE_AFTER_DAYS
        after the label's latest attempt: a portal that stays blocked does not
        keep stale listings forever. Runs that failed entirely (zero listings)
        are ignored, so an outage does not delist everything.
        """
        statuses = ",".join("?" * len(ACTIVE_STATUSES))
        rows = self.conn.execute(
            f"""
            WITH attempts AS (
                SELECT rs.search_label AS label, rs.run_id, rs.status, rs.n, r.started_at
                FROM run_searches rs JOIN runs r ON r.id = rs.run_id
                WHERE r.status IN ({statuses})
            ),
            last_attempt AS (
                SELECT label, MAX(julianday(started_at)) AS t FROM attempts GROUP BY label
            ),
            fresh AS (
                SELECT a.* FROM attempts a JOIN last_attempt la ON la.label = a.label
                WHERE la.t - julianday(a.started_at) <= ?
            ),
            last_ok AS (
                SELECT label, MAX(run_id) AS run_id FROM fresh WHERE status = 'ok' GROUP BY label
            ),
            counted AS (
                SELECT f.label, f.run_id FROM fresh f LEFT JOIN last_ok lo ON lo.label = f.label
                WHERE f.run_id = lo.run_id OR (f.n > 0 AND f.run_id > COALESCE(lo.run_id, 0))
            )
            SELECT o.listing_key FROM observations o
            JOIN listings l ON l.key = o.listing_key
            JOIN counted c ON c.label = l.search AND c.run_id = o.run_id
            """,
            (*ACTIVE_STATUSES, STALE_AFTER_DAYS),
        ).fetchall()
        keys = {r[0] for r in rows}
        # Anything seen in the latest ok/partial run is active too (covers
        # listings picked up by a different label than the one stored, and
        # labels without per-search records).
        latest = self.conn.execute(
            f"SELECT MAX(id) FROM runs WHERE status IN ({statuses})", ACTIVE_STATUSES
        ).fetchone()[0]
        if latest is None:
            # No real scrape yet (only seed imports): the latest seed is the
            # best available snapshot of what is on the market.
            latest = self.conn.execute(
                "SELECT MAX(id) FROM runs WHERE status = 'seed'"
            ).fetchone()[0]
        if latest is not None:
            keys |= {r[0] for r in self.conn.execute(
                "SELECT listing_key FROM observations WHERE run_id = ?", (latest,)
            )}
        return keys

    # -- maintenance ------------------------------------------------------- #

    def vacuum(self) -> None:
        self.conn.execute("VACUUM")

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- seeding ----------------------------------------------------------- #

    def import_csv(self, path: str | Path, portal: str = "homegate",
                   seen_at: datetime | str | None = None) -> int:
        """Seed a run (status "seed") from the old scrape_homegate.py CSV format.

        Rentals are imported as monthly rents (yearly/weekly converted to
        monthly). Rows with `offer_type` BUY (the `--buy` CSV, price in
        `buy_price`) become "buy" listings whose search label gets a "buy-"
        prefix, so they match the `buy-<place>` searches of config.yaml.
        Returns the new run id.
        """
        from flatprice.portals.homegate import FURNISHED_RE, INTERVAL_TO_MONTHLY

        def num(v):
            try:
                return float(v) if v not in (None, "") else None
            except ValueError:
                return None

        def boolean(v):
            if v in (None, ""):
                return None
            return str(v).strip().lower() in ("true", "1", "yes")

        listings: list[Listing] = []
        seen_ids: set[str] = set()
        with open(path, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                offer = (row.get("offer_type") or "RENT").upper()
                if offer not in ("RENT", "BUY"):
                    continue
                buy = offer == "BUY"
                interval = row.get("rent_interval") or ""
                if not buy and interval not in INTERVAL_TO_MONTHLY:
                    continue
                factor = 1.0 if buy else INTERVAL_TO_MONTHLY[interval]
                pid = str(row.get("id") or "").strip()
                if not pid or pid in seen_ids:
                    continue
                seen_ids.add(pid)
                cats = [c for c in (row.get("categories") or "").split("|") if c]
                if buy and not _is_flat(cats):
                    continue  # the old --buy scrape searched "immobile": houses too
                gross, net = num(row.get("rent_gross")), num(row.get("rent_net"))
                if buy:
                    gross, net = num(row.get("buy_price")), None
                label = row.get("search") or "seed"
                floor, year = num(row.get("floor")), num(row.get("year_built"))
                title = row.get("title") or ""
                listings.append(Listing(
                    portal=portal,
                    portal_id=pid,
                    url=row.get("url") or "",
                    search=f"buy-{label}" if buy and not label.startswith("buy-") else label,
                    offer_type="buy" if buy else "rent",
                    title=title,
                    street=row.get("street") or "",
                    postal_code=row.get("postal_code") or "",
                    locality=row.get("locality") or "",
                    latitude=num(row.get("latitude")),
                    longitude=num(row.get("longitude")),
                    price=round(gross * factor, 2) if gross is not None else None,
                    price_net=round(net * factor, 2) if net is not None else None,
                    rooms=num(row.get("rooms")),
                    living_space_m2=num(row.get("living_space_m2")),
                    floor=int(floor) if floor is not None else None,
                    year_built=int(year) if year is not None else None,
                    is_furnished=bool(boolean(row.get("is_furnished")))
                    or "FURNISHED_FLAT" in cats or bool(FURNISHED_RE.search(title)),
                    has_balcony=boolean(row.get("has_balcony")),
                    has_parking=boolean(row.get("has_parking")),
                    has_elevator=boolean(row.get("has_elevator")),
                    pets_allowed=boolean(row.get("pets_allowed")),
                    categories=cats,
                ))
        run_id = self.start_run(started_at=seen_at, status="seed")
        self.record(run_id, listings, seen_at=seen_at)
        self.finish_run(run_id, "seed", len(listings), [], finished_at=seen_at)
        return run_id
