"""GET /v1/billing/status: plan, VIP, offers and which checkouts exist; `quota` never limits any more."""

from datetime import UTC, datetime, timedelta

from tests.assessment.helpers import signed_in
from tests.billing.helpers import grant_plus, run_at, seed_tasks
from tests.curriculum.done_helpers import make_vip

NOW = datetime(2026, 11, 18, 9, 0, tzinfo=UTC)
OFFERS = [
    {"product": "plus_month", "price_kzt": 2990, "period": "month"},
    {"product": "plus_year", "price_kzt": 17990, "period": "year"},
]


async def test_a_new_learner_is_free_and_the_quota_never_limits(client):
    _, headers = await signed_in(client)

    data = (await client.get("/v1/billing/status", headers=headers)).json()["data"]

    assert data == {
        "plan": "free",
        "plus": None,
        # Sets decide what a learner may start (docs/daily-sets-v1.md); older app builds read this and
        # must never block a mission themselves.
        "quota": {
            "daily_limit": None,
            "used_today": 0,
            "remaining": None,
            "retry_open": False,
            "resets_at": "2026-11-18T19:00:00+00:00",  # midnight in Almaty
        },
        "vip": False,
        "free_sets": 1,
        "store_subscription": False,
        "offers": OFFERS,
        "checkout": {"kaspi": False},
    }


async def test_a_spoken_mission_never_uses_up_the_quota(app, client):
    await seed_tasks(app)
    user_id, headers = await signed_in(client)
    await run_at(app, user_id, NOW - timedelta(hours=1), finished=True)

    quota = (await client.get("/v1/billing/status", headers=headers)).json()["data"]["quota"]

    assert quota["remaining"] is None and quota["retry_open"] is False


async def test_a_vip_learner_is_reported(app, client):
    user_id, headers = await signed_in(client)
    await make_vip(app, user_id)

    data = (await client.get("/v1/billing/status", headers=headers)).json()["data"]

    assert data["vip"] is True


async def test_plus_shows_the_longest_entitlement_and_no_limit(app, client):
    user_id, headers = await signed_in(client)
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


async def test_a_store_subscription_is_reported_even_behind_longer_kaspi_plus(app, client):
    user_id, headers = await signed_in(client)
    await grant_plus(app, user_id, NOW, days=20, source="store")
    await grant_plus(app, user_id, NOW, days=300, source="kaspi", product="plus_year")

    data = (await client.get("/v1/billing/status", headers=headers)).json()["data"]

    assert data["plus"]["source"] == "kaspi" and data["store_subscription"] is True
