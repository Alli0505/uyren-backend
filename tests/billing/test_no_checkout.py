"""Default settings: no checkout provider and no RevenueCat secret, so those routes are closed."""

from tests.assessment.helpers import signed_in


async def test_orders_are_unavailable_without_a_provider(client, sender):
    _, headers = await signed_in(client, sender)

    response = await client.post("/v1/billing/kaspi/orders", json={"product": "plus_month"}, headers=headers)

    assert response.status_code == 503 and response.json()["error"]["code"] == "checkout_unavailable"


async def test_the_development_checkout_does_not_exist_without_the_dev_provider(client):
    order_id = "00000000-0000-0000-0000-000000000000"

    page = await client.get(f"/v1/billing/dev/checkout/{order_id}")
    paid = await client.post(f"/v1/billing/dev/checkout/{order_id}/pay")

    assert page.status_code == 404 and paid.status_code == 404


async def test_the_revenuecat_webhook_does_not_exist_without_its_secret(client):
    response = await client.post(
        "/v1/billing/webhooks/revenuecat", json={"event": {"id": "e", "type": "TEST"}}, headers={}
    )

    assert response.status_code == 404
