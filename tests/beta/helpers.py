"""Invites and beta mode for tests."""

from datetime import timedelta

from app.modules.beta.invites import create_invite


def beta_on(app, **more) -> None:
    app.state.settings = app.state.settings.model_copy(update={"beta_mode": True, **more})


async def invite(app, uses=1, days=30, note=None, now=None):
    async with app.state.sessionmaker() as session:
        return await create_invite(session, uses=uses, days=days, note=note, now=now or app.state.clock())


async def expired_invite(app):
    return await invite(app, now=app.state.clock() - timedelta(days=31))


async def request_code(client, sender, phone) -> str:
    response = await client.post("/v1/auth/otp/request", json={"phone": phone})
    assert response.status_code == 202, response.text
    return sender.last_code(phone)


async def verify(client, phone, code, invite_code=None):
    body = {"phone": phone, "code": code}
    if invite_code is not None:
        body["invite_code"] = invite_code
    return await client.post("/v1/auth/otp/verify", json=body)
