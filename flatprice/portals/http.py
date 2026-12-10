"""Polite HTTP client shared by the plain-HTTP portals (flatfox, tutti).

Browser User-Agent, random pacing between requests, retry with exponential
backoff on transport errors, 429 (honouring Retry-After) and 5xx, and
anti-bot detection: a 403 or an HTML challenge page raises BlockedError after
saving the body to data/debug/.
"""

from __future__ import annotations

import random
import re
import sys
import time
from pathlib import Path
from typing import Callable, Optional, TypeVar

from flatprice.portals.base import BlockedError, ScrapeError

DEBUG_DIR = Path("data/debug")
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
BLOCK_RE = re.compile(r"captcha|datadome|cf-chl|challenge-platform|just a moment|access denied", re.I)
MAX_RETRY_AFTER_S = 120.0

T = TypeVar("T")


class Retry(Exception):
    """Raised by a `parse` callback: the response is not usable yet, try again."""


def save_debug_body(body: str, name: str, directory: Path | str = DEBUG_DIR) -> Optional[Path]:
    """Write a response body to data/debug/ (never raises)."""
    try:
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in name)
        path = directory / f"{time.strftime('%Y%m%d-%H%M%S')}-{safe}.html"
        path.write_text(body, encoding="utf-8")
        print(f"[debug] saved {path}", file=sys.stderr)
        return path
    except Exception as exc:  # noqa: BLE001
        print(f"[debug] save failed: {exc}", file=sys.stderr)
        return None


def _seconds(v) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


class PoliteClient:
    """`request()` returns `parse(response)` for a 200 response, retrying the
    request when `parse` raises Retry."""

    def __init__(self, base_url: str, headers: dict, label: str,
                 delay: tuple[float, float] = (0.5, 1.5), retries: int = 4,
                 backoff_s: float = 5.0, timeout_s: float = 30.0,
                 proxy: Optional[str] = None, debug_dir: Path | str = DEBUG_DIR):
        import httpx

        self.label = label
        self.delay = delay
        self.retries = retries
        self.backoff_s = backoff_s
        self.debug_dir = debug_dir
        self._last = 0.0
        self.n_requests = 0
        self.n_bytes = 0
        self.client = httpx.Client(base_url=base_url, headers={"User-Agent": USER_AGENT, **headers},
                                   timeout=timeout_s, proxy=proxy, follow_redirects=True)

    def _pause(self) -> None:
        wait = random.uniform(*self.delay) - (time.monotonic() - self._last)
        if wait > 0 and self._last:
            time.sleep(wait)
        self._last = time.monotonic()

    def save_debug(self, body: str, what: str) -> None:
        save_debug_body(body, f"{self.label}-{what}", self.debug_dir)

    def request(self, method: str, path: str, parse: Callable[[object], T],
                fresh_headers: Optional[Callable[[], dict]] = None, **kwargs) -> T:
        """`fresh_headers()` is called for every attempt (per-request tokens)."""
        import httpx

        last = ""
        for attempt in range(self.retries + 1):
            self._pause()
            self.n_requests += 1
            retry_after = None
            if fresh_headers is not None:
                kwargs["headers"] = fresh_headers()
            try:
                r = self.client.request(method, path, **kwargs)
            except httpx.HTTPError as exc:
                last = f"{type(exc).__name__}: {exc}"
            else:
                self.n_bytes += len(getattr(r, "content", b"") or b"")
                ctype = r.headers.get("content-type", "")
                if r.status_code == 403 or ("html" in ctype and BLOCK_RE.search(r.text[:20000])):
                    self.save_debug(r.text, "blocked")
                    raise BlockedError(f"{self.label} blocked (HTTP {r.status_code}) at {path}")
                if r.status_code == 429 or r.status_code >= 500:
                    last = f"HTTP {r.status_code}"
                    retry_after = _seconds(r.headers.get("retry-after"))
                elif r.status_code != 200:
                    raise ScrapeError(f"{self.label} HTTP {r.status_code} at {path}")
                else:
                    try:
                        return parse(r)
                    except Retry as exc:
                        last = str(exc)
            if attempt < self.retries:
                pause = min(retry_after, MAX_RETRY_AFTER_S) if retry_after else self.backoff_s * 2 ** attempt
                print(f"[{self.label}] {last}, retry {attempt + 1}/{self.retries} in {pause:.0f}s",
                      file=sys.stderr)
                time.sleep(pause)
        raise ScrapeError(f"{self.label} request failed after {self.retries + 1} attempts: {last}")

    def json(self, r) -> object:
        """`parse` helper: the response's JSON body (non-JSON raises ScrapeError)."""
        try:
            return r.json()
        except ValueError as exc:
            self.save_debug(r.text, "badjson")
            raise ScrapeError(f"{self.label} returned non-JSON") from exc

    def close(self) -> None:
        self.client.close()
