"""Figures about the listings database itself, for the site's overview page.

Pure: takes `Store.load_frame()` (every listing, active or not) and
`Store.load_runs()`, returns plain dicts ready for JSON.
"""

from __future__ import annotations

import json

import pandas as pd

WEEKS = 12  # weekly new / gone counts kept for the flow table
PRICE_EPS_PCT = 0.05  # price moves smaller than this (rounding) don't count as a change
DAY = pd.Timedelta(days=1)


def _ts(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, utc=True, errors="coerce", format="ISO8601")


def _iso(ts) -> str | None:
    return None if pd.isna(ts) else ts.isoformat()


def _days(td: pd.Series) -> pd.Series:
    return td.dt.total_seconds() / 86400


def _median(s: pd.Series) -> float | None:
    s = s.dropna()
    return float(s.median()) if len(s) else None


def _share(mask: pd.Series, of: pd.Series) -> float | None:
    """Percent of the `of` rows where `mask` holds."""
    n = int(of.sum())
    return float((mask & of).sum() / n * 100) if n else None


def _portals(portal: str, alt_ids) -> set[str]:
    """Portals a (merged) listing was found on: its own plus the keys of alt_ids.

    `alt_ids` is a dict (as load_frame gives it) or its JSON text (raw table).
    """
    if isinstance(alt_ids, str):
        try:
            alt_ids = json.loads(alt_ids)
        except ValueError:
            alt_ids = None
    return {portal, *(alt_ids if isinstance(alt_ids, dict) else {})}


def _portal_counts(df: pd.DataFrame, active: pd.Series) -> tuple[list[dict], int]:
    """Ads (and ads online) per portal, busiest first; and how many are on 2+ portals."""
    on = [_portals(p, a) for p, a in zip(df["portal"], df["alt_ids"])]
    counts = [
        {"portal": p,
         "n": sum(p in s for s in on),
         "active": sum(p in s and a for s, a in zip(on, active))}
        for p in {p for s in on for p in s}
    ]
    counts.sort(key=lambda r: (-r["n"], r["portal"]))
    return counts, sum(len(s) > 1 for s in on)


def _weekly_flow(first: pd.Series, last: pd.Series, gone: pd.Series,
                 now: pd.Timestamp, start: pd.Timestamp) -> list[dict]:
    """New / gone ads per calendar week (from Monday), the last WEEKS weeks since `start`.

    The first tracked week counts every ad already online as new: it is flagged.
    """
    this_week = now.normalize() - now.weekday() * DAY
    out = []
    for i in range(WEEKS - 1, -1, -1):
        w0 = this_week - pd.Timedelta(weeks=i)
        w1 = w0 + pd.Timedelta(weeks=1)
        if w1 <= start:
            continue
        out.append({
            "week": w0.date().isoformat(),
            "new": int(first.between(w0, w1, inclusive="left").sum()),
            "gone": int((gone & last.between(w0, w1, inclusive="left")).sum()),
        })
    if out and pd.Timestamp(out[0]["week"], tz="UTC") <= start:
        out[0]["first"] = True
    return out


def offer_stats(df: pd.DataFrame, now: pd.Timestamp, start: pd.Timestamp) -> dict:
    """Database figures for the listings of one offer type.

    `start`: when tracking of this offer type began. Days online count only ads
    first seen after the first day of tracking and already gone, so ads online
    before we started (left-censored) or still online (right-censored) don't
    skew it. Price changes count only ads seen at least twice.
    """
    if df.empty:
        return {"n": 0}
    first, last = _ts(df["first_seen"]), _ts(df["last_seen"])
    active = df["active"].fillna(False).astype(bool)
    gone = ~active
    week_ago = now - 7 * DAY
    portals, multi = _portal_counts(df, active)
    nobs = df["n_observations"].fillna(0).astype(int)
    tracked = nobs >= 2
    chg = pd.to_numeric(df["price_change_pct"], errors="coerce")
    cut = chg < -PRICE_EPS_PCT
    fresh_gone = gone & (first > start + DAY)
    return {
        "n": len(df),
        "active": int(active.sum()),
        "gone": int(gone.sum()),
        "since": _iso(first.min()),
        "sightings": int(nobs.sum()),
        "multi_portal": multi,
        "portals": portals,
        "added_7d": int((first >= week_ago).sum()),
        "gone_7d": int((gone & (last >= week_ago)).sum()),
        "days_online_median": _median(_days(last - first)[fresh_gone]),
        "days_online_n": int(fresh_gone.sum()),
        "active_age_median": _median(_days(now - first)[active]),
        "tracked": int(tracked.sum()),
        "changed_share": _share(chg.abs() > PRICE_EPS_PCT, tracked),
        "cut_share": _share(cut, tracked),
        "cut_median_pct": _median(chg[cut & tracked]),
        "weeks": _weekly_flow(first, last, gone, now, start),
    }


def run_stats(runs: pd.DataFrame | None) -> dict:
    """Scrape runs: how many, when, how many finished cleanly, how long they take."""
    if runs is None or runs.empty:
        return {"n": 0}
    started, finished = _ts(runs["started_at"]), _ts(runs["finished_at"])
    status = runs["status"].fillna("")
    done = status.isin(["ok", "partial"])
    return {
        "n": len(runs),
        "ok": int((status == "ok").sum()),
        "partial": int((status == "partial").sum()),
        "failed": int((~done & (status != "running")).sum()),
        "first": _iso(started.min()),
        "last": _iso(started.max()),
        "minutes_median": _median(_days(finished - started)[done] * 24 * 60),
        "flagged_obs": int(pd.to_numeric(runs["n_flagged"], errors="coerce").fillna(0).sum()),
    }


def database_stats(frame: pd.DataFrame, runs: pd.DataFrame | None = None,
                   now: pd.Timestamp | str | None = None) -> dict:
    """{"runs": run_stats, "rent": offer_stats, "buy": offer_stats} (offer types present only).

    `now` defaults to the latest sighting, so the figures describe the data as of
    its last scrape rather than the time of the build.
    """
    out: dict = {"runs": run_stats(runs)}
    if frame.empty:
        return out
    now = pd.Timestamp(now) if now is not None else _ts(frame["last_seen"]).max()
    if now.tzinfo is None:
        now = now.tz_localize("UTC")
    for offer, df in frame.groupby("offer_type", sort=False):
        # Each offer type is tracked from its own first sighting (sales came later).
        out[str(offer)] = offer_stats(df.reset_index(drop=True), now, _ts(df["first_seen"]).min())
    return out


__all__ = ["database_stats", "offer_stats", "run_stats", "WEEKS"]
