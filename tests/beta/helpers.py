"""Invites and beta mode for tests."""

from datetime import timedelta

from app.modules.beta.invites import create_invite
from tests.sign_in import sign_in


def beta_on(app, **more) -> None:
    app.state.settings = app.state.settings.model_copy(update={"beta_mode": True, **more})


async def invite(app, uses=1, days=30, note=None, now=None):
    async with app.state.sessionmaker() as session:
        return await create_invite(session, uses=uses, days=days, note=note, now=now or app.state.clock())


async def expired_invite(app):
    return await invite(app, now=app.state.clock() - timedelta(days=31))


async def sign_up(client, account, invite_code=None):
    """One sign-in attempt for `account` (a new learner in most tests); the raw response."""
    return await sign_in(client, account, invite_code)
