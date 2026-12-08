"""The learner's profile: name, avatar, bio and goals, filled in during onboarding
(docs/onboarding-topics-v1.md)."""

import asyncio

import pytest
from sqlalchemy import func, select, update

from app.modules.account.purge import purge_user
from app.modules.identity.models import User
from app.modules.mission.runs import AccountClosed
from app.modules.profile.models import LearnerProfile
from app.modules.profile.schemas import ProfileBody
from app.modules.profile.service import save_profile
from tests.assessment.helpers import signed_in

EMPTY = {"display_name": None, "avatar": None, "bio": "", "goals": [], "onboarded": False}
VALID = {"display_name": "Aliya", "avatar": "a3", "bio": "I love tea", "goals": ["travel", "work"]}


async def put(client, headers, **changes):
    return await client.put("/v1/profile", json={**VALID, **changes}, headers=headers)


async def close_account(app, user_id) -> None:
    async with app.state.sessionmaker() as session:
        await session.execute(update(User).where(User.id == user_id).values(deleted_at=app.state.clock()))
        await session.commit()


async def test_a_new_learner_has_an_empty_profile(client):
    _, headers = await signed_in(client)

    response = await client.get("/v1/profile", headers=headers)

    assert response.status_code == 200 and response.json()["data"] == EMPTY


async def test_saving_the_profile_returns_and_stores_it(client):
    _, headers = await signed_in(client)

    saved = await put(client, headers)

    expected = {**VALID, "onboarded": True}
    assert saved.status_code == 200 and saved.json()["data"] == expected
    assert (await client.get("/v1/profile", headers=headers)).json()["data"] == expected


async def test_saving_again_replaces_the_profile_and_keeps_the_onboarding_moment(app, client):
    user_id, headers = await signed_in(client)
    await put(client, headers)
    first_moment = app.state.clock()
    app.state.clock.advance(minutes=10)

    again = await client.put(
        "/v1/profile", json={"display_name": "Ali", "avatar": "a8", "goals": ["exam"]}, headers=headers
    )

    assert again.status_code == 200, again.text
    assert again.json()["data"] == {
        "display_name": "Ali",
        "avatar": "a8",
        "bio": "",
        "goals": ["exam"],
        "onboarded": True,
    }
    async with app.state.sessionmaker() as session:
        row = await session.get(LearnerProfile, user_id)
    assert row.onboarded_at == first_moment and row.updated_at == app.state.clock()


async def test_the_name_is_trimmed_and_inner_spaces_collapse(client):
    _, headers = await signed_in(client)

    saved = await put(client, headers, display_name="  Әлия    Нұр  ", bio="  hello  ")

    assert saved.json()["data"]["display_name"] == "Әлия Нұр"
    assert saved.json()["data"]["bio"] == "hello"


@pytest.mark.parametrize(
    "name",
    ["", "   ", "x" * 41, "Ali\x00ya", "Ali\tya", "Ali\nya", "Ali\x7fya", "!!!", "🙂🙂", "​", None, 7],
)
async def test_bad_names_are_refused(client, name):
    _, headers = await signed_in(client)

    response = await put(client, headers, display_name=name)

    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "validation_error" and error["message"].startswith("display_name")
    assert (await client.get("/v1/profile", headers=headers)).json()["data"] == EMPTY


@pytest.mark.parametrize("name", ["A", "x" * 40, "Ali 2", "7", "Айгүл-Ай", "O'Neil 🙂"])
async def test_good_names_are_accepted(client, name):
    _, headers = await signed_in(client)

    assert (await put(client, headers, display_name=name)).json()["data"]["display_name"] == name


async def test_a_name_is_measured_after_trimming(client):
    _, headers = await signed_in(client)

    saved = await put(client, headers, display_name="  " + "x" * 40 + "  ")

    assert saved.status_code == 200


@pytest.mark.parametrize(
    "avatar", ["A1", "a1 ", "fox\n", "", "fox.png", "түлкі", "a" * 33, "a/b", 1, ["fox"]]
)
async def test_an_avatar_is_a_short_lowercase_id(client, avatar):
    _, headers = await signed_in(client)

    assert (await put(client, headers, avatar=avatar)).status_code == 422


@pytest.mark.parametrize("avatar", ["a3", "fox", "snow_leopard-2", "0", "a" * 32])
async def test_any_avatar_id_the_app_picks_is_kept_and_shown_in_me(client, avatar):
    _, headers = await signed_in(client)

    saved = await put(client, headers, avatar=avatar)

    assert saved.status_code == 200 and saved.json()["data"]["avatar"] == avatar
    me = (await client.get("/v1/me", headers=headers)).json()["data"]
    assert me["profile"]["avatar"] == avatar


@pytest.mark.parametrize("body", [{"avatar": None}, {}])
async def test_a_profile_may_have_no_avatar(client, body):
    _, headers = await signed_in(client)
    await put(client, headers, avatar="fox")
    without = {key: value for key, value in VALID.items() if key != "avatar"}

    saved = await client.put("/v1/profile", json={**without, **body}, headers=headers)

    assert saved.status_code == 200 and saved.json()["data"]["avatar"] is None
    assert (await client.get("/v1/me", headers=headers)).json()["data"]["profile"]["avatar"] is None


@pytest.mark.parametrize("bio", ["x" * 161, "two\nlines", "tab\there", "nul\x00", "sep arated", 5])
async def test_bad_bios_are_refused(client, bio):
    _, headers = await signed_in(client)

    response = await put(client, headers, bio=bio)

    assert response.status_code == 422, response.text
    assert response.json()["error"]["message"].startswith("bio")


async def test_the_longest_bio_fits(client):
    _, headers = await signed_in(client)

    assert (await put(client, headers, bio="ә" * 160)).json()["data"]["bio"] == "ә" * 160


@pytest.mark.parametrize(
    "goals",
    [[], ["work", "study", "travel", "exam"], ["work", "work"], ["fame"], ["Work"], "work", None, [1]],
)
async def test_goals_are_one_to_three_distinct_known_values(client, goals):
    _, headers = await signed_in(client)

    response = await put(client, headers, goals=goals)

    assert response.status_code == 422, response.text
    assert response.json()["error"]["message"].startswith("goals")


async def test_every_known_goal_is_accepted_in_the_order_sent(client):
    _, headers = await signed_in(client)

    for goals in (["work", "study", "travel"], ["exam", "move", "people"], ["self", "culture"]):
        assert (await put(client, headers, goals=goals)).json()["data"]["goals"] == goals


@pytest.mark.parametrize("missing", ["display_name", "goals"])
async def test_name_and_goals_are_required(client, missing):
    _, headers = await signed_in(client)
    body = {key: value for key, value in VALID.items() if key != missing}

    assert (await client.put("/v1/profile", json=body, headers=headers)).status_code == 422


async def test_a_lone_surrogate_is_refused_not_stored(client):
    _, headers = await signed_in(client)

    response = await client.put(
        "/v1/profile",
        content=b'{"display_name": "Ali\\ud800", "avatar": "a1", "goals": ["work"]}',
        headers={**headers, "Content-Type": "application/json"},
    )

    assert response.status_code == 422, response.text


async def test_profiles_are_private_to_their_learner(client):
    _, first = await signed_in(client)
    _, second = await signed_in(client, account="learner-7019998877")

    await put(client, first)

    assert (await client.get("/v1/profile", headers=second)).json()["data"] == EMPTY


async def test_the_profile_needs_a_signed_in_learner(client):
    assert (await client.get("/v1/profile")).status_code == 401
    assert (await client.put("/v1/profile", json=VALID)).status_code == 401


async def test_me_carries_the_profile(client):
    user_id, headers = await signed_in(client)

    before = (await client.get("/v1/me", headers=headers)).json()["data"]
    await put(client, headers)
    after = (await client.get("/v1/me", headers=headers)).json()["data"]

    assert before["profile"] == EMPTY
    assert after["profile"] == {**VALID, "onboarded": True}
    assert after["id"] == str(user_id) and after["phone"] is None and after["consent"]["status"] == "none"
    assert set(after) == {"id", "phone", "consent", "profile"}


async def test_no_profile_is_written_for_a_deleted_learner(app, client):
    user_id, _ = await signed_in(client)
    await close_account(app, user_id)

    async with app.state.sessionmaker() as session:
        with pytest.raises(AccountClosed):
            await save_profile(session, user_id, ProfileBody(**VALID), app.state.clock())
    async with app.state.sessionmaker() as session:
        assert await session.get(LearnerProfile, user_id) is None


async def test_a_write_racing_account_deletion_is_answered_as_signed_out(app, client, monkeypatch):
    user_id, headers = await signed_in(client)

    async def closed(*_args, **_kwargs):
        raise AccountClosed("the learner's account is deleted")

    monkeypatch.setattr("app.modules.profile.api.save_profile", closed)

    response = await put(client, headers)

    assert response.status_code == 401 and response.json()["error"]["code"] == "token_invalid"


async def test_account_deletion_erases_the_profile(app, client):
    user_id, headers = await signed_in(client)
    await put(client, headers)
    await close_account(app, user_id)

    async with app.state.sessionmaker() as session:
        await purge_user(session, user_id, app.state.audio_store, now=app.state.clock())
        left = await session.scalar(
            select(func.count()).select_from(LearnerProfile).where(LearnerProfile.user_id == user_id)
        )

    assert left == 0


async def test_two_saves_at_once_leave_one_row(app, client):
    user_id, headers = await signed_in(client)

    results = await asyncio.gather(
        put(client, headers, display_name="One"), put(client, headers, display_name="Two")
    )

    assert [r.status_code for r in results] == [200, 200]
    async with app.state.sessionmaker() as session:
        count = await session.scalar(select(func.count()).select_from(LearnerProfile))
    assert count == 1


INVISIBLE_CONTROLS = [
    "\u202a", "\u202b", "\u202c", "\u202d", "\u202e",
    "\u2066", "\u2067", "\u2068", "\u2069",
    "\u200b", "\u200c", "\u200e", "\u200f",
    "\u2060", "\ufeff", "\u061c", "\u00ad",
]  # fmt: skip


@pytest.mark.parametrize("char", INVISIBLE_CONTROLS)
async def test_bidi_and_zero_width_controls_are_refused_in_names_and_bios(client, char):
    _, headers = await signed_in(client)

    name = await put(client, headers, display_name=f"Ali{char}ya")
    bio = await put(client, headers, bio=f"I love{char} tea")

    assert name.status_code == 422 and name.json()["error"]["message"].startswith("display_name")
    assert bio.status_code == 422 and bio.json()["error"]["message"].startswith("bio")


async def test_joined_emoji_are_kept(client):
    _, headers = await signed_in(client)
    family = "\U0001f468\u200d\U0001f469\u200d\U0001f467"

    saved = await put(client, headers, display_name=f"Ali {family}", bio=f"We are {family}")

    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["display_name"] == f"Ali {family}"


@pytest.mark.parametrize(
    "name", ["\u3164", "\u115f\u1160", "\uffa0", "\u200d", "\u3164\u200d\u3164", "\u3164 !", "\u0301"]
)
async def test_a_name_that_shows_nothing_is_refused(client, name):
    _, headers = await signed_in(client)

    response = await put(client, headers, display_name=name)

    assert response.status_code == 422, response.text
    assert response.json()["error"]["message"].startswith("display_name")


async def test_text_is_normalised_before_it_is_measured(client):
    _, headers = await signed_in(client)

    saved = await put(client, headers, display_name="e\u0301" * 40, bio="e\u0301" * 160)

    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["display_name"] == "\u00e9" * 40
    assert saved.json()["data"]["bio"] == "\u00e9" * 160


async def test_at_most_two_combining_marks_may_follow_each_other(client):
    _, headers = await signed_in(client)
    mark = "\u0336"  # a strike-through overlay: never composes with its base

    two = await put(client, headers, display_name=f"A{mark * 2}li", bio=f"te{mark * 2}a")
    name = await put(client, headers, display_name=f"A{mark * 3}li")
    bio = await put(client, headers, bio=f"te{mark * 3}a")
    enclosed = await put(client, headers, display_name=f"A{mark}\u20dd{mark}li")

    assert two.status_code == 200, two.text
    assert name.status_code == 422 and name.json()["error"]["message"].startswith("display_name")
    assert bio.status_code == 422 and bio.json()["error"]["message"].startswith("bio")
    assert enclosed.status_code == 422


async def test_whitespace_runs_in_a_bio_become_single_spaces(client):
    _, headers = await signed_in(client)

    saved = await put(client, headers, bio=" I  love \u00a0\u2003 tea\u3000 ")

    assert saved.json()["data"]["bio"] == "I love tea"


async def test_a_bio_is_measured_after_its_spaces_collapse(client):
    _, headers = await signed_in(client)

    fits = await put(client, headers, bio="x" * 80 + " \u00a0  " + "x" * 79 + "   ")
    too_long = await put(client, headers, bio="x" * 80 + "  " + "x" * 80)

    assert fits.status_code == 200 and len(fits.json()["data"]["bio"]) == 160
    assert too_long.status_code == 422
