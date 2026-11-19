"""Kaspi web checkout: orders, the development checkout page, and Plus granted on payment."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.modules.billing.models import CheckoutOrder, Entitlement
from tests.assessment.helpers import signed_in
from tests.billing.helpers import grant_plus

NOW = datetime(2026, 11, 18, 9, 0, tzinfo=UTC)


@pytest.fixture
def settings(settings):
    return settings.model_copy(
        update={"checkout_provider": "dev", "public_base_url": "http://localhost:8100"}
    )


async def order(client, headers, product="plus_month"):
    response = await client.post("/v1/billing/kaspi/orders", json={"product": product}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def pay(client, order_id):
    return await client.post(f"/v1/billing/dev/checkout/{order_id}/pay")


async def plus_of(client, headers):
    return (await client.get("/v1/billing/status", headers=headers)).json()["data"]


async def test_an_order_is_pending_with_a_checkout_link(client, sender):
    _, headers = await signed_in(client, sender)

    created = await order(client, headers)

    assert created["product"] == "plus_month" and created["amount_kzt"] == 2990
    assert created["status"] == "pending" and created["paid_at"] is None
    assert created["expires_at"] == (NOW + timedelta(minutes=30)).isoformat()
    assert created["checkout_url"] == f"http://localhost:8100/v1/billing/dev/checkout/{created['order_id']}"
    assert (await plus_of(client, headers))["checkout"] == {"kaspi": True}


async def test_paying_grants_thirty_days_of_plus(client, sender):
    _, headers = await signed_in(client, sender)
    created = await order(client, headers)

    page = await client.get(f"/v1/billing/dev/checkout/{created['order_id']}")
    paid = await pay(client, created["order_id"])

    assert page.status_code == 200 and "2 990" in page.text and "<form" in page.text
    assert paid.status_code == 200
    read = (await client.get(f"/v1/billing/kaspi/orders/{created['order_id']}", headers=headers)).json()
    assert read["data"]["status"] == "paid" and read["data"]["paid_at"] == NOW.isoformat()
    assert "checkout_url" not in read["data"]
    status = await plus_of(client, headers)
    assert status["plan"] == "plus"
    assert status["plus"] == {
        "source": "kaspi",
        "product": "plus_month",
        "expires_at": (NOW + timedelta(days=30)).isoformat(),
    }


async def test_a_payment_reported_twice_grants_once(client, sender):
    _, headers = await signed_in(client, sender)
    created = await order(client, headers)

    await pay(client, created["order_id"])
    await pay(client, created["order_id"])

    assert (await plus_of(client, headers))["plus"]["expires_at"] == (NOW + timedelta(days=30)).isoformat()


async def test_a_year_bought_during_prepaid_plus_starts_when_that_plus_ends(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    await grant_plus(app, user_id, NOW, days=10, source="kaspi")
    created = await order(client, headers, "plus_year")

    await pay(client, created["order_id"])

    status = await plus_of(client, headers)
    assert created["amount_kzt"] == 17990
    assert status["plus"]["source"] == "kaspi" and status["plus"]["product"] == "plus_year"
    assert status["plus"]["expires_at"] == (NOW + timedelta(days=10 + 365)).isoformat()


async def test_an_unpaid_order_reads_expired_after_thirty_minutes_but_a_late_payment_counts(
    app, client, sender
):
    _, headers = await signed_in(client, sender)
    created = await order(client, headers)
    async with app.state.sessionmaker() as session:
        await session.execute(
            update(CheckoutOrder)
            .where(CheckoutOrder.id == uuid.UUID(created["order_id"]))
            .values(created_at=NOW - timedelta(minutes=31))
        )
        await session.commit()

    read = (await client.get(f"/v1/billing/kaspi/orders/{created['order_id']}", headers=headers)).json()
    await pay(client, created["order_id"])

    assert read["data"]["status"] == "expired"
    assert (await plus_of(client, headers))["plan"] == "plus"


async def test_learners_see_only_their_own_orders(client, sender):
    _, headers = await signed_in(client, sender)
    _, stranger = await signed_in(client, sender, phone="+77019998877")
    created = await order(client, headers)

    response = await client.get(f"/v1/billing/kaspi/orders/{created['order_id']}", headers=stranger)

    assert response.status_code == 404


async def test_an_unknown_product_is_refused(client, sender):
    _, headers = await signed_in(client, sender)

    response = await client.post("/v1/billing/kaspi/orders", json={"product": "gold"}, headers=headers)

    assert response.status_code == 422


async def test_more_than_ten_orders_an_hour_are_refused(app, client, sender):
    _, headers = await signed_in(client, sender)
    for _ in range(10):
        await pay(client, (await order(client, headers))["order_id"])  # paid: not pending any more

    response = await client.post("/v1/billing/kaspi/orders", json={"product": "plus_month"}, headers=headers)

    assert response.status_code == 429 and response.json()["error"]["code"] == "too_many_orders"
    async with app.state.sessionmaker() as session:
        assert len((await session.scalars(select(CheckoutOrder))).all()) == 10


async def test_paying_an_unknown_order_is_not_found(client):
    response = await pay(client, "00000000-0000-0000-0000-000000000000")

    assert response.status_code == 404


async def test_kaspi_time_is_not_queued_behind_a_store_subscription(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    await grant_plus(app, user_id, NOW, days=10, source="store")
    created = await order(client, headers)

    await pay(client, created["order_id"])

    async with app.state.sessionmaker() as session:
        kaspi = await session.scalar(select(Entitlement).where(Entitlement.source == "kaspi"))
    assert kaspi.starts_at == NOW and kaspi.expires_at == NOW + timedelta(days=30)


async def test_at_most_three_orders_wait_for_payment(app, client, sender):
    _, headers = await signed_in(client, sender)
    for _ in range(3):
        await order(client, headers)

    response = await client.post("/v1/billing/kaspi/orders", json={"product": "plus_month"}, headers=headers)

    assert response.status_code == 429 and response.json()["error"]["code"] == "too_many_pending_orders"


async def test_parallel_orders_cannot_pass_the_pending_cap(app, client, sender):
    import asyncio

    _, headers = await signed_in(client, sender)

    responses = await asyncio.gather(
        *(
            client.post("/v1/billing/kaspi/orders", json={"product": "plus_month"}, headers=headers)
            for _ in range(6)
        )
    )

    assert sorted(r.status_code for r in responses) == [201, 201, 201, 429, 429, 429]
