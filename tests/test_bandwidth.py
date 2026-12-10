"""Paid-proxy bandwidth: blocked-portal circuit breaker, traffic meter, Chrome args."""

from __future__ import annotations

from contextlib import contextmanager

from flatprice.browser import NO_IMAGES_ARG, NetMeter, launch_args
from flatprice.config import Config, ScrapeConfig
from flatprice.models import Listing, SearchSpec
from flatprice.portals import registry
from flatprice.portals.base import BlockedError
from flatprice.scrape import run_scrape


class _Req:
    def __init__(self, **sizes):
        self._s = sizes

    def sizes(self):
        return self._s


def test_net_meter_counts_wire_bytes():
    m = NetMeter()
    m.on_finished(_Req(requestHeadersSize=300, requestBodySize=0, responseHeadersSize=500, responseBodySize=20_000))
    m.on_finished(_Req(requestHeadersSize=-1, requestBodySize=-1, responseHeadersSize=200, responseBodySize=0))
    assert m.bytes == 21_000 and m.requests == 2


def test_launch_args():
    on = launch_args(ScrapeConfig())
    assert NO_IMAGES_ARG in on and "--disk-cache-size=104857600" in on
    off = launch_args(ScrapeConfig(block_resources=False, disk_cache_mb=0))
    assert NO_IMAGES_ARG not in off and not any(a.startswith("--disk-cache-size") for a in off)


def _fake_browser(meter_step: int):
    class Page:
        def __init__(self):
            self.flatprice_net = NetMeter()

    page = Page()

    @contextmanager
    def open_browser(cfg):
        yield page

    return page, open_browser


def test_portal_blocked_twice_skips_its_other_searches(tmp_path, monkeypatch):
    calls = []

    class Blocked:
        name = "blocked"
        needs_browser = True

        def build_url(self, spec):
            return "x"

        def scrape(self, page, spec, cfg):
            calls.append(spec.label)
            page.flatprice_net.bytes += 400_000  # the block page still costs traffic
            raise BlockedError("captcha")
            yield

    class Fine:
        name = "fine"
        needs_browser = True

        def build_url(self, spec):
            return "x"

        def scrape(self, page, spec, cfg):
            calls.append(spec.label)
            page.flatprice_net.bytes += 1_500_000
            yield Listing(portal="fine", portal_id=spec.label, url="u", search=spec.label, price=1000)

    monkeypatch.setitem(registry.PORTALS, "blocked", Blocked)
    monkeypatch.setitem(registry.PORTALS, "fine", Fine)
    _, browser = _fake_browser(0)
    cfg = Config(db_path=tmp_path / "db.sqlite", searches=[
        SearchSpec(label="b1", portal="blocked"), SearchSpec(label="f1", portal="fine"),
        SearchSpec(label="b2", portal="blocked"), SearchSpec(label="b3", portal="blocked"),
        SearchSpec(label="b4", portal="blocked"), SearchSpec(label="f2", portal="fine")])
    summary = run_scrape(cfg, open_browser=browser)
    by = {s["label"]: s for s in summary["searches"]}
    assert calls == ["b1", "f1", "b2", "f2"]  # b3, b4 skipped after two blocks in a row
    assert all(by[k]["status"] == "blocked" for k in ("b1", "b2", "b3", "b4"))
    assert by["b3"]["error"].startswith("skipped: blocked") and by["b3"]["mb"] is None
    assert by["b1"]["mb"] == 0.4 and by["f1"]["mb"] == 1.5
    assert summary["traffic_mb"] == 3.8 and summary["status"] == "partial"


def test_circuit_breaker_can_be_disabled(tmp_path, monkeypatch):
    calls = []

    class Blocked:
        name = "blocked"
        needs_browser = True

        def build_url(self, spec):
            return "x"

        def scrape(self, page, spec, cfg):
            calls.append(spec.label)
            raise BlockedError("captcha")
            yield

    monkeypatch.setitem(registry.PORTALS, "blocked", Blocked)
    _, browser = _fake_browser(0)
    cfg = Config(db_path=tmp_path / "db.sqlite", scrape=ScrapeConfig(max_blocked_searches=0),
                 searches=[SearchSpec(label=f"b{i}", portal="blocked") for i in range(4)])
    run_scrape(cfg, open_browser=browser)
    assert calls == ["b0", "b1", "b2", "b3"]


def test_browser_health_file(tmp_path, monkeypatch):
    class Blocked:
        name = "blocked"
        needs_browser = True

        def build_url(self, spec):
            return "x"

        def scrape(self, page, spec, cfg):
            raise BlockedError("captcha")
            yield

    class Http:
        name = "http"
        needs_browser = False

        def build_url(self, spec):
            return "x"

        def scrape(self, page, spec, cfg):
            yield Listing(portal="http", portal_id=spec.label, url="u", search=spec.label, price=1000)

    monkeypatch.setitem(registry.PORTALS, "blocked", Blocked)
    monkeypatch.setitem(registry.PORTALS, "http", Http)
    _, browser = _fake_browser(0)
    health = tmp_path / "browser-health"
    run_scrape(Config(db_path=tmp_path / "db.sqlite", searches=[SearchSpec(label="h", portal="http")]), open_browser=browser)
    assert not health.exists()  # no browser search: nothing to say
    run_scrape(Config(db_path=tmp_path / "db.sqlite", searches=[SearchSpec(label="b", portal="blocked"),
                                                                 SearchSpec(label="h2", portal="http")]), open_browser=browser)
    assert health.read_text().strip() == "blocked"
