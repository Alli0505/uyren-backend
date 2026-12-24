import uuid

import pytest
from sqlalchemy import select

from app.modules.consent.models import Consent
from tests.sign_in import tokens_for


@pytest.fixture
async def auth(client):
    tokens = await tokens_for(client)
    return {"Authorization": f"Bearer {tokens['access_token']}"}


async def latest_row(app) -> Consent:
    async with app.state.sessionmaker() as session:
        return await session.scalar(select(Consent).order_by(Consent.seq.desc()).limit(1))


async def current_version(client, lang="kk"):
    return (await client.get(f"/v1/consent/current?lang={lang}")).json()["data"]["version"]


async def me_consent(client, auth):
    return (await client.get("/v1/me", headers=auth)).json()["data"]["consent"]


@pytest.mark.parametrize("lang", ["en", "kk", "ru"])
async def test_current_text_names_processors_abroad(client, lang):
    response = await client.get(f"/v1/consent/current?lang={lang}")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["lang"] == lang
    assert data["title"] and data["body_md"]
    assert {p["name"] for p in data["processors"]} >= {"Soniox", "Microsoft Azure", "Anthropic"}
    # Dana left the app: no service is described by her.
    assert not any(name in p["purpose"] for p in data["processors"] for name in ("Dana", "Дана"))


async def test_unknown_language_is_validation_error(client):
    response = await client.get("/v1/consent/current?lang=de")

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
        json={"version": version, "birth_year": 2010, "guardian_confirmed": True},
    )
    await client.post("/v1/consent/withdraw", headers=auth)

    response = await client.post(
        "/v1/consent/accept", headers=auth, json={"version": version, "birth_year": 2000}
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "birth_year_locked"


@pytest.mark.parametrize("extra", [{}, {"guardian_confirmed": False}, {"guardian_phone": "+77027654321"}])
async def test_a_minor_needs_a_parent_to_confirm(client, auth, extra):
    version = await current_version(client)

    response = await client.post(
        "/v1/consent/accept", headers=auth, json={"version": version, "birth_year": 2010, **extra}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "guardian_required"
    assert await me_consent(client, auth) == {"status": "none", "version": None}


async def test_a_minor_with_a_parents_confirmation_is_granted_at_once(app, client, auth, clock):
    version = await current_version(client)

    response = await client.post(
        "/v1/consent/accept",
        headers=auth,
        json={"version": version, "birth_year": 2010, "guardian_confirmed": True},
    )

    assert response.status_code == 200 and response.json()["data"] == {"status": "granted"}
    assert await me_consent(client, auth) == {"status": "granted", "version": version}
    row = await latest_row(app)
    assert row.guardian_verified_at == clock()


async def test_an_adults_consent_records_no_guardian(app, client, auth):
    version = await current_version(client)

    await client.post(
        "/v1/consent/accept",
        headers=auth,
        json={"version": version, "birth_year": 2000, "guardian_confirmed": True},
    )

    assert (await latest_row(app)).guardian_verified_at is None


async def test_guardian_confirmed_must_be_a_boolean(client, auth):
    version = await current_version(client)

    response = await client.post(
        "/v1/consent/accept",
        headers=auth,
        json={"version": version, "birth_year": 2010, "guardian_confirmed": "maybe"},
    )

    assert response.status_code == 422 and response.json()["error"]["code"] == "validation_error"


@pytest.mark.parametrize("path", ["/v1/consent/guardian/verify", "/v1/consent/guardian/resend"])
async def test_the_parent_code_endpoints_are_gone(client, auth, path):
    response = await client.post(path, headers=auth, json={"code": "123456"})

    assert response.status_code == 404


async def test_a_consent_left_waiting_for_a_parent_code_counts_as_none_and_can_be_given_again(
    app, client, auth, clock
):
    """Rows written before the SMS code was removed: the learner simply accepts again."""
    version = await current_version(client)
    user_id = uuid.UUID((await client.get("/v1/me", headers=auth)).json()["data"]["id"])
    async with app.state.sessionmaker() as session:
        session.add(
            Consent(
                user_id=user_id,
                version=version,
                status="pending_guardian",
                birth_year=2010,
                accepted_at=clock(),
            )
        )
        await session.commit()

    before = await me_consent(client, auth)
    accepted = await client.post(
        "/v1/consent/accept",
        headers=auth,
        json={"version": version, "birth_year": 2010, "guardian_confirmed": True},
    )

    assert before == {"status": "none", "version": None}
    assert accepted.json()["data"] == {"status": "granted"}
    assert await me_consent(client, auth) == {"status": "granted", "version": version}


async def test_turning_eighteen_this_year_still_needs_a_parent(client, auth):
    version = await current_version(client)

    response = await client.post(
        "/v1/consent/accept", headers=auth, json={"version": version, "birth_year": 2008}
    )

    assert response.json()["error"]["code"] == "guardian_required"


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


async def test_withdraw_keeps_the_granted_row_in_history(client, auth, app):
    from sqlalchemy import select

    from app.modules.consent.models import Consent

    version = await current_version(client)
    await client.post("/v1/consent/accept", headers=auth, json={"version": version, "birth_year": 2000})
    await client.post("/v1/consent/withdraw", headers=auth)

    async with app.state.sessionmaker() as session:
        statuses = (await session.scalars(select(Consent.status).order_by(Consent.seq))).all()
    assert statuses == ["granted", "withdrawn"]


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


@pytest.mark.parametrize(
    ("lang", "where", "not_there"),
    [
        ("en", "servers in the European Union", "Kazakhstan"),
        ("kk", "Еуропалық Одақтағы серверлерде", "Қазақстандағы"),
        ("ru", "серверах в Европейском союзе", "Казахстане"),
    ],
)
async def test_consent_says_where_the_data_really_is(client, lang, where, not_there):
    data = (await client.get(f"/v1/consent/current?lang={lang}")).json()["data"]

    assert where in data["body_md"]
    assert not_there not in data["body_md"]
    assert data["version"] == "2026-12-v5-draft"
    assert {p["name"]: p["country"] for p in data["processors"]}["Microsoft Azure"] == "UK"
