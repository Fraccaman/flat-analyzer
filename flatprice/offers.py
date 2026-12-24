"""Offer types: rentals ("rent") and flats for sale ("buy").

Everything that differs between the two lives in one `OfferProfile`, so the
pipeline, cleaning, scoring and site build ask `profile(offer_type)` instead of
branching on the type themselves. Portal-specific mappings (URL paths, API
values) stay in the portal adapters.

Both types share one asking-price field, `price`:

    rent: price = gross rent, CHF/month (price_net = net rent)
    buy:  price = asking price, CHF total (price_net = None)

The analysis runs once per offer type; rentals and sales are never mixed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

OfferType = Literal["rent", "buy"]
OFFER_TYPES: tuple[str, ...] = ("rent", "buy")


@dataclass(frozen=True)
class OfferProfile:
    offer_type: str
    # Plausibility bounds used by flatprice.analysis.clean.
    price_bounds: tuple[float, float]  # asking price (rent: CHF/month; buy: CHF)
    rate_bounds: tuple[float, float]  # price per m2 (rent: CHF/m2/month; buy: CHF/m2)
    rooms_bounds: tuple[float, float]
    # A deal below fair_price.SCAM_DEAL_PCT is "too good to be true" only under this price.
    scam_max_price: float
    # Rentals add the monthly tax delta to the rent (effective rent); a monthly
    # delta cannot be added to a sale price, where it only counts through the
    # tax component if that has a weight (flatprice.analysis.score).
    tax_in_price: bool
    # Site data file (flatprice.site.build) and default score weights (config.yaml overrides).
    data_file: str
    default_weights: dict[str, float] = field(default_factory=dict)
    # Price per room below this means the room count is wrong (e.g. "15 rooms" for one room
    # in a shared flat): clean() then drops the room count.
    room_rate_min: float = 0.0

    @property
    def is_buy(self) -> bool:
        return self.offer_type == "buy"


RENT = OfferProfile(
    offer_type="rent",
    price_bounds=(300.0, 20_000.0),
    rate_bounds=(5.0, 150.0),
    rooms_bounds=(0.5, 15.0),
    scam_max_price=1_200.0,
    tax_in_price=True,
    data_file="data.json",
    default_weights={"value": 0.70, "evidence": 0.30, "tax": 0.0, "price_drop": 0.0, "market_time": 0.0},
    room_rate_min=100.0,
)

BUY = OfferProfile(
    offer_type="buy",
    price_bounds=(50_000.0, 30_000_000.0),
    rate_bounds=(1_500.0, 40_000.0),
    rooms_bounds=(0.5, 10.0),  # a "flat" for sale with more rooms is usually a whole building
    scam_max_price=150_000.0,
    tax_in_price=False,
    data_file="data_buy.json",
    # yield: gross yield (estimated rent from the rent model x 12 / price)
    default_weights={"value": 0.70, "evidence": 0.30, "tax": 0.0, "price_drop": 0.0, "market_time": 0.0,
                     "yield": 0.0},
    room_rate_min=15_000.0,
)

PROFILES: dict[str, OfferProfile] = {p.offer_type: p for p in (RENT, BUY)}


def profile(offer_type: str) -> OfferProfile:
    try:
        return PROFILES[offer_type]
    except KeyError:
        raise ValueError(f"unknown offer type {offer_type!r} (expected one of {OFFER_TYPES})") from None
