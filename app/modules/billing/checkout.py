"""Kaspi web checkout orders: create, read, and grant Plus once paid (docs/billing-v1.md)."""

import logging
import uuid
from datetime import datetime, timedelta
from typing import Protocol

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.billing.entitlements import prepaid_ends
from app.modules.billing.models import KASPI, PAID, PENDING, CheckoutOrder, Entitlement
from app.modules.billing.plans import BY_PRODUCT
from app.modules.identity.models import User

logger = logging.getLogger("uyren.billing")

ORDER_TTL = timedelta(minutes=30)
MAX_ORDERS_PER_HOUR = 10
MAX_PENDING_ORDERS = 3  # unexpired orders waiting for payment
EXPIRED = "expired"


class CheckoutProvider(Protocol):
    name: str

    def checkout_url(self, order: CheckoutOrder) -> str: ...


class DevCheckout:
    """A local fake of the payment page, for development and tests. Refused in prod by the settings."""

    name = "dev"

    def __init__(self, public_base_url: str) -> None:
        self._base = public_base_url.rstrip("/")

    def checkout_url(self, order: CheckoutOrder) -> str:
        return f"{self._base}/v1/billing/dev/checkout/{order.id}"


async def create_order(
    session: AsyncSession, user_id: uuid.UUID, product: str, provider: CheckoutProvider, now: datetime
) -> CheckoutOrder:
    # The learner row lock makes the caps exact: parallel requests are counted one after another.
    await session.execute(select(User.id).where(User.id == user_id).with_for_update())
    recent = select(func.count()).select_from(CheckoutOrder).where(CheckoutOrder.user_id == user_id)
    in_hour = await session.scalar(recent.where(CheckoutOrder.created_at > now - timedelta(hours=1)))
    if (in_hour or 0) >= MAX_ORDERS_PER_HOUR:
        await session.rollback()
        raise AppError("too_many_orders", "Too many payment attempts. Try again later.", 429, 3600)
    pending = await session.scalar(
        recent.where(CheckoutOrder.status == PENDING, CheckoutOrder.created_at > now - ORDER_TTL)
    )
    if (pending or 0) >= MAX_PENDING_ORDERS:
        await session.rollback()
        retry = int(ORDER_TTL.total_seconds())
        raise AppError("too_many_pending_orders", "Finish or wait out your open payments first.", 429, retry)
    order = CheckoutOrder(
        user_id=user_id,
        product=product,
        amount_kzt=BY_PRODUCT[product].price_kzt,
        provider=provider.name,
        status=PENDING,
        created_at=now,
    )
    session.add(order)
    await session.commit()
    return order


async def get_order(session: AsyncSession, user_id: uuid.UUID, order_id: uuid.UUID) -> CheckoutOrder:
    order = await session.get(CheckoutOrder, order_id)
    if order is None or order.user_id != user_id:
        raise AppError("not_found", "No such order", 404)
    return order


def order_status(order: CheckoutOrder, now: datetime) -> str:
    if order.status == PENDING and now - order.created_at > ORDER_TTL:
        return EXPIRED
    return order.status


def order_json(order: CheckoutOrder, now: datetime) -> dict:
    return {
        "order_id": str(order.id),
        "product": order.product,
        "amount_kzt": order.amount_kzt,
        "status": order_status(order, now),
        "created_at": order.created_at.isoformat(),
        "expires_at": (order.created_at + ORDER_TTL).isoformat(),
        "paid_at": order.paid_at.isoformat() if order.paid_at else None,
    }


async def mark_paid(
    session: AsyncSession, order_id: uuid.UUID, provider_ref: str | None, now: datetime
) -> CheckoutOrder | None:
    """Records a payment the provider confirmed and adds the Plus it bought. Safe to repeat.

    A real provider adapter must check the provider's signature and that the paid amount and currency match
    `order.amount_kzt` before calling this.

    A late payment for an expired order still counts: the money was taken. Returns None for an unknown order.
    """
    order = await session.scalar(select(CheckoutOrder).where(CheckoutOrder.id == order_id).with_for_update())
    if order is None or order.status == PAID:
        return order
    # Serialise purchases per learner so two payments stack instead of overlapping.
    user = await session.scalar(select(User).where(User.id == order.user_id).with_for_update())
    order.status, order.paid_at, order.provider_ref = PAID, now, provider_ref
    if user is not None and user.deleted_at is None:
        start = await prepaid_ends(session, order.user_id, now)
        session.add(
            Entitlement(
                user_id=order.user_id,
                source=KASPI,
                product=order.product,
                external_id=str(order.id),
                starts_at=start,
                expires_at=start + BY_PRODUCT[order.product].length,
                created_at=now,
                updated_at=now,
            )
        )
    else:
        logger.warning("Order %s paid for a deleted account; no Plus granted", order.id)
    await session.commit()
    return order
