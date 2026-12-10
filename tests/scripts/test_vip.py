"""The VIP admin script (`python -m scripts.vip`)."""

import uuid

import pytest

from app.modules.identity.models import User
from scripts.vip import parse_args, set_vip, vip_ids
from tests.curriculum.done_helpers import learner


async def test_vip_script_sets_and_clears_the_flag(app, client):
    user_id, _ = await learner(client)
    assert await set_vip(app.state.sessionmaker, user_id, on=True) is True
    assert await vip_ids(app.state.sessionmaker) == [user_id]
    async with app.state.sessionmaker() as session:
        assert (await session.get(User, user_id)).vip is True
    assert await set_vip(app.state.sessionmaker, user_id, on=False) is True
    assert await vip_ids(app.state.sessionmaker) == []


async def test_an_unknown_learner_is_reported(app):
    assert await set_vip(app.state.sessionmaker, uuid.uuid4(), on=True) is False


def test_arguments():
    user = str(uuid.uuid4())
    args = parse_args([user, "--off"])
    assert (str(args.user), args.off, args.allow_remote) == (user, True, False)
    assert parse_args(["list"]).user == "list"
    with pytest.raises(SystemExit):
        parse_args(["not-a-uuid"])
