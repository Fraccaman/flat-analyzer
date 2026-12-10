"""Playwright browser setup shared by all portal adapters.

Portals such as Homegate sit behind DataDome, which blocks headless browsers.
We therefore launch a real, headful Chrome (falling back to the bundled
Chromium) with the most obvious automation fingerprint disabled, a persistent
profile, the proxy of flatprice.proxy, the cookies of flatprice.cookies, and
bandwidth savings for a proxy billed per GB (`save_bandwidth`).
"""

from __future__ import annotations

import os
import random
import sys
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Iterator, Optional

from flatprice.config import ScrapeConfig
from flatprice.cookies import export_cookies, seed_cookies
from flatprice.proxy import browser_proxy

DEBUG_DIR = Path("data/debug")
LAUNCH_ARGS = ["--disable-blink-features=AutomationControlled"]
# Bandwidth (ScrapeConfig.block_resources): no images. A Chrome setting rather
# than request interception, which would turn off the HTTP cache.
NO_IMAGES_ARG = "--blink-settings=imagesEnabled=false"
CONTEXT_KWARGS = {"locale": "it-CH", "timezone_id": "Europe/Zurich",
                  "viewport": {"width": 1366, "height": 900}}


class NetMeter:
    """Traffic of the browser's page loads: request + response, headers + body as sent
    on the wire (compressed). A proxy bills about this plus TLS overhead."""

    def __init__(self) -> None:
        self.bytes = 0
        self.requests = 0

    def on_finished(self, request) -> None:
        try:
            s = request.sizes()
        except Exception:  # noqa: BLE001 - never break a scrape for a statistic
            return
        self.bytes += sum(max(0, int(s.get(k) or 0)) for k in
                          ("requestHeadersSize", "requestBodySize", "responseHeadersSize", "responseBodySize"))
        self.requests += 1


def launch_args(cfg: ScrapeConfig) -> list[str]:
    args = list(LAUNCH_ARGS)
    if cfg.block_resources:
        args.append(NO_IMAGES_ARG)
    if cfg.disk_cache_mb:
        args.append(f"--disk-cache-size={int(cfg.disk_cache_mb) * 1024 * 1024}")
    return args


def save_bandwidth(page, cfg: ScrapeConfig) -> NetMeter:
    """Block `cfg.blocked_url_patterns` (CDP Network.setBlockedURLs keeps the HTTP
    cache, unlike Playwright's page.route) and meter the page's traffic.
    The meter is also stored as ``page.flatprice_net``."""
    meter = NetMeter()
    page.on("requestfinished", meter.on_finished)
    if cfg.block_resources and cfg.blocked_url_patterns:
        try:
            cdp = page.context.new_cdp_session(page)
            cdp.send("Network.enable")
            cdp.send("Network.setBlockedURLs", {"urls": list(cfg.blocked_url_patterns)})
        except Exception as exc:  # noqa: BLE001 - e.g. not Chromium: just no URL blocking
            print(f"[browser] URL blocking unavailable ({type(exc).__name__}: {exc})", file=sys.stderr)
    page.flatprice_net = meter
    return meter


def _launch(p, cfg: ScrapeConfig, *, headless: bool, proxy: Optional[dict] = None):
    """(context, close): the persistent profile `cfg.profile_dir` (a returning visitor
    with cookies and cache: DataDome challenges fresh browsers far more), else a
    throwaway context. System Chrome first, the bundled Chromium as fallback."""
    kwargs: dict = {"headless": headless, "args": launch_args(cfg)}
    if proxy:
        kwargs["proxy"] = proxy

    def chrome_first(launch, **kw):
        try:
            return launch(channel="chrome", **kw)
        except Exception as exc:  # noqa: BLE001 - no system Chrome installed
            print(f"[browser] system Chrome unavailable ({exc.__class__.__name__}); "
                  "falling back to bundled Chromium", file=sys.stderr)
            return launch(**kw)

    if cfg.profile_dir:
        Path(cfg.profile_dir).mkdir(parents=True, exist_ok=True)
        context = chrome_first(p.chromium.launch_persistent_context, user_data_dir=cfg.profile_dir,
                               **kwargs, **CONTEXT_KWARGS)
        return context, context.close
    browser = chrome_first(p.chromium.launch, **kwargs)
    return browser.new_context(**CONTEXT_KWARGS), browser.close


def _first_page(context):
    return context.pages[0] if context.pages else context.new_page()


@contextmanager
def open_browser(cfg: ScrapeConfig) -> Iterator["object"]:
    """Yield a Playwright `Page` in an it-CH browser context: through PROXY_URL if set
    (flatprice.proxy), seeded with BROWSER_COOKIES (flatprice.cookies), with the
    bandwidth savings and traffic meter of `save_bandwidth`."""
    from playwright.sync_api import sync_playwright

    with ExitStack() as stack:
        p = stack.enter_context(sync_playwright())
        context, close = _launch(p, cfg, headless=cfg.headless, proxy=browser_proxy(stack))
        stack.callback(close)  # closed before the proxy forwarder and Playwright
        seed_cookies(context, os.environ.get("BROWSER_COOKIES"))
        page = _first_page(context)
        save_bandwidth(page, cfg)
        yield page


def profile_cookies(cfg: ScrapeConfig, refresh_url: Optional[str] = None, wait_s: float = 600) -> list[dict]:
    """Cookies of the profile `cfg.profile_dir` (flatprice.cookies.COOKIE_DOMAINS).

    With `refresh_url`, first open it in a visible Chrome and wait up to `wait_s` for
    homegate's results: if a captcha shows, solve it in the window. That browser is
    a plain one (images on: the captcha needs them, and a browser without images
    looks like a bot) and goes through PROXY_URL if set, so the cookies come from
    the same kind of IP the scrapes use (not, e.g., a shared iCloud Relay / WARP IP)."""
    from playwright.sync_api import sync_playwright

    if refresh_url:
        cfg = cfg.model_copy(update={"block_resources": False})
    with ExitStack() as stack, sync_playwright() as p:
        context, close = _launch(p, cfg, headless=not refresh_url, proxy=browser_proxy(stack) if refresh_url else None)
        try:
            if refresh_url:
                page = _first_page(context)
                page.goto(refresh_url, wait_until="domcontentloaded", timeout=90_000)
                print(f"[browser] waiting up to {wait_s / 60:.0f} min for the results: if a captcha shows, "
                      "solve it in the window and leave the window open", file=sys.stderr)
                try:
                    page.wait_for_function("() => window.__INITIAL_STATE__ !== undefined", timeout=wait_s * 1000)
                except Exception:
                    save_debug(page, "cookies-refresh-failed")  # what homegate showed: captcha or hard block
                    raise
            return export_cookies(context)
        finally:
            close()


def human_pause(cfg: ScrapeConfig, sleep=time.sleep) -> float:
    """Sleep between page loads: usual jitter, sometimes a longer 'reading' pause."""
    wait = random.uniform(*cfg.delay_seconds)
    if random.random() < cfg.long_pause_chance:
        wait += random.uniform(*cfg.long_pause_seconds)
    sleep(wait)
    return wait


def browse_a_bit(page) -> None:
    """Scroll down the results like a reader would. Never raises."""
    try:
        for _ in range(random.randint(2, 5)):
            page.mouse.wheel(0, random.randint(300, 900))
            page.wait_for_timeout(random.randint(250, 900))
    except Exception:
        pass


def save_debug(page, name: str, directory: Path | str = DEBUG_DIR) -> Optional[Path]:
    """Save a screenshot and the HTML of `page` for post-mortem debugging.

    Never raises: debugging must not mask the original error.
    Returns the base path (without extension) or None if saving failed.
    """
    try:
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in name)
        base = directory / f"{time.strftime('%Y%m%d-%H%M%S')}-{safe}"
        try:
            page.screenshot(path=str(base.with_suffix(".png")), full_page=True)
        except Exception as exc:
            print(f"[debug] screenshot failed: {exc}", file=sys.stderr)
        try:
            base.with_suffix(".html").write_text(page.content(), encoding="utf-8")
        except Exception as exc:
            print(f"[debug] html dump failed: {exc}", file=sys.stderr)
        print(f"[debug] saved {base}.{{png,html}}", file=sys.stderr)
        return base
    except Exception as exc:
        print(f"[debug] save_debug failed: {exc}", file=sys.stderr)
        return None
