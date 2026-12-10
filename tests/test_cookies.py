"""flatprice.cookies: export / seed the anti-bot cookies of a browser profile."""

import json

from flatprice.cookies import export_cookies, seed_cookies


class Ctx:
    def __init__(self, cookies):
        self._c = list(cookies)

    def cookies(self):
        return list(self._c)

    def add_cookies(self, new):
        self._c.extend(new)


def _c(name, domain, value="v", **kw):
    return {"name": name, "domain": domain, "value": value, "path": "/", "expires": -1,
            "httpOnly": False, "secure": True, "sameSite": "None", **kw}


def test_export_only_homegate_domains():
    ctx = Ctx([_c("datadome", ".homegate.ch"), _c("_dd_s", "www.homegate.ch"), _c("x", "example.com"),
               _c("y", "nothomegate.ch")])
    assert [c["name"] for c in export_cookies(ctx)] == ["datadome", "_dd_s"]


def test_seed_adds_missing_only_and_ignores_junk():
    ctx = Ctx([_c("datadome", ".homegate.ch", "fresh")])
    raw = json.dumps([_c("datadome", ".homegate.ch", "old"), _c("cf_clearance", ".homegate.ch"), "junk"])
    assert seed_cookies(ctx, raw) == 1
    by = {c["name"]: c["value"] for c in ctx.cookies()}
    assert by == {"datadome": "fresh", "cf_clearance": "v"}  # the profile's own cookie wins
    assert seed_cookies(ctx, None) == 0 and seed_cookies(ctx, "not json") == 0
