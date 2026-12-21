"""Billing endpoints: status, Kaspi orders and the RevenueCat webhook (docs/billing-v1.md)."""

import hmac
import json
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel

from app.core.deps import ClockDep, SessionDep, SettingsDep, ip_limit
from app.core.errors import AppError, envelope
from app.core.ratelimit import HOUR_S, MINUTE_S
from app.modules.billing.checkout import create_order, get_order, order_json
from app.modules.billing.entitlements import plus_json, plus_shown, store_subscription_active
from app.modules.billing.plans import Product, offers_json
from app.modules.billing.quota import quota_json
from app.modules.billing.revenuecat import handle_event
from app.modules.curriculum.access import set_access
from app.modules.identity.deps import POLLING, CurrentUser, user_limit

router = APIRouter(prefix="/v1/billing", tags=["billing"])
MAX_WEBHOOK_BYTES = 64 * 1024  # RevenueCat events are a few KB


class OrderIn(BaseModel):
    product: Product


@router.get("/status")
async def status(
    request: Request, user: CurrentUser, session: SessionDep, settings: SettingsDep, clock: ClockDep
) -> dict:
    now = clock()
    plus = await plus_shown(session, user.id, now)
    access = await set_access(session, user.id, now)
    return envelope(
        {
            "plan": "plus" if plus else "free",
            "plus": plus_json(plus),
            "quota": quota_json(now),
            # Every set opens at once (docs/daily-sets-v1.md, "VIP"). The effective value: on a test server
            # also true with the learner's own dev flag on (docs/dev-flags-v1.md).
            "vip": access.vip,
            "free_sets": access.free_sets,  # sets of a level open without Plus (docs/remote-config-v1.md)
            "store_subscription": await store_subscription_active(session, user.id, now),
            "offers": offers_json(),
            "checkout": {"kaspi": request.app.state.checkout_provider is not None},
        }
    )


@router.post(
    "/kaspi/orders",
    status_code=201,
    dependencies=[Depends(user_limit("kaspi_orders", "kaspi_orders_per_user_per_hour", HOUR_S))],
)
async def new_order(
    body: OrderIn, request: Request, user: CurrentUser, session: SessionDep, clock: ClockDep
) -> dict:
    provider = request.app.state.checkout_provider
    if provider is None:
        raise AppError("checkout_unavailable", "Kaspi payment is not available yet", 503)
    order = await create_order(session, user.id, body.product, provider, clock())
    return envelope({**order_json(order, clock()), "checkout_url": provider.checkout_url(order)})


@router.get("/kaspi/orders/{order_id}", dependencies=POLLING)
async def read_order(order_id: uuid.UUID, user: CurrentUser, session: SessionDep, clock: ClockDep) -> dict:
    return envelope(order_json(await get_order(session, user.id, order_id), clock()))


def _authorised(header: str | None, secret: str) -> bool:
    expected = f"Bearer {secret}".encode()
    return header is not None and hmac.compare_digest(header.encode(), expected)


@router.post(
    "/webhooks/revenuecat",
    dependencies=[Depends(ip_limit("revenuecat", "webhook_per_ip_per_minute", MINUTE_S))],
)
async def revenuecat_webhook(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    clock: ClockDep,
    authorization: Annotated[str | None, Header()] = None,
) -> dict:
    secret = settings.revenuecat_webhook_secret
    if secret is None:
        raise AppError("not_found", "Not Found", 404)
    if not _authorised(authorization, secret.get_secret_value()):
        raise AppError("unauthorized", "Bad webhook credentials", 401)
    raw = await request.body()
    if len(raw) > MAX_WEBHOOK_BYTES:
        raise AppError("bad_request", "Body too large", 413)
    try:
        body = json.loads(raw)
    except ValueError as exc:
        raise AppError("bad_request", "Body is not JSON", 400) from exc
    await handle_event(session, body, clock(), accept_sandbox=settings.revenuecat_accept_sandbox)
    return envelope({"received": True})
