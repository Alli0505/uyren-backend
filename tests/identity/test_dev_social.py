"""Dev sign-in (UYREN_DEV_SOCIAL_SIGN_IN): `dev:<id>` stands in for a Google/Apple token on a laptop."""

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.modules.identity.social import SocialVerifier
from tests.prod_settings import PROD


def install_verifier(app, accept_dev_tokens):
    app.state.social_verifier = SocialVerifier(
        httpx.AsyncClient(),
        apple_client_ids=(),
        google_client_ids=(),
        clock=app.state.clock,
        accept_dev_tokens=accept_dev_tokens,
    )


def dev_body(account="dev-account-0001", provider="google"):
    return {"provider": provider, "id_token": f"dev:{account}"}


async def test_a_dev_token_signs_in_the_same_learner_each_time(app, client):
    install_verifier(app, accept_dev_tokens=True)

    first = (await client.post("/v1/auth/social", json=dev_body())).json()["data"]
    second = (await client.post("/v1/auth/social", json=dev_body())).json()["data"]

    assert first["user"]["is_new"] is True and first["user"]["phone"] is None
    assert second["user"]["is_new"] is False and second["user"]["id"] == first["user"]["id"]


async def test_different_dev_accounts_are_different_learners(app, client):
    install_verifier(app, accept_dev_tokens=True)

    a = (await client.post("/v1/auth/social", json=dev_body("dev-account-aaaa"))).json()["data"]
    b = (await client.post("/v1/auth/social", json=dev_body("dev-account-bbbb"))).json()["data"]

    assert a["user"]["id"] != b["user"]["id"]


@pytest.mark.parametrize("account", ["short", "has spaces in it!", "x" * 65])
async def test_a_malformed_dev_token_is_refused(app, client, account):
    install_verifier(app, accept_dev_tokens=True)

    response = await client.post("/v1/auth/social", json=dev_body(account))

    assert response.status_code in (401, 422)


async def test_dev_tokens_are_refused_when_the_switch_is_off(app, client):
    install_verifier(app, accept_dev_tokens=False)

    response = await client.post("/v1/auth/social", json=dev_body())

    assert response.status_code == 404 and response.json()["error"]["code"] == "provider_disabled"


def test_the_switch_is_off_by_default():
    assert Settings(_env_file=None, env="dev").dev_social_sign_in is False


def test_prod_refuses_dev_sign_in():
    with pytest.raises(ValidationError, match="UYREN_DEV_SOCIAL_SIGN_IN"):
        Settings(**PROD, dev_social_sign_in=True)


def test_the_app_wires_the_switch_into_the_verifier(settings):
    from app.main import create_app
    from tests.conftest import FakeSender

    app = create_app(settings.model_copy(update={"dev_social_sign_in": True}), sender=FakeSender())

    assert app.state.social_verifier.accepts_dev_tokens is True
