"""Billing tables: Plus entitlements, stored payment-provider events, and Kaspi checkout orders."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

# Entitlement sources.
STORE, KASPI, PROMO = "store", "kaspi", "promo"
# Checkout order states kept in the table (`expired` is only computed when reading).
PENDING, PAID = "pending", "paid"


class Entitlement(Base):
    """A span of Plus. Active while starts_at <= now < expires_at; a refund moves expires_at to now."""

    __tablename__ = "entitlements"
    __table_args__ = (UniqueConstraint("source", "external_id", name="uq_entitlements_source_external"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(8))
    product: Mapped[str] = mapped_column(String(16))
    # Store: RevenueCat original_transaction_id. Kaspi: the order id.
    external_id: Mapped[str] = mapped_column(String(128))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Time of the newest provider event applied, so late retries of older events change nothing.
    last_event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class BillingEvent(Base):
    """Every accepted provider webhook, once per provider event id (providers retry with the same id)."""

    __tablename__ = "billing_events"
    __table_args__ = (UniqueConstraint("source", "event_id", name="uq_billing_events_source_event"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    source: Mapped[str] = mapped_column(String(16))
    event_id: Mapped[str] = mapped_column(String(128))
    type: Mapped[str] = mapped_column(String(48))
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)


class CheckoutOrder(Base):
    """A Kaspi web checkout order. Kept after account deletion as an accounting record (no personal data)."""

    __tablename__ = "checkout_orders"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # RESTRICT: accounting records must never vanish with a user row (user rows are never hard-deleted).
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    product: Mapped[str] = mapped_column(String(16))
    amount_kzt: Mapped[int] = mapped_column(Integer)
    provider: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(12), default=PENDING)
    provider_ref: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
