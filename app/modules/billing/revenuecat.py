"""RevenueCat webhook events → store entitlements (docs/billing-v1.md)."""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.billing.models import STORE, BillingEvent, Entitlement
from app.modules.billing.plans import store_product
from app.modules.identity.models import User
from app.modules.mission.runs import AccountClosed, lock_live_learner

SOURCE = "revenuecat"
# Events that grant access until `expiration_at_ms`.
ACCESS = frozenset(
    {
        "INITIAL_PURCHASE",
        "RENEWAL",
        "UNCANCELLATION",
        "PRODUCT_CHANGE",
        "NON_RENEWING_PURCHASE",
        "SUBSCRIPTION_EXTENDED",
        "TEMPORARY_ENTITLEMENT_GRANT",
        "REFUND_REVERSED",
    }
)
ENDING = ("EXPIRATION", "CANCELLATION")
REFUND_REASON = "CUSTOMER_SUPPORT"
# The only event fields we keep: no app user ids, aliases or subscriber attributes.
KEPT_FIELDS = (
    "id",
    "type",
    "event_timestamp_ms",
    "product_id",
    "purchased_at_ms",
    "expiration_at_ms",
    "environment",
    "store",
    "transaction_id",
    "original_transaction_id",
    "period_type",
    "cancel_reason",
    "expiration_reason",
)
MAX_TEXT = 256


def _moment(value: Any) -> datetime | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    try:
        return datetime.fromtimestamp(value / 1000, UTC)
    except (OverflowError, OSError, ValueError):
        return None


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        return value.replace("\x00", "")[:MAX_TEXT]
    return value if isinstance(value, int | float | bool) or value is None else None


def _parse(body: Any) -> dict[str, Any]:
    event = body.get("event") if isinstance(body, dict) else None
    if not isinstance(event, dict) or not isinstance(event.get("id"), str) or not event["id"].strip("\x00"):
        raise AppError("bad_request", "Expected an event with an id and a type", 400)
    if not isinstance(event.get("type"), str):
        raise AppError("bad_request", "Expected an event with an id and a type", 400)
    return event


def _kept(event: dict[str, Any]) -> dict[str, Any]:
    return {key: _clean(event[key]) for key in KEPT_FIELDS if key in event}


async def _learner(session: AsyncSession, event: dict[str, Any]) -> uuid.UUID | None:
    """The first of app_user_id, original_app_user_id, aliases that is a live learner."""
    aliases = event.get("aliases") if isinstance(event.get("aliases"), list) else []
    candidates: list[uuid.UUID] = []
    for raw in [event.get("app_user_id"), event.get("original_app_user_id"), *aliases]:
        try:
            candidates.append(uuid.UUID(str(raw)))
        except ValueError:
            continue
    if not candidates:
        return None
    found = set(
        await session.scalars(select(User.id).where(User.id.in_(candidates), User.deleted_at.is_(None)))
    )
    return next((c for c in candidates if c in found), None)


def _new_expiry(kind: str, event: dict[str, Any], now: datetime) -> datetime | None:
    """When access should end after this event, or None for no change."""
    expires = _moment(event.get("expiration_at_ms"))
    if kind in ACCESS:
        return expires
    if kind == "EXPIRATION":
        return min(expires, now) if expires else now
    if kind == "CANCELLATION" and event.get("cancel_reason") == REFUND_REASON:
        return now
    return None


async def _store_once(
    session: AsyncSession, event: dict[str, Any], user_id: uuid.UUID | None, now: datetime
) -> bool:
    """Saves the event; False when this event id was already received (a retry)."""
    kept = _kept(event)
    inserted = await session.scalar(
        insert(BillingEvent)
        .values(
            id=uuid.uuid4(),
            source=SOURCE,
            event_id=kept["id"][:128],
            type=kept["type"][:48],
            user_id=user_id,
            received_at=now,
            payload=kept,
        )
        .on_conflict_do_nothing(constraint="uq_billing_events_source_event")
        .returning(BillingEvent.id)
    )
    return inserted is not None


async def handle_event(session: AsyncSession, body: Any, now: datetime, accept_sandbox: bool = True) -> None:
    event = _parse(body)
    user_id = await _learner(session, event)
    if not await _store_once(session, event, user_id, now):
        await session.rollback()
        return
    sandbox = event.get("environment") == "SANDBOX"
    if user_id is not None and (accept_sandbox or not sandbox):
        try:
            await lock_live_learner(session, user_id)  # a deletion committing now waits for this grant
            await _apply(session, event, user_id, now)
        except AccountClosed:
            pass
    await session.commit()


async def _apply(session: AsyncSession, event: dict[str, Any], user_id: uuid.UUID, now: datetime) -> None:
    kind = event["type"]
    transaction = event.get("original_transaction_id")
    if not isinstance(transaction, str) or not transaction:
        return
    transaction = _clean(transaction)[:128]
    expiry = _new_expiry(kind, event, now)
    if expiry is None:
        return
    at = _moment(event.get("event_timestamp_ms")) or now
    entitlement = await session.scalar(
        select(Entitlement)
        .where(Entitlement.source == STORE, Entitlement.external_id == transaction)
        .with_for_update()
    )
    if entitlement is None:
        if kind in ACCESS:
            ended = await _ended_later(session, transaction, at, now)
            last_at = at
            if ended is not None:
                expiry, last_at = min(expiry, ended[0]), ended[1]
            session.add(_new_entitlement(event, user_id, transaction, expiry, last_at, now))
        return
    if entitlement.last_event_at is not None and at < entitlement.last_event_at:
        return
    entitlement.user_id = user_id
    entitlement.expires_at = expiry
    entitlement.last_event_at = at
    entitlement.updated_at = now
    if isinstance(event.get("product_id"), str):
        entitlement.product = store_product(event["product_id"])


async def _ended_later(
    session: AsyncSession, transaction: str, at: datetime, now: datetime
) -> tuple[datetime, datetime] | None:
    """A refund or expiry for this transaction that arrived before its purchase (webhooks come out of order):
    the earliest end it sets and that event's time, or None."""
    payloads = await session.scalars(
        select(BillingEvent.payload).where(
            BillingEvent.source == SOURCE,
            BillingEvent.type.in_(ENDING),
            BillingEvent.payload["original_transaction_id"].astext == transaction,
        )
    )
    ends = []
    for payload in payloads:
        happened = _moment(payload.get("event_timestamp_ms"))
        end = _new_expiry(str(payload.get("type")), payload, now)
        if happened is not None and happened > at and end is not None:
            ends.append((end, happened))
    return min(ends) if ends else None


def _new_entitlement(
    event: dict[str, Any],
    user_id: uuid.UUID,
    transaction: str,
    expiry: datetime,
    at: datetime,
    now: datetime,
) -> Entitlement:
    return Entitlement(
        user_id=user_id,
        source=STORE,
        product=store_product(str(event.get("product_id") or "")),
        external_id=transaction,
        starts_at=_moment(event.get("purchased_at_ms")) or now,
        expires_at=expiry,
        last_event_at=at,
        created_at=now,
        updated_at=now,
    )
