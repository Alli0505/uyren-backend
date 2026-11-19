"""Devices and reminder settings (docs/reminders-v1.md)."""

import asyncio

import pytest
from sqlalchemy import select, update

from app.modules.identity.models import User
from app.modules.mission.runs import AccountClosed
from app.modules.reminders import service
from app.modules.reminders.models import PushDevice
from tests.assessment.helpers import signed_in
from tests.reminders.helpers import PHONES, learner_with_device
from tests.review.helpers import fresh_headers


async def devices(app):
    async with app.state.sessionmaker() as session:
        return (await session.scalars(select(PushDevice).order_by(PushDevice.created_at))).all()


async def test_a_device_is_registered(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender, token="abc", platform="android", lang="ru")

    [device] = await devices(app)

    assert (device.user_id, device.token, device.platform, device.lang) == (user_id, "abc", "android", "ru")
    assert device.disabled_at is None and device.last_seen_at == app.state.clock()


async def test_registering_again_refreshes_the_device_and_enables_it(app, client, sender):
    user_id, headers = await learner_with_device(app, client, sender, token="abc")
    async with app.state.sessionmaker() as session:
        await session.execute(update(PushDevice).values(disabled_at=app.state.clock()))
        await session.commit()
    app.state.clock.advance(minutes=5)

    body = {"token": "abc", "platform": "android", "lang": "ru"}
    await client.put("/v1/devices", json=body, headers=fresh_headers(app, user_id))

    [device] = await devices(app)
    assert device.lang == "ru" and device.disabled_at is None and device.last_seen_at == app.state.clock()


async def test_a_token_moves_to_the_account_that_registers_it_last(app, client, sender):
    await learner_with_device(app, client, sender, PHONES[0], token="shared")
    other, _ = await learner_with_device(app, client, sender, PHONES[1], token="shared")

    [device] = await devices(app)

    assert device.user_id == other


async def test_at_most_five_devices_and_the_least_recently_seen_goes(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender, token="t0")
    for i in range(1, 6):
        app.state.clock.advance(minutes=1)
        body = {"token": f"t{i}", "platform": "android", "lang": "kk"}
        await client.put("/v1/devices", json=body, headers=fresh_headers(app, user_id))

    tokens = {d.token for d in await devices(app)}

    assert tokens == {"t1", "t2", "t3", "t4", "t5"}


async def test_another_learners_devices_do_not_count_towards_the_cap(app, client, sender):
    await learner_with_device(app, client, sender, PHONES[0], token="mine")
    user_id, _ = await learner_with_device(app, client, sender, PHONES[1], token="o0")
    for i in range(1, 5):
        body = {"token": f"o{i}", "platform": "android", "lang": "kk"}
        await client.put("/v1/devices", json=body, headers=fresh_headers(app, user_id))

    assert len(await devices(app)) == 6


@pytest.mark.parametrize(
    "body",
    [
        {"token": "", "platform": "ios", "lang": "kk"},
        {"token": "x" * 513, "platform": "ios", "lang": "kk"},
        {"token": "abc", "platform": "web", "lang": "kk"},
        {"token": "abc", "platform": "ios", "lang": "en"},
        {"platform": "ios", "lang": "kk"},
        {"token": "abc", "platform": "ios", "lang": "kk"},  # APNs tokens are hex
        {"token": "g" * 64, "platform": "ios", "lang": "kk"},
        {"token": "a" * 63, "platform": "ios", "lang": "kk"},
        {"token": "a" * 201, "platform": "ios", "lang": "kk"},
        {"token": "has space", "platform": "android", "lang": "kk"},
        {"token": "../../x", "platform": "android", "lang": "kk"},
        {"token": "x" * 513, "platform": "android", "lang": "kk"},
    ],
)
async def test_bad_device_bodies_are_refused(client, sender, body):
    _, headers = await signed_in(client, sender)

    response = await client.put("/v1/devices", json=body, headers=headers)

    assert response.status_code == 422 and response.json()["error"]["code"] == "validation_error"


async def test_unregister_removes_only_the_learners_own_token(app, client, sender):
    await learner_with_device(app, client, sender, PHONES[0], token="theirs")
    user_id, headers = await learner_with_device(app, client, sender, PHONES[1], token="mine")

    for token in ("theirs", "mine", "unknown"):
        response = await client.post("/v1/devices/unregister", json={"token": token}, headers=headers)
        assert response.status_code == 204

    assert [d.token for d in await devices(app)] == ["theirs"]


async def test_devices_need_a_signed_in_learner(client):
    body = {"token": "abc", "platform": "android", "lang": "kk"}
    assert (await client.put("/v1/devices", json=body)).status_code == 401
    assert (await client.post("/v1/devices/unregister", json={"token": "abc"})).status_code == 401
    assert (await client.get("/v1/reminders")).status_code == 401


async def test_reminder_defaults_for_a_new_learner(client, sender):
    _, headers = await signed_in(client, sender)

    response = await client.get("/v1/reminders", headers=headers)

    assert response.json() == {"success": True, "data": {"enabled": True, "hour": 19}, "error": None}


async def test_a_learner_changes_the_reminder(client, sender):
    _, headers = await signed_in(client, sender)

    put = await client.put("/v1/reminders", json={"enabled": False, "hour": 8}, headers=headers)
    again = await client.put("/v1/reminders", json={"enabled": True, "hour": 21}, headers=headers)

    assert put.json()["data"] == {"enabled": False, "hour": 8}
    assert again.json()["data"] == {"enabled": True, "hour": 21}
    assert (await client.get("/v1/reminders", headers=headers)).json()["data"] == {
        "enabled": True,
        "hour": 21,
    }


@pytest.mark.parametrize("hour", [7, 22, 0, -1, 24])
async def test_night_hours_are_refused(client, sender, hour):
    _, headers = await signed_in(client, sender)

    response = await client.put("/v1/reminders", json={"enabled": True, "hour": hour}, headers=headers)

    assert response.status_code == 422


async def test_nothing_is_written_for_a_deleted_learner(app, client, sender):
    user_id, _ = await signed_in(client, sender)
    async with app.state.sessionmaker() as session:
        await session.execute(update(User).where(User.id == user_id).values(deleted_at=app.state.clock()))
        await session.commit()
        now = app.state.clock()
        with pytest.raises(AccountClosed):
            await service.register_device(session, user_id, "abc", "ios", "kk", now)
        with pytest.raises(AccountClosed):
            await service.save_settings(session, user_id, True, 9, now)


async def test_a_learner_deleted_mid_request_gets_signed_out(app, client, sender, monkeypatch):
    _, headers = await signed_in(client, sender)

    async def closed(*_args, **_kwargs):
        raise AccountClosed("deleted")

    monkeypatch.setattr(service, "lock_live_learner", closed)
    body = {"token": "abc", "platform": "android", "lang": "kk"}

    device = await client.put("/v1/devices", json=body, headers=headers)
    settings = await client.put("/v1/reminders", json={"enabled": True, "hour": 9}, headers=headers)

    assert device.status_code == settings.status_code == 401
    assert device.json()["error"]["code"] == "token_invalid"


async def test_last_seen_orders_the_cap_not_creation(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender, token="old")
    for i in range(1, 5):
        app.state.clock.advance(minutes=1)
        body = {"token": f"t{i}", "platform": "android", "lang": "kk"}
        await client.put("/v1/devices", json=body, headers=fresh_headers(app, user_id))
    app.state.clock.advance(minutes=1)
    refresh = {"token": "old", "platform": "android", "lang": "kk"}
    await client.put("/v1/devices", json=refresh, headers=fresh_headers(app, user_id))
    app.state.clock.advance(minutes=1)
    new = {"token": "t5", "platform": "android", "lang": "kk"}
    await client.put("/v1/devices", json=new, headers=fresh_headers(app, user_id))

    tokens = {d.token for d in await devices(app)}

    assert tokens == {"old", "t2", "t3", "t4", "t5"}


@pytest.mark.parametrize(
    ("token", "platform"),
    [
        ("a1" * 32, "ios"),
        ("AB" * 50, "ios"),
        ("fcm_Token-1:APA91b" + "x" * 140, "android"),
    ],
)
async def test_well_formed_tokens_are_accepted(client, sender, token, platform):
    _, headers = await signed_in(client, sender)

    body = {"token": token, "platform": platform, "lang": "kk"}

    assert (await client.put("/v1/devices", json=body, headers=headers)).status_code == 204


async def test_the_cap_holds_under_concurrent_registration(app, client, sender):
    user_id, _ = await signed_in(client, sender)

    async def register(i: int) -> None:
        async with app.state.sessionmaker() as session:
            await service.register_device(session, user_id, f"c{i}", "android", "kk", app.state.clock())

    await asyncio.gather(*(register(i) for i in range(12)))

    assert len(await devices(app)) == service.MAX_DEVICES


async def test_disabled_devices_are_pruned_before_the_cap(app, client, sender):
    user_id, _ = await learner_with_device(app, client, sender, token="dead")
    for i in range(1, 5):
        app.state.clock.advance(minutes=1)
        body = {"token": f"t{i}", "platform": "android", "lang": "kk"}
        await client.put("/v1/devices", json=body, headers=fresh_headers(app, user_id))
    async with app.state.sessionmaker() as session:
        await session.execute(
            update(PushDevice).where(PushDevice.token == "t1").values(disabled_at=app.state.clock())
        )
        await session.commit()
    app.state.clock.advance(minutes=1)

    body = {"token": "t5", "platform": "android", "lang": "kk"}
    await client.put("/v1/devices", json=body, headers=fresh_headers(app, user_id))

    assert {d.token for d in await devices(app)} == {"dead", "t2", "t3", "t4", "t5"}
