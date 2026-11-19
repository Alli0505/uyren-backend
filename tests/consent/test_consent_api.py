import pytest

PHONE = "+77011234567"
PARENT = "+77027654321"


@pytest.fixture
async def auth(client, sender):
    await client.post("/v1/auth/otp/request", json={"phone": PHONE})
    tokens = (
        await client.post("/v1/auth/otp/verify", json={"phone": PHONE, "code": sender.last_code(PHONE)})
    ).json()["data"]
    return {"Authorization": f"Bearer {tokens['access_token']}"}


async def current_version(client, lang="kk"):
    return (await client.get(f"/v1/consent/current?lang={lang}")).json()["data"]["version"]


async def me_consent(client, auth):
    return (await client.get("/v1/me", headers=auth)).json()["data"]["consent"]


@pytest.mark.parametrize("lang", ["kk", "ru"])
async def test_current_text_names_processors_abroad(client, lang):
    response = await client.get(f"/v1/consent/current?lang={lang}")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["lang"] == lang
    assert data["title"] and data["body_md"]
    assert {p["name"] for p in data["processors"]} >= {"Soniox", "Microsoft Azure", "Anthropic"}


async def test_unknown_language_is_validation_error(client):
    response = await client.get("/v1/consent/current?lang=en")

    assert response.json()["error"]["code"] == "validation_error"


async def test_accept_requires_sign_in(client):
    response = await client.post("/v1/consent/accept", json={"version": "x", "birth_year": 2000})

    assert response.status_code == 401


async def test_adult_accepting_is_granted_at_once(client, auth):
    version = await current_version(client)

    response = await client.post(
        "/v1/consent/accept", headers=auth, json={"version": version, "birth_year": 2000}
    )

    assert response.json()["data"] == {"status": "granted"}
    assert await me_consent(client, auth) == {"status": "granted", "version": version}


async def test_old_version_is_refused(client, auth):
    response = await client.post(
        "/v1/consent/accept", headers=auth, json={"version": "2020-01-v0", "birth_year": 2000}
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "consent_version_mismatch"


@pytest.mark.parametrize("birth_year", [1900, 2030])
async def test_impossible_birth_year_is_refused(client, auth, birth_year):
    version = await current_version(client)

    response = await client.post(
        "/v1/consent/accept", headers=auth, json={"version": version, "birth_year": birth_year}
    )

    assert response.status_code == 422


@pytest.mark.parametrize("birth_year", [2018, 2013])
async def test_anyone_who_may_be_under_thirteen_is_refused(client, auth, birth_year):
    version = await current_version(client)

    response = await client.post(
        "/v1/consent/accept", headers=auth, json={"version": version, "birth_year": birth_year}
    )

    assert response.json()["error"]["code"] == "age_not_allowed"


async def test_birth_year_cannot_change_after_it_is_given(client, auth):
    version = await current_version(client)
    await client.post(
        "/v1/consent/accept",
        headers=auth,
        json={"version": version, "birth_year": 2010, "guardian_phone": PARENT},
    )
    await client.post("/v1/consent/withdraw", headers=auth)

    response = await client.post(
        "/v1/consent/accept", headers=auth, json={"version": version, "birth_year": 2000}
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "birth_year_locked"


async def test_accept_while_waiting_for_the_parent_is_refused(client, auth):
    version = await current_version(client)
    body = {"version": version, "birth_year": 2010, "guardian_phone": PARENT}
    await client.post("/v1/consent/accept", headers=auth, json=body)

    response = await client.post("/v1/consent/accept", headers=auth, json=body)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "guardian_pending"


async def test_minor_must_give_a_parent_phone(client, auth):
    version = await current_version(client)

    response = await client.post(
        "/v1/consent/accept", headers=auth, json={"version": version, "birth_year": 2010}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "guardian_required"


async def test_turning_eighteen_this_year_still_needs_a_parent(client, auth):
    version = await current_version(client)

    response = await client.post(
        "/v1/consent/accept", headers=auth, json={"version": version, "birth_year": 2008}
    )

    assert response.json()["error"]["code"] == "guardian_required"


async def test_parent_phone_cannot_be_the_learner_phone(client, auth):
    version = await current_version(client)

    response = await client.post(
        "/v1/consent/accept",
        headers=auth,
        json={"version": version, "birth_year": 2010, "guardian_phone": PHONE},
    )

    assert response.json()["error"]["code"] == "guardian_same_phone"


async def test_minor_flow_waits_for_the_parent_code(client, auth, sender):
    version = await current_version(client)

    accepted = await client.post(
        "/v1/consent/accept",
        headers=auth,
        json={"version": version, "birth_year": 2010, "guardian_phone": "8 702 765 43 21"},
    )
    assert accepted.json()["data"] == {
        "status": "pending_guardian",
        "expires_in_s": 300,
        "resend_after_s": 60,
    }
    assert sender.sent[-1][0] == PARENT
    assert await me_consent(client, auth) == {"status": "pending_guardian", "version": version}

    wrong = await client.post("/v1/consent/guardian/verify", headers=auth, json={"code": "000000"})
    assert wrong.json()["error"]["code"] == "otp_invalid"

    ok = await client.post(
        "/v1/consent/guardian/verify", headers=auth, json={"code": sender.last_code(PARENT)}
    )
    assert ok.json()["data"] == {"status": "granted"}
    assert await me_consent(client, auth) == {"status": "granted", "version": version}


async def test_guardian_resend_respects_cooldown_then_sends(client, auth, sender, redis):
    version = await current_version(client)
    await client.post(
        "/v1/consent/accept",
        headers=auth,
        json={"version": version, "birth_year": 2010, "guardian_phone": PARENT},
    )

    early = await client.post("/v1/consent/guardian/resend", headers=auth)
    assert early.json()["error"]["code"] == "otp_cooldown"

    for key in await redis.keys("otp:cooldown:*"):
        await redis.delete(key)
    later = await client.post("/v1/consent/guardian/resend", headers=auth)
    assert later.status_code == 200
    assert len([s for s in sender.sent if s[0] == PARENT]) == 2


async def test_guardian_actions_need_a_pending_consent(client, auth):
    verify = await client.post("/v1/consent/guardian/verify", headers=auth, json={"code": "123456"})
    resend = await client.post("/v1/consent/guardian/resend", headers=auth)

    assert verify.json()["error"]["code"] == "guardian_not_pending"
    assert resend.json()["error"]["code"] == "guardian_not_pending"


async def test_withdraw_then_accept_again(client, auth):
    version = await current_version(client)
    await client.post("/v1/consent/accept", headers=auth, json={"version": version, "birth_year": 2000})

    withdrawn = await client.post("/v1/consent/withdraw", headers=auth)
    assert withdrawn.json()["data"] == {"status": "withdrawn"}
    assert (await me_consent(client, auth))["status"] == "withdrawn"

    again = await client.post(
        "/v1/consent/accept", headers=auth, json={"version": version, "birth_year": 2000}
    )
    assert again.json()["data"] == {"status": "granted"}


async def test_withdraw_without_consent_is_not_found(client, auth):
    response = await client.post("/v1/consent/withdraw", headers=auth)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_parent_codes_of_two_learners_do_not_collide(client, sender, redis):
    headers = []
    for phone in ("+77011111111", "+77012222222"):
        await client.post("/v1/auth/otp/request", json={"phone": phone})
        tokens = (
            await client.post("/v1/auth/otp/verify", json={"phone": phone, "code": sender.last_code(phone)})
        ).json()["data"]
        headers.append({"Authorization": f"Bearer {tokens['access_token']}"})
    version = await current_version(client)

    for h in headers:
        await client.post(
            "/v1/consent/accept",
            headers=h,
            json={"version": version, "birth_year": 2010, "guardian_phone": PARENT},
        )
    first_code = [code for phone, code, _ in sender.sent if phone == PARENT][0]

    ok = await client.post("/v1/consent/guardian/verify", headers=headers[0], json={"code": first_code})
    assert ok.json()["data"] == {"status": "granted"}


async def test_withdraw_keeps_the_granted_row_in_history(client, auth, app):
    from sqlalchemy import select

    from app.modules.consent.models import Consent

    version = await current_version(client)
    await client.post("/v1/consent/accept", headers=auth, json={"version": version, "birth_year": 2000})
    await client.post("/v1/consent/withdraw", headers=auth)

    async with app.state.sessionmaker() as session:
        statuses = (await session.scalars(select(Consent.status).order_by(Consent.seq))).all()
    assert statuses == ["granted", "withdrawn"]


async def test_parent_row_is_kept_when_the_sms_cannot_be_sent(client, auth, app):
    class BrokenSender:
        async def send(self, phone, code, purpose):
            raise ConnectionError("down")

    app.state.sender = BrokenSender()
    version = await current_version(client)

    response = await client.post(
        "/v1/consent/accept",
        headers=auth,
        json={"version": version, "birth_year": 2010, "guardian_phone": PARENT},
    )

    assert response.json()["error"]["code"] == "otp_send_failed"
    assert (await me_consent(client, auth))["status"] == "pending_guardian"


async def test_accepting_again_when_already_granted_adds_no_row(app, client, auth):
    from sqlalchemy import func, select

    from app.modules.consent.models import Consent

    version = await current_version(client)
    body = {"version": version, "birth_year": 1990}

    first = await client.post("/v1/consent/accept", headers=auth, json=body)
    again = await client.post("/v1/consent/accept", headers=auth, json=body)

    assert first.json()["data"] == again.json()["data"] == {"status": "granted"}
    async with app.state.sessionmaker() as session:
        assert await session.scalar(select(func.count()).select_from(Consent)) == 1
