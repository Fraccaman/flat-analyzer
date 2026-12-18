"""Load and validate config.yaml."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import AliasChoices, BaseModel, Field

from flatprice.models import SearchSpec
from flatprice.offers import BUY, RENT, profile
from flatprice.tax.engine import BreakevenAssumptions


class ScrapeConfig(BaseModel):
    delay_seconds: tuple[float, float] = (2.0, 4.0)
    # Chance of an extra "reading" pause between page loads, and its length.
    long_pause_chance: float = 0.15
    long_pause_seconds: tuple[float, float] = (8.0, 25.0)
    # Pacing of plain-HTTP JSON APIs (flatfox).
    api_delay_seconds: tuple[float, float] = (1.0, 2.5)
    headless: bool = False
    # Persistent Chrome profile: cookies (DataDome's included) survive between
    # runs, so each run is not a brand-new, never-seen browser. Empty = throwaway.
    profile_dir: str = "data/browser-profile"
    max_pages_per_search: int = 50
    # Bandwidth (PROXY_URL is paid per GB). The result data is in the page's HTML
    # (__INITIAL_STATE__), so the browser does not load images and requests
    # matching `blocked_url_patterns` (fonts, media, trackers). Done without
    # request interception, which would disable the HTTP cache (flatprice.browser).
    block_resources: bool = True
    blocked_url_patterns: list[str] = Field(default_factory=lambda: [
        "*.woff", "*.woff2", "*.ttf", "*.otf", "*.mp4", "*.webm", "*.m3u8",
        "*googletagmanager.com*", "*google-analytics.com*", "*doubleclick.net*", "*googlesyndication.com*",
        "*facebook.net*", "*facebook.com/tr*", "*hotjar.com*", "*cloudflareinsights.com*", "*bing.com*",
        "*tiktok.com*", "*linkedin.com*", "*criteo.*", "*taboola.com*", "*outbrain.com*",
        # measured on homegate (Dec 2026): error reporting, cookie banner, ads
        "*sentry.io*", "*cookielaw.org*", "*onetrust.com*", "*relevant-digital.com*", "*alloy.ch*",
        "*adnxs.com*", "*adsrvr.org*", "*amazon-adsystem.com*",
        "*homegate.ch/sstgtm*",  # homegate's own Google Tag Manager (analytics, 228 kB)
    ])
    # Chrome's disk cache cap: the profile (cache included) is kept between CI runs.
    disk_cache_mb: int = 100
    # After this many blocked searches in a row on one portal, skip its remaining
    # searches in the run (they would be blocked too, each retry costing traffic).
    # They count as blocked, so their last complete snapshot is kept. 0 = never skip.
    max_blocked_searches: int = 2


class TaxProfileConfig(BaseModel):
    canton: str = "TI"
    filing: str = "single"  # single | married
    taxable_income: float = 120_000
    taxable_wealth: float = 200_000
    reference_bfs: int = 5192  # Lugano


class ScoringConfig(BaseModel):
    weights: dict[str, float] = Field(default_factory=lambda: dict(RENT.default_weights))
    min_listings_for_model: int = 30
    # Delisted listings last seen within this many days also train the fair-price model
    # (never published); 0 = active listings only. See flatprice.analysis.pipeline.
    history_days: int = 90


class QualityConfig(BaseModel):
    """Data-quality rules against perturbed ("poisoned") portal data, see flatprice/quality.py."""

    # Rent factors an anti-bot system has been seen to apply (new / old rent).
    poison_ratios: list[float] = Field(default_factory=lambda: [1.366])
    ratio_tolerance: float = 0.006  # |r / ratio - 1| below this matches (+ CHF 10 rounding slack)
    # Portals whose data is trusted as-is (never flagged; reference for cross-portal checks).
    trusted_portals: list[str] = Field(default_factory=lambda: ["flatfox"])
    xportal_price_tolerance: float = Field(  # formerly xportal_rent_tolerance (still accepted)
        default=0.03, validation_alias=AliasChoices("xportal_price_tolerance", "xportal_rent_tolerance"))
    xportal_max_days: float = 3.0
    # A page whose observations are mostly flagged poisons the rest of it too.
    page_min_flagged: int = 3
    page_flagged_share: float = 0.5
    # A run with more flagged observations than this share is "poisoned": its
    # observations are kept (flagged) but listing fields are not updated, and
    # `flatprice scrape` exits non-zero.
    max_flagged_share: float = 0.30


class Config(BaseModel):
    db_path: Path = Path("data/flatprice.db")
    dist_dir: Path = Path("dist")
    searches: list[SearchSpec] = Field(default_factory=list)
    scrape: ScrapeConfig = Field(default_factory=ScrapeConfig)
    tax_profile: TaxProfileConfig = Field(default_factory=TaxProfileConfig)
    # Break-even premium assumptions for flats for sale; the website lets each viewer change them.
    breakeven: BreakevenAssumptions = Field(default_factory=BreakevenAssumptions)
    scoring: ScoringConfig = Field(default_factory=ScoringConfig)
    # Scoring of flats for sale (searches with `offer_type: buy`).
    scoring_buy: ScoringConfig = Field(
        default_factory=lambda: ScoringConfig(weights=dict(BUY.default_weights)))
    quality: QualityConfig = Field(default_factory=QualityConfig)


def scoring_for(config: "Config", offer_type: str) -> ScoringConfig:
    return config.scoring_buy if profile(offer_type).is_buy else config.scoring


def load_config(path: str | Path = "config.yaml") -> Config:
    with open(path, encoding="utf-8") as f:
        return Config.model_validate(yaml.safe_load(f) or {})
