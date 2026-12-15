"""Dev controls (docs/dev-flags-v1.md): on test servers a learner may open everything for themselves."""

import pytest
from sqlalchemy import select, update

from app.core.config import Settings
from app.core.db import make_sessionmaker
from app.modules.curriculum.gate import DbQuotaGate
from app.modules.identity.models import User
from tests.conftest import TEST_DB_URL
from tests.curriculum.done_helpers import learner, make_vip
from tests.curriculum.sets_helpers import seed_sets, set_missions
from tests.prod_settings import PROD

FLAGS = "/v1/dev/flags"
WRITING = {"X-Uyren-Kinds": "writing"}


async def _flags(client, auth) -> dict:
    response = await client.get(FLAGS, headers=auth)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _open_all(client, auth, on: bool = True) -> dict:
    response = await client.put(FLAGS, json={"open_all": on}, headers=auth)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _stored(app, user_id) -> tuple[bool, bool]:
    async with app.state.sessionmaker() as session:
        row = (await session.execute(select(User.vip, User.dev_open).where(User.id == user_id))).one()
    return row.vip, row.dev_open


def _as_prod(app, settings: Settings) -> None:
    """The same app and database, as a production server sees them."""
    prod = Settings(**{**PROD, "database_url": TEST_DB_URL, "jwt_secret": settings.jwt_secret})
    app.state.settings = prod
    app.state.sessionmaker = make_sessionmaker(app.state.engine, honour_dev_flags=False)


async def test_flags_start_off(client):
    _, auth = await learner(client)

    assert await _flags(client, auth) == {"open_all": False, "vip": False, "env": "test"}


async def test_open_all_round_trip(app, client):
    user_id, auth = await learner(client)

    on = await _open_all(client, auth)
    read = await _flags(client, auth)
    off = await _open_all(client, auth, on=False)

    assert on == read == {"open_all": True, "vip": False, "env": "test"}
    assert off["open_all"] is False
    assert await _stored(app, user_id) == (False, False)


async def test_the_flag_is_the_callers_own(app, client):
    user_id, auth = await learner(client)
    other_id, _ = await learner(client, "learner-7019876543")

    await _open_all(client, auth)

    assert await _stored(app, user_id) == (False, True)
    assert await _stored(app, other_id) == (False, False)


async def test_the_vip_list_is_untouched(app, client):
    user_id, auth = await learner(client)
    await make_vip(app, user_id)

    await _open_all(client, auth)
    off = await _open_all(client, auth, on=False)

    assert off == {"open_all": False, "vip": True, "env": "test"}
    assert await _stored(app, user_id) == (True, False)


async def test_a_body_without_the_flag_is_refused(client):
    _, auth = await learner(client)

    response = await client.put(FLAGS, json={}, headers=auth)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


async def test_flags_need_a_signed_in_learner(client):
    response = await client.get(FLAGS)

    assert response.status_code == 401


async def test_a_deleted_account_is_refused(app, client):
    user_id, auth = await learner(client)
    async with app.state.sessionmaker() as session:
        await session.execute(update(User).where(User.id == user_id).values(deleted_at=app.state.clock()))
        await session.commit()

    response = await client.put(FLAGS, json={"open_all": True}, headers=auth)

    assert response.status_code == 401
    assert (await _stored(app, user_id))[1] is False


async def test_open_all_opens_every_set(app, client):
    await seed_sets(app, {"A1": 3})
    user_id, auth = await learner(client)
    *_, third = await set_missions(app)
    gate = DbQuotaGate(app.state.sessionmaker, app.state.clock)
    assert await gate.allows(user_id, third[5].tilmate_task_id) is False

    await _open_all(client, auth)
    path = (await client.get("/v1/path?level=A1", headers={**auth, **WRITING})).json()["data"]

    assert await gate.allows(user_id, third[5].tilmate_task_id) is True
    assert [u["open"] for u in path["units"]] == [True, True, True]
    assert [u["lock"] for u in path["units"]] == [None, None, None]


async def test_open_all_lets_the_level_be_chosen_again(client):
    _, auth = await learner(client)
    await client.put("/v1/level", json={"level": "B1"}, headers=auth)
    refused = await client.put("/v1/level", json={"level": "A2"}, headers=auth)

    await _open_all(client, auth)
    chosen = await client.put("/v1/level", json={"level": "A2"}, headers=auth)

    assert refused.status_code == 409
    assert chosen.status_code == 200
    data = chosen.json()["data"]
    assert (data["level"], data["can_choose"]) == ("A2", True)


async def test_billing_reports_the_open_everything_in_effect(client):
    _, auth = await learner(client)

    await _open_all(client, auth)
    status = (await client.get("/v1/billing/status", headers=auth)).json()["data"]

    assert status["vip"] is True


@pytest.mark.parametrize("method", ["GET", "PUT"])
async def test_flags_do_not_exist_in_prod(app, client, settings, method):
    _, auth = await learner(client)
    _as_prod(app, settings)

    signed_in = await client.request(method, FLAGS, json={"open_all": True}, headers=auth)
    anonymous = await client.request(method, FLAGS, json={"open_all": True})

    for response in (signed_in, anonymous):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"


async def test_a_stored_flag_opens_nothing_in_prod(app, client, settings):
    await seed_sets(app, {"A1": 3})
    user_id, auth = await learner(client)
    *_, third = await set_missions(app)
    await _open_all(client, auth)
    _as_prod(app, settings)
    gate = DbQuotaGate(app.state.sessionmaker, app.state.clock)

    path = (await client.get("/v1/path?level=A1", headers={**auth, **WRITING})).json()["data"]
    status = (await client.get("/v1/billing/status", headers=auth)).json()["data"]

    assert await gate.allows(user_id, third[5].tilmate_task_id) is False
    assert path["units"][2]["open"] is False
    assert status["vip"] is False
