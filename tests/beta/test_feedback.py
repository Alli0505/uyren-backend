"""`POST /v1/feedback` (docs/beta-v1.md)."""

import uuid

import pytest
from sqlalchemy import select

from app.modules.account.purge import purge_user
from app.modules.beta.models import Feedback
from app.modules.identity.models import User
from tests.assessment.helpers import GOOD, finished_run, signed_in
from tests.ops.helpers import value

BODY = {
    "text": "  Dana is great  ",
    "rating": 5,
    "screen": "/home/today",
    "app_version": "1.0.0+7",
    "platform": "ios",
}


async def rows(app):
    async with app.state.sessionmaker() as session:
        return (await session.scalars(select(Feedback))).all()


async def test_feedback_is_stored_for_the_learner(app, client, sender):
    user_id, headers = await signed_in(client, sender)
    run_id = await finished_run(app, user_id, GOOD)

    response = await client.post("/v1/feedback", json={**BODY, "run_id": str(run_id)}, headers=headers)

    assert response.status_code == 201
    [row] = await rows(app)
    assert response.json()["data"] == {"id": str(row.id)}
    assert (row.user_id, row.text, row.rating, row.screen) == (user_id, "Dana is great", 5, "/home/today")
    assert (row.app_version, row.platform, row.run_id) == ("1.0.0+7", "ios", run_id)
    assert row.created_at == app.state.clock()


async def test_rating_and_run_are_optional(client, sender):
    _, headers = await signed_in(client, sender)
    body = {k: v for k, v in BODY.items() if k != "rating"}

    response = await client.post(
        "/v1/feedback", json={**body, "rating": None, "run_id": None}, headers=headers
    )

    assert response.status_code == 201


@pytest.mark.parametrize(
    "change",
    [
        {"text": "   "},
        {"text": "x" * 2001},
        {"rating": 0},
        {"rating": 6},
        {"screen": "s" * 65},
        {"platform": "web"},
        {"app_version": ""},
    ],
)
async def test_bad_feedback_is_a_validation_error(client, sender, change):
    _, headers = await signed_in(client, sender)

    response = await client.post("/v1/feedback", json={**BODY, **change}, headers=headers)

    assert response.status_code == 422 and response.json()["error"]["code"] == "validation_error"


async def test_someone_elses_run_is_not_found(app, client, sender):
    other, _ = await signed_in(client, sender, "+77017654321")
    run_id = await finished_run(app, other, GOOD)
    _, headers = await signed_in(client, sender)

    theirs = await client.post("/v1/feedback", json={**BODY, "run_id": str(run_id)}, headers=headers)
    missing = await client.post("/v1/feedback", json={**BODY, "run_id": str(uuid.uuid4())}, headers=headers)

    assert theirs.status_code == 404 and missing.status_code == 404
    assert await rows(app) == []


async def test_feedback_needs_sign_in(client):
    assert (await client.post("/v1/feedback", json=BODY)).status_code == 401


async def test_feedback_is_limited_per_learner_per_day(app, client, sender):
    _, headers = await signed_in(client, sender)
    app.state.settings = app.state.settings.model_copy(update={"feedback_per_user_per_day": 2})

    statuses = [(await client.post("/v1/feedback", json=BODY, headers=headers)).status_code for _ in range(3)]

    assert statuses == [201, 201, 429]


async def test_received_feedback_is_counted(client, sender):
    _, headers = await signed_in(client, sender)
    await client.post("/v1/feedback", json=BODY, headers=headers)

    text = (await client.get("/metrics")).text

    assert value(text, "uyren_feedback_received_total", platform="ios") == 1


async def test_deleting_the_account_erases_feedback_and_the_invite_link(app, client, sender, clock):
    from app.modules.beta.models import InviteUse
    from tests.beta.helpers import beta_on, invite, request_code, verify

    beta_on(app)
    granted = await invite(app)
    phone = "+77015550000"
    created = await verify(client, phone, await request_code(client, sender, phone), invite_code=granted.code)
    user_id = uuid.UUID(created.json()["data"]["user"]["id"])
    headers = {"Authorization": f"Bearer {created.json()['data']['access_token']}"}
    await client.post("/v1/feedback", json=BODY, headers=headers)
    async with app.state.sessionmaker() as session:
        user = await session.get(User, user_id)
        user.deleted_at = clock()
        await session.commit()
        await purge_user(session, user_id, app.state.audio_store, clock())

    assert await rows(app) == []
    async with app.state.sessionmaker() as session:
        assert (await session.scalars(select(InviteUse))).all() == []
