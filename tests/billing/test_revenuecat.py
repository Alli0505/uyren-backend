"""RevenueCat webhook: store purchases become Plus; refunds and expiry end it; retries change nothing."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import SecretStr
from sqlalchemy import func, select, update

from app.modules.billing.models import BillingEvent, Entitlement
from app.modules.identity.models import User
from tests.assessment.helpers import signed_in

NOW = datetime(2026, 11, 18, 9, 0, tzinfo=UTC)
SECRET = "rc-webhook-secret-for-tests"
AUTH = {"Authorization": f"Bearer {SECRET}"}
URL = "/v1/billing/webhooks/revenuecat"


@pytest.fixture
def settings(settings):
    # Most tests here send SANDBOX events (TestFlight), so they turn sandbox purchases on explicitly.
    return settings.model_copy(
        update={"revenuecat_webhook_secret": SecretStr(SECRET), "revenuecat_accept_sandbox": True}
    )


def ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def event(
    user_id, kind="INITIAL_PURCHASE", event_id="ev-1", expires=NOW + timedelta(days=30), at=NOW, **extra
):
    body = {
        "id": event_id,
        "type": kind,
        "event_timestamp_ms": ms(at),
        "app_user_id": str(user_id),
        "original_app_user_id": str(user_id),
        "aliases": [str(user_id)],
        "product_id": "uyren_plus_month",
        "purchased_at_ms": ms(NOW),
        "expiration_at_ms": ms(expires) if expires else None,
        "environment": "SANDBOX",
        "store": "APP_STORE",
        "transaction_id": "tx-1",
        "original_transaction_id": "otx-1",
    }
    return {"api_version": "1.0", "event": {**body, **extra}}


async def post(client, body, headers=AUTH):
    return await client.post(URL, json=body, headers=headers)


async def plus(client, headers):
    return (await client.get("/v1/billing/status", headers=headers)).json()["data"]["plus"]


async def test_a_purchase_grants_plus_until_the_store_expiry(client, sender):
    user_id, headers = await signed_in(client, sender)

    response = await post(client, event(user_id))

    assert response.status_code == 200
    assert await plus(client, headers) == {
        "source": "store",
        "product": "plus_month",
        "expires_at": (NOW + timedelta(days=30)).isoformat(),
    }


async def test_a_yearly_product_maps_to_plus_year(client, sender):
    user_id, headers = await signed_in(client, sender)

    await post(client, event(user_id, product_id="uyren_plus_annual", expires=NOW + timedelta(days=365)))

    assert (await plus(client, headers))["product"] == "plus_year"


async def test_a_renewal_extends_the_same_entitlement(client, sender):
    user_id, headers = await signed_in(client, sender)
    await post(client, event(user_id))

    await post(
        client,
        event(user_id, "RENEWAL", "ev-2", expires=NOW + timedelta(days=60), at=NOW + timedelta(days=30)),
    )

    assert (await plus(client, headers))["expires_at"] == (NOW + timedelta(days=60)).isoformat()


async def test_a_retried_event_is_stored_once_and_changes_nothing(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    await post(client, event(user_id))

    retry = await post(client, event(user_id, expires=NOW + timedelta(days=999)))

    assert retry.status_code == 200
    assert (await plus(client, headers))["expires_at"] == (NOW + timedelta(days=30)).isoformat()
    async with app.state.sessionmaker() as session:
        assert await session.scalar(select(func.count()).select_from(BillingEvent)) == 1


async def test_a_refund_ends_plus_at_once(client, sender):
    user_id, headers = await signed_in(client, sender)
    await post(client, event(user_id))

    await post(client, event(user_id, "CANCELLATION", "ev-2", cancel_reason="CUSTOMER_SUPPORT"))

    assert await plus(client, headers) is None


async def test_turning_off_renewal_keeps_plus_until_the_period_ends(client, sender):
    user_id, headers = await signed_in(client, sender)
    await post(client, event(user_id))

    await post(client, event(user_id, "CANCELLATION", "ev-2", cancel_reason="UNSUBSCRIBE"))

    assert (await plus(client, headers))["expires_at"] == (NOW + timedelta(days=30)).isoformat()


async def test_expiration_ends_plus(client, sender):
    user_id, headers = await signed_in(client, sender)
    await post(client, event(user_id))

    await post(client, event(user_id, "EXPIRATION", "ev-2", expires=NOW - timedelta(minutes=1)))

    assert await plus(client, headers) is None


async def test_an_event_older_than_the_last_applied_one_is_ignored(client, sender):
    user_id, headers = await signed_in(client, sender)
    await post(client, event(user_id, "RENEWAL", "ev-2", expires=NOW + timedelta(days=60), at=NOW))

    await post(
        client,
        event(user_id, "EXPIRATION", "ev-1", expires=NOW - timedelta(days=1), at=NOW - timedelta(days=2)),
    )

    assert (await plus(client, headers))["expires_at"] == (NOW + timedelta(days=60)).isoformat()


async def test_the_learner_is_found_through_an_alias(client, sender):
    user_id, headers = await signed_in(client, sender)

    await post(
        client, event(user_id, app_user_id="$RCAnonymousID:abc", original_app_user_id="$RCAnonymousID:abc")
    )

    assert (await plus(client, headers))["source"] == "store"


async def test_an_unknown_learner_or_a_test_event_is_stored_and_acknowledged(app, client):
    stranger = "11111111-1111-1111-1111-111111111111"

    unknown = await post(client, event(stranger))
    test = await post(client, event("someone", "TEST", "ev-test"))

    assert unknown.status_code == 200 and test.status_code == 200
    async with app.state.sessionmaker() as session:
        assert await session.scalar(select(func.count()).select_from(BillingEvent)) == 2


async def test_a_purchase_without_an_expiry_grants_nothing(client, sender):
    user_id, headers = await signed_in(client, sender)

    await post(client, event(user_id, "NON_RENEWING_PURCHASE", expires=None))

    assert await plus(client, headers) is None


async def test_a_wrong_secret_is_refused(client, sender):
    user_id, _ = await signed_in(client, sender)

    wrong = await post(client, event(user_id), headers={"Authorization": "Bearer nope"})
    missing = await post(client, event(user_id), headers={})

    assert wrong.status_code == 401 and missing.status_code == 401


async def test_a_body_without_an_event_id_is_a_bad_request(client):
    response = await post(client, {"api_version": "1.0", "event": {"type": "RENEWAL"}})

    assert response.status_code == 400


async def test_a_refund_that_arrives_before_its_purchase_still_ends_plus(client, sender):
    user_id, headers = await signed_in(client, sender)
    refund = event(
        user_id, "CANCELLATION", "ev-2", at=NOW + timedelta(minutes=5), cancel_reason="CUSTOMER_SUPPORT"
    )
    await post(client, refund)

    await post(client, event(user_id))

    assert await plus(client, headers) is None


async def test_an_older_refund_does_not_cancel_a_later_purchase(client, sender):
    user_id, headers = await signed_in(client, sender)
    await post(
        client,
        event(user_id, "CANCELLATION", "ev-0", at=NOW - timedelta(days=60), cancel_reason="CUSTOMER_SUPPORT"),
    )

    await post(client, event(user_id))

    assert (await plus(client, headers))["source"] == "store"


async def test_only_billing_fields_are_stored_not_user_ids(app, client, sender):
    user_id, _ = await signed_in(client, sender)

    await post(client, event(user_id, subscriber_attributes={"$email": {"value": "a@b.kz"}}))

    async with app.state.sessionmaker() as session:
        stored = await session.scalar(select(BillingEvent))
    assert stored.user_id == user_id
    assert "app_user_id" not in stored.payload and "aliases" not in stored.payload
    assert (
        "subscriber_attributes" not in stored.payload and stored.payload["original_transaction_id"] == "otx-1"
    )


async def test_a_purchase_for_a_deleted_learner_grants_nothing(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    async with app.state.sessionmaker() as session:
        await session.execute(update(User).where(User.id == user_id).values(deleted_at=NOW))
        await session.commit()

    response = await post(client, event(user_id))

    assert response.status_code == 200
    async with app.state.sessionmaker() as session:
        assert await session.scalar(select(func.count()).select_from(Entitlement)) == 0
        assert (await session.scalar(select(BillingEvent))).user_id is None


async def test_strange_values_are_stored_without_failing(app, client, sender):
    user_id, headers = await signed_in(client, sender)

    huge = await post(client, event(user_id, expiration_at_ms=10**30))
    nul = await post(client, event(user_id, "RENEWAL", "ev-\u0000-2", product_id="plus\u0000month"))

    assert huge.status_code == 200 and nul.status_code == 200
    assert await plus(client, headers) is not None  # the second event set a real expiry


async def test_an_oversized_body_is_refused(client):
    response = await client.post(URL, content=b"{" + b" " * 70_000 + b"}", headers=AUTH)

    assert response.status_code == 413


class TestSandboxOff:
    @pytest.fixture
    def settings(self, settings):
        return settings.model_copy(update={"revenuecat_accept_sandbox": False})

    async def test_sandbox_purchases_grant_nothing(self, client, sender):
        user_id, headers = await signed_in(client, sender)

        sandbox = await post(client, event(user_id))
        production = await post(
            client, event(user_id, event_id="ev-2", environment="PRODUCTION", original_transaction_id="otx-2")
        )

        assert sandbox.status_code == 200 and production.status_code == 200
        assert (await plus(client, headers))["source"] == "store"
