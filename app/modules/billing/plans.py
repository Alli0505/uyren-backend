"""What Plus costs and how long each product lasts (docs/billing-v1.md)."""

from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

Product = Literal["plus_month", "plus_year"]


@dataclass(frozen=True)
class Offer:
    product: Product
    price_kzt: int
    period: Literal["month", "year"]
    length: timedelta


OFFERS: tuple[Offer, ...] = (
    Offer("plus_month", 2990, "month", timedelta(days=30)),
    Offer("plus_year", 17990, "year", timedelta(days=365)),
)
BY_PRODUCT: dict[str, Offer] = {o.product: o for o in OFFERS}


def offers_json() -> list[dict]:
    return [{"product": o.product, "price_kzt": o.price_kzt, "period": o.period} for o in OFFERS]


def store_product(product_id: str) -> Product:
    """Maps a store product id (e.g. `uyren_plus_annual`) to our product."""
    lowered = product_id.lower()
    return "plus_year" if "year" in lowered or "annual" in lowered else "plus_month"
