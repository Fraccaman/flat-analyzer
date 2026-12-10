"""Cookies that let a browser past homegate's anti-bot checks (DataDome, Cloudflare).

A blank browser profile is challenged even from a clean residential IP, while
one that has passed before keeps passing, also from another IP. CI starts
blank, so `flatprice cookies` exports a passing profile's cookies into the
BROWSER_COOKIES secret and the browser seeds them at start
(flatprice.browser.open_browser).
"""

from __future__ import annotations

import json
import sys
from typing import Iterable, Optional

COOKIE_DOMAINS = ("homegate.ch",)
FIELDS = ("name", "value", "domain", "path", "expires", "httpOnly", "secure", "sameSite")


def _in_domains(domain: str, domains: Iterable[str]) -> bool:
    d = domain.lstrip(".")
    return any(d == x or d.endswith("." + x) for x in domains)


def export_cookies(context, domains: Iterable[str] = COOKIE_DOMAINS) -> list[dict]:
    """The context's cookies of `domains` (and their subdomains), in add_cookies form."""
    domains = tuple(domains)
    return [{k: c[k] for k in FIELDS if k in c} for c in context.cookies() if _in_domains(c["domain"], domains)]


def seed_cookies(context, raw: Optional[str]) -> int:
    """Add the cookies of the JSON list `raw` that the context does not have yet: the
    profile's own, refreshed on every successful visit, win. Returns how many were added."""
    if not raw:
        return 0
    try:
        cookies = json.loads(raw)
    except ValueError:
        print("[cookies] BROWSER_COOKIES is not valid JSON; ignored", file=sys.stderr)
        return 0
    have = {(c["name"], c["domain"]) for c in context.cookies()}
    new = [{k: c[k] for k in FIELDS if k in c} for c in cookies
           if isinstance(c, dict) and (c.get("name"), c.get("domain")) not in have]
    if new:
        context.add_cookies(new)
        print(f"[cookies] seeded {len(new)} cookies from BROWSER_COOKIES", file=sys.stderr)
    return len(new)
