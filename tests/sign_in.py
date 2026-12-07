"""Signing a test learner in. Tests run with dev sign-in on, so `dev:<account>` stands in for a Google
token and no provider is needed (docs/api-v1.md, "Dev sign-in")."""

ACCOUNT = "learner-7011234567"


def social_body(account: str = ACCOUNT, invite_code: str | None = None, provider: str = "google") -> dict:
    body = {"provider": provider, "id_token": f"dev:{account}"}
    return {**body, "invite_code": invite_code} if invite_code is not None else body


async def sign_in(client, account: str = ACCOUNT, invite_code: str | None = None):
    """The raw response of `POST /v1/auth/social` for a made-up account."""
    return await client.post("/v1/auth/social", json=social_body(account, invite_code))


async def tokens_for(client, account: str = ACCOUNT) -> dict:
    response = await sign_in(client, account)
    assert response.status_code == 200, response.text
    return response.json()["data"]
