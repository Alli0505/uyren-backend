PHONE = "+77011234567"


async def login(client, sender, phone=PHONE):
    await client.post("/v1/auth/otp/request", json={"phone": phone})
    response = await client.post(
        "/v1/auth/otp/verify", json={"phone": phone, "code": sender.last_code(phone)}
    )
    return response


async def test_request_otp_returns_202_with_timers(client, sender):
    response = await client.post("/v1/auth/otp/request", json={"phone": "8 701 123 45 67"})

    assert response.status_code == 202
    assert response.json()["data"] == {"expires_in_s": 300, "resend_after_s": 60}
    assert sender.sent[-1][0] == PHONE


async def test_request_otp_rejects_foreign_number(client):
    response = await client.post("/v1/auth/otp/request", json={"phone": "+79161234567"})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_phone"


async def test_missing_phone_is_validation_error(client):
    response = await client.post("/v1/auth/otp/request", json={})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


async def test_cooldown_sets_retry_after_header(client):
    await client.post("/v1/auth/otp/request", json={"phone": PHONE})
    response = await client.post("/v1/auth/otp/request", json={"phone": PHONE})

    assert response.status_code == 429
    assert response.json()["error"]["code"] == "otp_cooldown"
    assert int(response.headers["Retry-After"]) > 0


async def test_verify_creates_user_once_and_returns_tokens(client, sender, redis):
    first = await login(client, sender)

    assert first.status_code == 200
    data = first.json()["data"]
    assert data["token_type"] == "bearer"
    assert data["expires_in_s"] == 900
    assert data["user"]["phone"] == PHONE
    assert data["user"]["is_new"] is True

    await redis.delete(f"otp:cooldown:login:{PHONE}")
    second = await login(client, sender)
    assert second.json()["data"]["user"]["is_new"] is False
    assert second.json()["data"]["user"]["id"] == data["user"]["id"]


async def test_verify_with_wrong_code(client):
    await client.post("/v1/auth/otp/request", json={"phone": PHONE})
    response = await client.post("/v1/auth/otp/verify", json={"phone": PHONE, "code": "000000"})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "otp_invalid"


async def test_verify_rejects_non_numeric_code(client):
    response = await client.post("/v1/auth/otp/verify", json={"phone": PHONE, "code": "12ab56"})

    assert response.json()["error"]["code"] == "validation_error"


async def test_me_requires_a_token(client):
    response = await client.get("/v1/me")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "token_invalid"


async def test_me_returns_profile_with_no_consent(client, sender):
    tokens = (await login(client, sender)).json()["data"]

    response = await client.get("/v1/me", headers={"Authorization": f"Bearer {tokens['access_token']}"})

    assert response.status_code == 200
    me = response.json()["data"]
    assert me["phone"] == PHONE
    assert me["consent"] == {"status": "none", "version": None}


async def test_refresh_rotates_and_old_token_is_spent(client, sender):
    tokens = (await login(client, sender)).json()["data"]

    rotated = await client.post("/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert rotated.status_code == 200
    new_tokens = rotated.json()["data"]
    assert new_tokens["refresh_token"] != tokens["refresh_token"]

    me = await client.get("/v1/me", headers={"Authorization": f"Bearer {new_tokens['access_token']}"})
    assert me.status_code == 200


async def test_reusing_a_spent_refresh_token_revokes_the_whole_family(client, sender):
    tokens = (await login(client, sender)).json()["data"]
    rotated = (await client.post("/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})).json()

    reuse = await client.post("/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert reuse.status_code == 401
    assert reuse.json()["error"]["code"] == "token_invalid"

    after = await client.post("/v1/auth/refresh", json={"refresh_token": rotated["data"]["refresh_token"]})
    assert after.status_code == 401


async def test_expired_refresh_token_is_refused(client, sender, clock, settings):
    tokens = (await login(client, sender)).json()["data"]
    clock.advance(seconds=settings.refresh_token_ttl_s + 1)

    response = await client.post("/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "token_expired"


async def test_logout_revokes_refresh_token(client, sender):
    tokens = (await login(client, sender)).json()["data"]

    out = await client.post("/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]})
    assert out.status_code == 200

    again = await client.post("/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert again.status_code == 401


async def test_unknown_refresh_token_is_invalid(client):
    response = await client.post("/v1/auth/refresh", json={"refresh_token": "x" * 43})

    assert response.json()["error"]["code"] == "token_invalid"


async def test_a_deleted_account_phone_can_sign_up_again(client, sender, app, redis):
    from sqlalchemy import update

    from app.modules.identity.models import User

    first = (await login(client, sender)).json()["data"]["user"]
    async with app.state.sessionmaker() as session:
        await session.execute(update(User).values(deleted_at=User.created_at))
        await session.commit()
    await redis.delete(f"otp:cooldown:login:{PHONE}")

    second = (await login(client, sender)).json()["data"]["user"]

    assert second["is_new"] is True and second["id"] != first["id"]
