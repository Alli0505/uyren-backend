"""A fake Kaspi payment page for development (UYREN_CHECKOUT_PROVIDER=dev; refused in prod).

Mounted only with the dev provider. Anyone holding the order id can "pay" — it moves no money.
"""

import html
import uuid

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.core.deps import ClockDep, SessionDep
from app.core.errors import AppError
from app.modules.billing.checkout import mark_paid
from app.modules.billing.models import PAID, CheckoutOrder

router = APIRouter(prefix="/v1/billing/dev/checkout", tags=["billing-dev"], include_in_schema=False)

_PAGE = """<!doctype html><html lang="kk"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Kaspi (dev)</title>
<style>body{{font-family:-apple-system,system-ui,sans-serif;background:#EEF2F8;color:#10231E;margin:0;
padding:32px 20px;text-align:center}}.card{{background:#fff;border-radius:20px;padding:24px;max-width:360px;
margin:0 auto}}button{{background:#2F5BFF;color:#fff;border:0;border-radius:14px;padding:14px 28px;
font-size:17px}}small{{color:#5B6B7A}}</style></head><body><div class="card">
<p><small>Development checkout — no money moves</small></p><h1>{amount} ₸</h1><p>{product}</p>{action}
</div></body></html>"""
_PAID = "<p>Төленді. Қолданбаға оралыңыз.</p>"


def _amount(kzt: int) -> str:
    return f"{kzt:,}".replace(",", " ")


def _page(order: CheckoutOrder, action: str) -> HTMLResponse:
    body = _PAGE.format(amount=_amount(order.amount_kzt), product=html.escape(order.product), action=action)
    return HTMLResponse(body)


@router.get("/{order_id}")
async def checkout_page(order_id: uuid.UUID, session: SessionDep) -> HTMLResponse:
    order = await session.get(CheckoutOrder, order_id)
    if order is None:
        raise AppError("not_found", "No such order", 404)
    if order.status == PAID:
        return _page(order, _PAID)
    form = (
        f'<form method="post" action="/v1/billing/dev/checkout/{order.id}/pay"><button>Төлеу</button></form>'
    )
    return _page(order, form)


@router.post("/{order_id}/pay")
async def pay(order_id: uuid.UUID, session: SessionDep, clock: ClockDep) -> HTMLResponse:
    order = await mark_paid(session, order_id, provider_ref=f"dev-{order_id}", now=clock())
    if order is None:
        raise AppError("not_found", "No such order", 404)
    return _page(order, _PAID)
