"""Command-line entry point: `flatprice <command>`."""

from __future__ import annotations

import argparse
import errno
import functools
import http.server
import socketserver
import sys
from pathlib import Path

from flatprice.config import Config, load_config


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _select_searches(cfg: Config, args) -> Config:
    """Restrict cfg.searches to `--portal` / `--search` (repeatable) / `--offer` if given."""
    portals = {p.lower() for p in (getattr(args, "portal", None) or [])}
    labels = set(getattr(args, "search", None) or [])
    offer = getattr(args, "offer", None)
    if not portals and not labels and not offer:
        return cfg
    chosen = [s for s in cfg.searches
              if (not portals or s.portal.lower() in portals) and (not labels or s.label in labels)
              and (not offer or s.offer_type == offer)]
    if not chosen:
        raise SystemExit("no configured search matches --portal/--search/--offer")
    return cfg.model_copy(update={"searches": chosen})


def cmd_scrape(cfg: Config, args) -> int:
    from flatprice.scrape import run_scrape

    cfg = _select_searches(cfg, args)
    summary = run_scrape(cfg)
    _log(f"run {summary['run_id']}: {summary['status']}, {summary['n_listings']} listings")
    for s in summary.get("searches", []):
        _log(f"  {s}")
    q = summary.get("quality") or {}
    if q:
        _log(f"  data quality: {q['flagged']}/{q['n']} flagged ({q['share'] * 100:.1f}%)"
             + (" -> POISONED run, listing fields not updated" if q.get("poisoned") else ""))
    if summary["status"] == "failed":
        return 1
    return 2 if q.get("poisoned") else 0


def cmd_quality(cfg: Config, args) -> int:
    """Recompute the data-quality flags and print a report."""
    from flatprice import quality
    from flatprice.dedup import to_bool
    from flatprice.dedup import dedupe
    from flatprice.store import Store

    store = Store(cfg.db_path)
    try:
        report = quality.apply(store, cfg.quality)
        frame = store.load_frame()
    finally:
        store.close()
    counts = None
    if not frame.empty:
        active = frame[frame["active"].map(to_bool)] if not args.all else frame
        counts = quality.frame_counts(dedupe(active))
    print(quality.format_report(report, counts, cfg.quality))
    if args.show:
        flagged = frame[frame["data_flag"].notna()] if not frame.empty else frame
        cols = ["key", "price_observed", "price", "rooms", "living_space_m2", "data_flag",
                "data_suspect", "data_corrected"]
        with __import__("pandas").option_context("display.width", 200, "display.max_rows", 500):
            print(flagged[cols].to_string(index=False))
    return 0


def cmd_seed(cfg: Config, args) -> int:
    from flatprice.store import Store

    store = Store(cfg.db_path)
    run_id = store.import_csv(args.csv)
    store.close()
    _log(f"seeded run {run_id} from {args.csv}")
    return 0


def _load(cfg: Config, with_runs: bool = False):
    """Every listing (store.load_frame()); with `with_runs`, (frame, runs table)."""
    from flatprice.store import Store

    store = Store(cfg.db_path)
    try:
        frame = store.load_frame()
        runs = store.load_runs() if with_runs else None
    finally:
        store.close()
    if frame.empty:
        raise SystemExit("No listings in database. Run `flatprice scrape` or `flatprice seed` first.")
    return (frame, runs) if with_runs else frame


def _analyze(cfg: Config, include_inactive: bool = False, offer_type: str = "rent", frame=None):
    from flatprice.analysis.pipeline import analyze

    frame = _load(cfg) if frame is None else frame
    return analyze(frame, cfg, active_only=not include_inactive, offer_type=offer_type)


def _top_table(df, n: int):
    """The best-scored listings as `flatprice analyze` prints them."""
    top = df.sort_values("score", ascending=False, na_position="last", kind="mergesort").head(n)
    whole = lambda c: top[c].map(lambda v: "-" if v != v else f"{v:.0f}")  # noqa: E731 (NaN != NaN)
    out = top.assign(
        z=top["deal_z"].round(2), cheaper_than=whole("cheaper_than") + "%",
        price_range=whole("price_lo") + "-" + whole("price_hi"),
        checks=top["checks"].map(lambda c: ",".join(c) or "-"),
        **{c: top[c].round(1) for c in ("deal_pct", "tax_delta_month", "gross_yield_pct") if c in top},
    )
    cols = ["score", "verdict", "z", "cheaper_than", "price", "fair_price", "price_range", "deal_pct", "rooms",
            "living_space_m2", "est_rent_month", "gross_yield_pct", "tax_delta_month", "listing_kind",
            "municipality", "checks", "url"]
    return out[[c for c in cols if c in out]]


def cmd_analyze(cfg: Config, args) -> int:
    df, info = _analyze(cfg, args.all, "buy" if args.buy else "rent")
    print(_top_table(df, args.top).to_string(index=False))
    if args.csv:
        df.to_csv(args.csv, index=False)
        _log(f"wrote {args.csv}")
    return 0


def cmd_build(cfg: Config, args) -> int:
    """Build data.json (rentals) and data_buy.json (flats for sale).

    An offer type without usable listings gets no data file (a stale one is
    removed); the build fails only if neither has any.
    """
    from flatprice.analysis.database import database_stats
    from flatprice.offers import OFFER_TYPES, profile
    from flatprice.site.build import build_site
    from flatprice.site.flat_pages import clear_flat_pages

    frame, runs = _load(cfg, with_runs=True)
    db = database_stats(frame, runs)
    results = {}
    for offer in OFFER_TYPES:
        try:
            results[offer] = _analyze(cfg, args.all, offer, frame)
        except ValueError as exc:
            _log(f"{offer}: skipped ({exc})")
    if not results:
        raise SystemExit("No usable listings to build the site from.")
    modes = list(results)
    for offer in OFFER_TYPES:
        if offer not in results:
            (Path(cfg.dist_dir) / profile(offer).data_file).unlink(missing_ok=True)
            clear_flat_pages(cfg.dist_dir, offer)
    for offer, (df, info) in results.items():
        # Figures about the database itself (overview page): this offer type's, plus the runs.
        database = {**db.get(offer, {}), "runs": db["runs"]}
        info["stats"] = {**(info.get("stats") or {}), "database": database}
        out = build_site(df, info, cfg, cfg.dist_dir, offer_type=offer, modes=modes)
        _log(f"site built in {out} ({offer}: {len(df)} listings)")
    return 0


def cmd_run(cfg: Config, args) -> int:
    rc = cmd_scrape(cfg, args)
    if rc != 0:
        _log("scrape failed; not rebuilding site")
        return rc
    rc = cmd_build(cfg, args)
    from flatprice.store import Store

    store = Store(cfg.db_path)
    store.vacuum()
    store.close()
    return rc


def cmd_cookies(cfg: Config, args) -> int:
    """Print the browser profile's homegate cookies (DataDome, Cloudflare) as JSON,
    the value of the BROWSER_COOKIES secret that lets CI's blank browser past the
    anti-bot check."""
    import json

    from flatprice.browser import profile_cookies

    url = "https://www.homegate.ch/affittare/appartamento/luogo-lugano/lista-annunci" if args.refresh else None
    scrape_cfg = cfg.scrape.model_copy(update={"profile_dir": args.profile}) if args.profile else cfg.scrape
    cookies = profile_cookies(scrape_cfg, refresh_url=url)
    names = {c["name"] for c in cookies}
    if "datadome" not in names:
        _log("warning: no datadome cookie in the profile; run with --refresh first")
    _log(f"{len(cookies)} cookies: {', '.join(sorted(names))}")
    print(json.dumps(cookies))
    return 0 if cookies else 1


def cmd_serve(cfg: Config, args) -> int:
    directory = Path(cfg.dist_dir).resolve()
    if not (directory / "index.html").exists():
        raise SystemExit(f"{directory}/index.html missing. Run `flatprice build` first.")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(directory))

    class Server(socketserver.TCPServer):
        allow_reuse_address = True  # restart right after Ctrl+C (socket in TIME_WAIT)

    try:
        httpd = Server(("127.0.0.1", args.port), handler)
    except OSError as exc:
        if exc.errno in (errno.EADDRINUSE, errno.EACCES):
            raise SystemExit(f"port {args.port} is in use (another `flatprice serve`?). "
                             f"Stop it or pick another port: `just serve {args.port + 1}`.") from None
        raise
    with httpd:
        _log(f"serving {directory} at http://127.0.0.1:{args.port}/ (Ctrl+C to stop)")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="flatprice", description=__doc__)
    parser.add_argument("--config", default="config.yaml")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_selectors(p):
        p.add_argument("--offer", choices=["rent", "buy"],
                       help="only run searches for rentals or for flats for sale")
        p.add_argument("--portal", action="append", metavar="NAME",
                       help="only run searches of this portal (repeatable)")
        p.add_argument("--search", action="append", metavar="LABEL",
                       help="only run the search with this label (repeatable)")

    p = sub.add_parser("scrape", help="scrape the configured searches into the database")
    add_selectors(p)
    p = sub.add_parser("seed", help="import an old homegate CSV as a seed run")
    p.add_argument("csv")
    p = sub.add_parser("analyze", help="score listings and print the top ones")
    p.add_argument("--top", type=int, default=25)
    p.add_argument("--csv", help="write the full scored table to this CSV")
    p.add_argument("--all", action="store_true", help="include delisted flats")
    p.add_argument("--buy", action="store_true", help="flats for sale instead of rentals")
    p = sub.add_parser("build", help="analyze and build the static site")
    p.add_argument("--all", action="store_true", help="include delisted flats")
    p = sub.add_parser("run", help="scrape + build (daily job)")
    p.add_argument("--all", action="store_true", help="include delisted flats")
    add_selectors(p)
    p = sub.add_parser("quality", help="recompute data-quality flags (perturbed portal data) and report")
    p.add_argument("--all", action="store_true", help="count delisted flats too")
    p.add_argument("--show", action="store_true", help="list listings whose latest data is flagged")
    p = sub.add_parser("cookies", help="print the browser profile's homegate cookies as JSON (BROWSER_COOKIES secret)")
    p.add_argument("--refresh", action="store_true",
                   help="first open homegate in a visible Chrome, through PROXY_URL if set "
                        "(solve a captcha there if one shows)")
    p.add_argument("--profile", metavar="DIR",
                   help="browser profile to use instead of scrape.profile_dir (e.g. a fresh one)")
    p = sub.add_parser("serve", help="serve the built site locally")
    p.add_argument("--port", type=int, default=8000)

    args = parser.parse_args(argv)
    cfg = load_config(args.config)
    handlers = {
        "scrape": cmd_scrape, "seed": cmd_seed, "analyze": cmd_analyze,
        "build": cmd_build, "run": cmd_run, "serve": cmd_serve, "quality": cmd_quality,
        "cookies": cmd_cookies,
    }
    sys.exit(handlers[args.command](cfg, args))


if __name__ == "__main__":
    main()
