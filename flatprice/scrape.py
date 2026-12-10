"""Scrape orchestration: all configured searches -> one store run."""

from __future__ import annotations

import sys
import traceback
from contextlib import ExitStack
from typing import Callable, Optional

from flatprice.config import Config
from flatprice.models import Listing
from flatprice.portals.base import BlockedError, ScrapeError
from flatprice.portals.registry import get_portal
from flatprice.store import Store


def _log(msg: str) -> None:
    print(f"[scrape] {msg}", file=sys.stderr, flush=True)


class _LazyBrowser:
    """Opens the shared browser on first use only, so HTTP-only runs never launch Chrome.

    A launch failure is remembered: every later browser search fails with it.
    """

    def __init__(self, open_browser: Callable, cfg, stack: ExitStack):
        self._open, self._cfg, self._stack = open_browser, cfg, stack
        self._page = None
        self._error: Optional[str] = None

    def page(self):
        if self._error:
            raise ScrapeError(f"browser unavailable: {self._error}")
        if self._page is None:
            try:
                self._page = self._stack.enter_context(self._open(self._cfg))
            except Exception as exc:
                self._error = f"{type(exc).__name__}: {exc}"
                _log(f"browser failure: {self._error}")
                traceback.print_exc(file=sys.stderr)
                raise ScrapeError(f"browser unavailable: {self._error}") from exc
        return self._page


def run_scrape(config: Config, open_browser: Optional[Callable] = None) -> dict:
    """Run every search in `config` and persist the results.

    `open_browser` is injectable for tests (defaults to flatprice.browser.open_browser).
    The browser is only opened if a search's portal has `needs_browser = True`.
    Returns {run_id, status, n_listings, traffic_mb, searches: [{label, portal, status, n, error, mb}]}.
    status: "ok" (all searches ok), "partial" (some failed), "failed" (zero listings).

    After `scrape.max_blocked_searches` blocked searches in a row on one portal,
    its remaining searches are skipped and recorded as blocked (they would be
    blocked too, each retry costing paid proxy traffic). `mb` / `traffic_mb`:
    browser traffic (flatprice.browser.NetMeter); None for HTTP-only portals.
    """
    if open_browser is None:
        from flatprice.browser import open_browser

    store = Store(config.db_path)
    run_id = store.start_run()
    searches: list[dict] = []
    errors: list[dict] = []
    seen: set[str] = set()
    recorded: list[Listing] = []
    total = 0
    status = "failed"
    health: dict = {}
    blocked_streak: dict[str, int] = {}  # portal -> blocked searches in a row
    max_blocked = config.scrape.max_blocked_searches
    try:
        with ExitStack() as stack:
            browser = _LazyBrowser(open_browser, config.scrape, stack)
            for spec in config.searches:
                entry = {"label": spec.label, "portal": spec.portal,
                         "status": "ok", "n": 0, "error": None, "mb": None}
                streak = blocked_streak.get(spec.portal, 0)
                if max_blocked and streak >= max_blocked:
                    entry.update(status="blocked",
                                 error=f"skipped: {spec.portal} blocked the previous {streak} searches of this run")
                    _log(f"{spec.label}: {entry['error']}")
                    errors.append({"search": spec.label, "error": entry["error"]})
                    store.record_search(run_id, spec.label, entry["status"], 0, entry["error"])
                    searches.append(entry)
                    continue
                batch: list[Listing] = []
                page = None
                net_before = 0
                try:
                    portal = get_portal(spec.portal)
                    page = browser.page() if getattr(portal, "needs_browser", True) else None
                    net_before = _net_bytes(page)
                    for listing in portal.scrape(page, spec, config.scrape):
                        if listing.key in seen:
                            continue  # first search label wins
                        seen.add(listing.key)
                        batch.append(listing)
                except BlockedError as exc:
                    entry.update(status="blocked", error=str(exc))
                except ScrapeError as exc:
                    entry.update(status="error", error=str(exc))
                except Exception as exc:  # noqa: BLE001 - one search must not abort the rest
                    entry.update(status="error", error=f"{type(exc).__name__}: {exc}")
                    traceback.print_exc(file=sys.stderr)
                # Keep whatever was scraped before a mid-search failure.
                # Listing fields are only written once the whole run passed the
                # data-quality check (see below); observations are stored now.
                if batch:
                    store.record(run_id, batch, update_listings=False, quality_config=config.quality)
                    recorded.extend(batch)
                entry["n"] = len(batch)
                if page is not None and hasattr(page, "flatprice_net"):
                    entry["mb"] = round((_net_bytes(page) - net_before) / 1e6, 2)
                if entry["status"] == "blocked":
                    blocked_streak[spec.portal] = streak + 1
                elif entry["status"] == "ok":
                    blocked_streak[spec.portal] = 0
                total += len(batch)
                if entry["error"]:
                    _log(f"{spec.label}: {entry['status']} after {len(batch)} listings: {entry['error']}")
                    errors.append({"search": spec.label, "error": entry["error"]})
                else:
                    _log(f"{spec.label}: {len(batch)} listings" + (f", {entry['mb']} MB" if entry["mb"] is not None else ""))
                store.record_search(run_id, spec.label, entry["status"], entry["n"], entry["error"])
                searches.append(entry)

        if total == 0:
            status = "failed"
        elif errors or len(searches) < len(config.searches):
            status = "partial"
        else:
            status = "ok"
    finally:
        store.finish_run(run_id, status, total, errors)
        try:
            health = _quality_step(store, run_id, recorded, config)
        finally:
            store.close()

    _write_browser_health(config, searches)
    metered = [e["mb"] for e in searches if e.get("mb") is not None]
    traffic = round(sum(metered), 2) if metered else None
    _log(f"run {run_id}: {status}, {total} listings" + (f", browser traffic {traffic} MB" if traffic is not None else ""))
    return {"run_id": run_id, "status": status, "n_listings": total, "traffic_mb": traffic,
            "searches": searches, "quality": health}


BROWSER_HEALTH = "browser-health"  # next to the database; read by the CI workflow


def _write_browser_health(config: Config, searches: list[dict]) -> None:
    """Write "ok" / "blocked" for the browser searches of this run (nothing if none
    ran). CI keeps the browser profile only after "ok": a blocked browser's
    DataDome cookie is burned and would override a fresh BROWSER_COOKIES."""
    from pathlib import Path

    browser = [e for e in searches if getattr(get_portal(e["portal"]), "needs_browser", True)]
    if not browser:
        return
    status = "blocked" if any(e["status"] == "blocked" for e in browser) else "ok"
    path = Path(config.db_path).parent / BROWSER_HEALTH
    try:
        path.write_text(status + "\n", encoding="utf-8")
    except OSError as exc:
        _log(f"could not write {path}: {exc}")


def _net_bytes(page) -> int:
    meter = getattr(page, "flatprice_net", None)
    return meter.bytes if meter is not None else 0


def _quality_step(store: Store, run_id: int, recorded: list[Listing], config: Config) -> dict:
    """Recompute data-quality flags; update listing fields unless the run is poisoned."""
    from flatprice import quality

    if not recorded:
        return {}
    report = quality.apply(store, config.quality)
    health = quality.run_health(report, run_id, config.quality)
    if health["flagged"]:
        _log(f"WARNING run {run_id}: {health['flagged']}/{health['n']} observations flagged as "
             f"perturbed data ({health['share'] * 100:.1f}%; {report['by_reason']})")
    if health["poisoned"]:
        _log(f"WARNING run {run_id} looks poisoned (> {config.quality.max_flagged_share * 100:.0f}% "
             f"flagged): observations kept, listing fields NOT updated")
        health["updated"] = 0
    else:
        health["updated"] = store.update_listing_fields(run_id, recorded)
    return health
