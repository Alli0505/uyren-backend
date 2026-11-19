"""Purge erases Plus and store webhook events but keeps Kaspi orders; prod refuses the dev checkout."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select, update

from app.core.config import Settings
from app.modules.account.purge import purge_user
from app.modules.billing.models import BillingEvent, CheckoutOrder, Entitlement
from app.modules.identity.models import User
from tests.assessment.helpers import signed_in
from tests.billing.helpers import grant_plus

NOW = datetime(2026, 11, 18, 9, 0, tzinfo=UTC)


async def count(session, model, user_id):
    return await session.scalar(select(func.count()).select_from(model).where(model.user_id == user_id))


async def test_purge_erases_plus_and_store_events_but_keeps_kaspi_orders(app, client, sender):
    user_id, _ = await signed_in(client, sender)
    await grant_plus(app, user_id, NOW)
    async with app.state.sessionmaker() as session:
        session.add(
            BillingEvent(
                source="revenuecat",
                event_id="e1",
                type="RENEWAL",
                user_id=user_id,
                received_at=NOW,
                payload={"id": "e1"},
            )
        )
        session.add(
            CheckoutOrder(
                user_id=user_id,
                product="plus_month",
                amount_kzt=2990,
                provider="dev",
                status="paid",
                created_at=NOW,
                paid_at=NOW,
            )
        )
        await session.execute(update(User).where(User.id == user_id).values(deleted_at=NOW))
        await session.commit()

    async with app.state.sessionmaker() as session:
        await purge_user(session, user_id, app.state.audio_store, now=NOW)

    async with app.state.sessionmaker() as session:
        assert await count(session, Entitlement, user_id) == 0
        assert await count(session, BillingEvent, user_id) == 0
        assert await count(session, CheckoutOrder, user_id) == 1


def prod(**overrides) -> Settings:
    base = {"_env_file": None, "env": "prod", "jwt_secret": "j" * 40, "otp_pepper": "p" * 40}
    return Settings(**{**base, **overrides})


def test_prod_refuses_the_development_checkout():
    with pytest.raises(ValidationError, match="checkout"):
        prod(checkout_provider="dev")


def test_prod_accepts_no_checkout_provider():
    assert prod().checkout_provider == "none"


def test_an_empty_webhook_secret_means_the_webhook_is_off():
    settings = Settings(_env_file=None, env="test", revenuecat_webhook_secret="  ")

    assert settings.revenuecat_webhook_secret is None


def test_prod_refuses_a_short_webhook_secret():
    with pytest.raises(ValidationError, match="REVENUECAT"):
        prod(revenuecat_webhook_secret="short")
