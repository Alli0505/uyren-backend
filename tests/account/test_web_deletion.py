"""Deleting an account on the public page, by signing in with Google (no app needed)."""

import re
import uuid
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.modules.account.web import CALLBACK_PATH, COOKIE
from app.modules.identity.models import AuthIdentity, User
from app.modules.identity.social import GOOGLE, SocialVerifier
from app.modules.identity.tokens import AccessTokens
from app.modules.profile.models import LearnerProfile
from tests.identity.social_keys import jwks_transport, token
from tests.sign_in import tokens_for

WEB_ID = "web.apps.googleusercontent.com"
SUBJECT = "google-learner-1"
PAGE = "/legal/en/delete-account"
ALL_LANGS = pytest.mark.parametrize("lang", ["en", "kk", "ru"])


@pytest.fixture
def settings(settings) -> Settings:
    return settings.model_copy(
        update={
            "google_client_ids": (WEB_ID,),
            "google_web_client_id": WEB_ID,
            "public_base_url": "https://test",
            "dev_social_sign_in": False,
        }
    )


@pytest.fixture
def clock(clock):
    clock.now = datetime.now(UTC)  # the signed Google tokens below carry the real time
    return clock


@pytest.fixture
async def web(app, clock):
    app.state.social_verifier = SocialVerifier(
        httpx.AsyncClient(transport=jwks_transport()), (), (WEB_ID,), clock=clock
    )
    # https: the browser sends the `Secure` cookie only there.
    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as browser:
        yield browser


@pytest.fixture
async def learner(app) -> uuid.UUID:
    async with app.state.sessionmaker() as session:
        user = User()
        session.add(user)
        await session.flush()
        session.add(AuthIdentity(user_id=user.id, provider="google", subject=SUBJECT))
        session.add(
            LearnerProfile(user_id=user.id, display_name="<i>Aru</i>", goals=[], updated_at=datetime.now(UTC))
        )
        await session.commit()
        return user.id


async def start(web, lang="en") -> dict[str, str]:
    """Taps the Google button; returns what our page asked Google for."""
    response = await web.get(f"/legal/{lang}/delete-account/google")
    assert response.status_code == 303
    url = urlsplit(response.headers["location"])
    assert (url.scheme, url.netloc, url.path) == ("https", "accounts.google.com", "/o/oauth2/v2/auth")
    return {name: values[0] for name, values in parse_qs(url.query).items()}


async def come_back(web, asked, **changes):
    """Google sends the browser back with a signed token."""
    signed = token(GOOGLE.issuers[0], WEB_ID, sub=changes.pop("sub", SUBJECT), nonce=asked["nonce"])
    form = {"state": asked["state"], "id_token": signed, **changes}
    return await web.post(CALLBACK_PATH, data=form)


def ticket(response) -> str:
    return re.search(r'name="ticket" value="([^"]+)"', response.text)[1]


async def deleted_at(app, user_id):
    async with app.state.sessionmaker() as session:
        return (await session.get(User, user_id)).deleted_at


@ALL_LANGS
async def test_the_page_offers_google_and_still_offers_email(web, lang):
    page = (await web.get(f"/legal/{lang}/delete-account")).text

    assert f'href="/legal/{lang}/delete-account/google"' in page
    assert "mailto:" in page
    assert "<script" not in page


async def test_google_is_asked_only_who_the_person_is(web):
    asked = await start(web)

    assert asked["client_id"] == WEB_ID
    assert asked["scope"] == "openid"  # no name, no email
    assert asked["response_type"] == "id_token" and asked["response_mode"] == "form_post"
    assert asked["redirect_uri"] == f"https://test{CALLBACK_PATH}"
    assert asked["prompt"] == "select_account"


@ALL_LANGS
async def test_signing_in_deletes_nothing_until_confirmed(app, web, learner, lang):
    confirm = await come_back(web, await start(web, lang))

    assert confirm.status_code == 200
    assert f'<html lang="{lang}">' in confirm.text
    assert "&lt;i&gt;Aru&lt;/i&gt;" in confirm.text and "<i>Aru" not in confirm.text
    assert confirm.headers["cache-control"] == "no-store"
    assert await deleted_at(app, learner) is None

    done = await web.post(f"/legal/{lang}/delete-account/confirm", data={"ticket": ticket(confirm)})

    assert done.status_code == 200
    assert await deleted_at(app, learner) is not None
    assert app.state.purge_queue.enqueued == [learner]


async def test_confirming_twice_is_fine_and_erases_once(app, web, learner):
    form = {"ticket": ticket(await come_back(web, await start(web)))}

    first = await web.post(f"{PAGE}/confirm", data=form)
    second = await web.post(f"{PAGE}/confirm", data=form)

    assert first.status_code == second.status_code == 200
    assert app.state.purge_queue.enqueued == [learner]


async def test_a_google_account_without_uyren_gets_a_clear_answer(app, web, learner):
    response = await come_back(web, await start(web), sub="someone-else")

    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")
    assert 'name="ticket"' not in response.text
    assert await deleted_at(app, learner) is None


async def test_an_already_deleted_account_is_not_found_again(web, learner):
    form = {"ticket": ticket(await come_back(web, await start(web)))}
    await web.post(f"{PAGE}/confirm", data=form)

    assert (await come_back(web, await start(web))).status_code == 404


async def test_a_reply_this_browser_did_not_ask_for_is_refused(web, learner):
    asked = await start(web)
    web.cookies.clear()

    assert (await come_back(web, asked)).status_code == 400


async def test_a_stray_post_does_not_break_a_sign_in_in_progress(web, learner):
    asked = await start(web)

    assert (await web.post(CALLBACK_PATH, data={"state": "en.stray"})).status_code == 400
    assert (await come_back(web, asked)).status_code == 200


async def test_a_token_made_for_another_visit_is_refused(web, learner):
    old = await start(web)
    new = await start(web)

    assert (await come_back(web, {**new, "nonce": old["nonce"]})).status_code == 400


async def test_the_reply_can_be_used_once(web, learner):
    asked = await start(web)
    assert (await come_back(web, asked)).status_code == 200

    assert (await come_back(web, asked)).status_code == 400


async def test_cancelling_at_google_returns_to_the_page_in_the_same_language(web):
    asked = await start(web, "kk")

    response = await web.post(CALLBACK_PATH, data={"state": asked["state"], "error": "access_denied"})

    assert response.status_code == 303
    assert response.headers["location"] == "/legal/kk/delete-account"


@pytest.mark.parametrize(
    "body", [b"", b"state=xx", b"state=en.x&id_token=y", b"\xff\xfe", b"a=" + b"b" * 20_000]
)
async def test_a_broken_reply_gets_a_page_not_a_crash(web, body):
    headers = {"content-type": "application/x-www-form-urlencoded"}
    response = await web.post(CALLBACK_PATH, content=body, headers=headers)

    assert response.status_code == 400
    assert response.headers["content-type"].startswith("text/html")


async def test_the_confirmation_runs_out(app, web, learner, clock):
    form = {"ticket": ticket(await come_back(web, await start(web)))}
    clock.advance(minutes=11)

    assert (await web.post(f"{PAGE}/confirm", data=form)).status_code == 400
    assert await deleted_at(app, learner) is None


async def test_the_ticket_and_an_app_token_do_not_stand_in_for_each_other(app, web, learner, settings, clock):
    confirm_ticket = ticket(await come_back(web, await start(web)))
    app_token = AccessTokens(settings, clock).issue(learner)

    me = await web.get("/v1/me", headers={"Authorization": f"Bearer {confirm_ticket}"})
    confirm = await web.post(f"{PAGE}/confirm", data={"ticket": app_token})

    assert me.status_code == 401
    assert confirm.status_code == 400
    assert await deleted_at(app, learner) is None


async def test_too_many_tries_from_one_address_get_a_page(app, web, learner):
    limit = app.state.settings.social_per_ip_per_hour
    for _ in range(limit):
        await come_back(web, await start(web), sub="someone-else")

    response = await come_back(web, await start(web))

    assert response.status_code == 429
    assert response.headers["content-type"].startswith("text/html")


async def test_the_cookie_is_hidden_from_scripts_and_https_only(web):
    cookie = (await web.get(f"{PAGE}/google")).headers["set-cookie"]

    assert cookie.startswith(f"{COOKIE}=")
    # Google posts from its own site, so the cookie must be SameSite=None.
    for part in ("HttpOnly", "Secure", "SameSite=none", "Path=/"):
        assert part in cookie


class TestWithoutAWebClient:
    """Until the owner sets the Google web client id, the page offers email only."""

    @pytest.fixture
    def settings(self, settings) -> Settings:
        return settings.model_copy(update={"google_web_client_id": None, "dev_social_sign_in": True})

    async def test_the_button_is_hidden_and_the_routes_are_closed(self, client):
        await tokens_for(client)

        assert "/delete-account/google" not in (await client.get(PAGE)).text
        assert (await client.get(f"{PAGE}/google")).status_code == 404
        assert (await client.post(CALLBACK_PATH, data={"state": "x"})).status_code == 404
        assert (await client.post(f"{PAGE}/confirm", data={"ticket": "x"})).status_code == 404


def test_the_web_client_must_be_an_accepted_app():
    base = {"_env_file": None, "env": "test"}

    with pytest.raises(ValueError, match="UYREN_GOOGLE_WEB_CLIENT_ID"):
        Settings(**base, google_web_client_id=WEB_ID, google_client_ids=("other",))
    assert Settings(**base, google_web_client_id="").google_web_client_id is None
    assert Settings(**base, google_web_client_id=WEB_ID, google_client_ids=(WEB_ID,)).google_web_client_id
