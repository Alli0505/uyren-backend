"""Firebase values reach the rules they control, and an outage changes nothing (docs/remote-config-v1.md)."""

import json
import uuid

import pytest
from sqlalchemy.exc import OperationalError

from app.modules.remote.firebase import RemoteConfigUnavailable, Template
from app.modules.remote.service import refresh, remote_values
from app.worker import refresh_remote_config
from tests.beta.helpers import beta_on, sign_up
from tests.curriculum.done_helpers import learner, make_vip
from tests.curriculum.sets_helpers import seed_sets

WRITING = {"X-Uyren-Kinds": "writing"}


class Source:
    def __init__(self, **values: str) -> None:
        self.values = values
        self.down = False

    async def fetch(self) -> Template:
        if self.down:
            raise RemoteConfigUnavailable("down")
        return Template(version="1", values=self.values)


async def publish(app, **values: str) -> str:
    async with app.state.sessionmaker() as session:
        return await refresh(session, Source(**values), app.state.clock(), app.state.settings.jwt_secret)


async def is_vip(client, auth) -> bool:
    return (await client.get("/v1/billing/status", headers=auth)).json()["data"]["vip"]


async def locks(client, auth) -> list:
    path = await client.get("/v1/path?level=A1", headers={**auth, **WRITING})
    return [unit["lock"] for unit in path.json()["data"]["units"]]


async def test_a_listed_learner_is_vip_until_removed(app, client):
    await seed_sets(app, {"A1": 3})
    user_id, auth = await learner(client)
    _, other = await learner(client, "learner-remote-other-1234")

    await publish(app, vip_users=json.dumps({str(user_id): "owner"}))

    assert await is_vip(client, auth) and not await is_vip(client, other)
    assert await locks(client, auth) == [None, None, None]
    assert (await client.get("/v1/dev/flags", headers=auth)).json()["data"]["vip"] is True
    await publish(app, vip_users="{}")
    assert not await is_vip(client, auth)


async def test_the_server_script_flag_is_not_undone_by_firebase(app, client):
    user_id, auth = await learner(client)
    await make_vip(app, user_id)

    await publish(app, vip_users="[]")

    assert await is_vip(client, auth)


async def test_free_sets_opens_more_sets_without_plus(app, client):
    await seed_sets(app, {"A1": 3})
    _, auth = await learner(client)
    assert await locks(client, auth) == [None, "plus", "plus"]

    await publish(app, free_sets="2")

    assert await locks(client, auth) == [None, None, "plus"]
    assert (await client.get("/v1/billing/status", headers=auth)).json()["data"]["free_sets"] == 2


async def test_closing_new_accounts_keeps_learners_in(app, client):
    await sign_up(client, "learner-remote-old-1234")
    await publish(app, new_accounts="false")

    refused = await sign_up(client, "learner-remote-new-1234")
    back = await sign_up(client, "learner-remote-old-1234")

    assert refused.status_code == 503 and refused.json()["error"]["code"] == "signup_unavailable"
    assert back.status_code == 200


async def test_invite_only_comes_before_the_setting(app, client):
    await publish(app, invite_only="true")
    asked = await sign_up(client, "learner-remote-one-1234")
    beta_on(app)
    await publish(app, invite_only="false")
    free = await sign_up(client, "learner-remote-one-1234")

    assert asked.json()["error"]["code"] == "invite_required" and free.status_code == 200


async def test_the_daily_speaking_limit_is_remote(app):
    someone = uuid.uuid4()
    await publish(app, daily_audio_minutes="5")
    assert await app.state.mission_guards.audio_left_s(someone) == 5 * 60

    await publish(app)

    assert await app.state.mission_guards.audio_left_s(someone) == app.state.settings.daily_audio_minutes * 60


async def test_a_database_error_leaves_the_configured_speaking_limit(app, monkeypatch):
    def broken():
        raise OperationalError("select", {}, Exception("down"))

    monkeypatch.setattr(app.state, "sessionmaker", broken)

    left = await app.state.mission_guards.audio_left_s(uuid.uuid4())

    assert left == app.state.settings.daily_audio_minutes * 60


async def test_an_outage_keeps_the_last_values(app):
    source = Source(free_sets="4")
    ctx = {
        "remote_source": source,
        "sessionmaker": app.state.sessionmaker,
        "clock": app.state.clock,
        "email_secret": app.state.settings.jwt_secret,
    }

    first, again = await refresh_remote_config(ctx), await refresh_remote_config(ctx)
    source.down = True
    down = await refresh_remote_config(ctx)

    assert (first, again, down) == ("changed", "same", "unavailable")
    async with app.state.sessionmaker() as session:
        assert (await remote_values(session)).free_sets == 4


@pytest.mark.parametrize("ctx", [{"remote_source": None}])
async def test_without_a_service_account_the_job_does_nothing(ctx):
    assert await refresh_remote_config(ctx) == "off"
