"""GET /v1/billing/status: plan, today's quota, offers and which checkouts exist."""

from datetime import UTC, datetime, timedelta

from tests.assessment.helpers import signed_in
from tests.billing.helpers import grant_plus, run_at, seed_tasks

NOW = datetime(2026, 11, 18, 9, 0, tzinfo=UTC)
OFFERS = [
    {"product": "plus_month", "price_kzt": 2990, "period": "month"},
    {"product": "plus_year", "price_kzt": 17990, "period": "year"},
]


async def test_a_new_learner_is_free_with_one_mission_left_today(client, sender):
    _, headers = await signed_in(client, sender)

    data = (await client.get("/v1/billing/status", headers=headers)).json()["data"]

    assert data == {
        "plan": "free",
        "plus": None,
        "quota": {
            "daily_limit": 1,
            "used_today": 0,
            "remaining": 1,
            "retry_open": False,
            "resets_at": "2026-11-18T19:00:00+00:00",  # midnight in Almaty
        },
        "store_subscription": False,
        "offers": OFFERS,
        "checkout": {"kaspi": False},
    }


async def test_a_spoken_mission_uses_the_quota(app, client, sender):
    await seed_tasks(app)
    user_id, headers = await signed_in(client, sender)
    await run_at(app, user_id, NOW - timedelta(hours=1), finished=True)

    quota = (await client.get("/v1/billing/status", headers=headers)).json()["data"]["quota"]

    assert quota["used_today"] == 1 and quota["remaining"] == 0


async def test_plus_shows_the_longest_entitlement_and_no_limit(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    await grant_plus(app, user_id, NOW, days=10, source="kaspi")
    await grant_plus(app, user_id, NOW, days=300, source="store", product="plus_year")

    data = (await client.get("/v1/billing/status", headers=headers)).json()["data"]

    assert data["plan"] == "plus"
    assert data["plus"] == {
        "source": "store",
        "product": "plus_year",
        "expires_at": "2027-09-14T09:00:00+00:00",
    }
    assert data["quota"]["daily_limit"] is None and data["quota"]["remaining"] is None


async def test_status_needs_sign_in(client):
    response = await client.get("/v1/billing/status")

    assert response.status_code == 401


async def test_a_cut_off_mission_leaves_a_retry_open(app, client, sender):
    await seed_tasks(app)
    user_id, headers = await signed_in(client, sender)
    await run_at(app, user_id, NOW - timedelta(minutes=5))  # spoken, not finished

    quota = (await client.get("/v1/billing/status", headers=headers)).json()["data"]["quota"]

    assert quota["remaining"] == 0 and quota["retry_open"] is True


async def test_a_store_subscription_is_reported_even_behind_longer_kaspi_plus(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    await grant_plus(app, user_id, NOW, days=20, source="store")
    await grant_plus(app, user_id, NOW, days=300, source="kaspi", product="plus_year")

    data = (await client.get("/v1/billing/status", headers=headers)).json()["data"]

    assert data["plus"]["source"] == "kaspi" and data["store_subscription"] is True
