async def test_health_returns_ok_envelope(client):
    response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"success": True, "data": {"status": "ok"}, "error": None}


async def test_unknown_route_uses_error_envelope(client):
    response = await client.get("/nope")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_api_docs_are_off_in_prod(settings):
    from app.main import create_app
    from tests.conftest import FakeSender

    prod = settings.model_copy(update={"env": "prod", "jwt_secret": "j" * 40, "otp_pepper": "p" * 40})
    app = create_app(prod, sender=FakeSender())

    assert app.docs_url is None and app.openapi_url is None


async def test_unexpected_errors_still_use_the_envelope(app):
    from httpx import ASGITransport, AsyncClient

    @app.get("/boom")
    async def boom() -> dict:
        raise RuntimeError("database exploded")

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        response = await c.get("/boom")

    assert response.status_code == 500
    assert response.json() == {
        "success": False,
        "data": None,
        "error": {"code": "internal_error", "message": "Something went wrong. Try again."},
    }
