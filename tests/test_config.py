import pytest
from pydantic import ValidationError

from app.core.config import Settings
from tests.prod_settings import PROD


def test_env_must_be_set_explicitly(monkeypatch):
    monkeypatch.delenv("UYREN_ENV", raising=False)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_prod_refuses_default_secrets():
    with pytest.raises(ValidationError, match="real secrets"):
        Settings(_env_file=None, env="prod")


@pytest.mark.parametrize(("jwt_secret", "pepper"), [("short", "y" * 40), ("x" * 40, "x" * 40)])
def test_prod_refuses_weak_or_shared_secrets(jwt_secret, pepper):
    with pytest.raises(ValidationError, match="real secrets"):
        Settings(_env_file=None, env="prod", jwt_secret=jwt_secret, otp_pepper=pepper)


def test_prod_accepts_real_secrets():
    settings = Settings(**PROD)

    assert settings.env == "prod"


def test_the_database_pool_is_sized_from_settings(settings):
    from app.main import create_app
    from tests.conftest import FakeSender

    app = create_app(
        settings.model_copy(update={"db_pool_size": 7, "db_max_overflow": 3}), sender=FakeSender()
    )

    assert app.state.engine.pool.size() == 7
    assert app.state.engine.pool._max_overflow == 3


def test_the_default_pool_is_unchanged():
    settings = Settings(_env_file=None, env="test")

    assert (settings.db_pool_size, settings.db_max_overflow) == (5, 10)


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"trusted_proxies": ()}, "UYREN_TRUSTED_PROXIES"),
        ({"tilmate_published_only": False}, "UYREN_TILMATE_PUBLISHED_ONLY"),
        ({"public_base_url": "http://api.example.kz"}, "UYREN_PUBLIC_BASE_URL"),
        ({"database_url": "postgresql+asyncpg://uyren:uyren@localhost:5441/uyren"}, "UYREN_DATABASE_URL"),
        ({"tts_provider": "say"}, "UYREN_TTS_PROVIDER"),
    ],
)
def test_prod_refuses_laptop_settings(override, message):
    with pytest.raises(ValidationError, match=message):
        Settings(**{**PROD, **override})


def test_sandbox_purchases_are_off_by_default():
    assert Settings(_env_file=None, env="test").revenuecat_accept_sandbox is False


def test_prod_warns_at_startup_when_sandbox_purchases_grant_plus(caplog):
    import logging

    from app.main import create_app
    from tests.conftest import FakeSender

    def billing_warnings() -> list[logging.LogRecord]:
        # Other startup warnings (e.g. no ffmpeg on the machine) are not this test's business.
        return [r for r in caplog.records if r.name == "uyren.billing"]

    with caplog.at_level(logging.WARNING, logger="uyren.billing"):
        create_app(Settings(**PROD, revenuecat_accept_sandbox=True), sender=FakeSender())
        quiet = billing_warnings()
        create_app(Settings(**PROD), sender=FakeSender())

    assert len(quiet) == 1 and "UYREN_REVENUECAT_ACCEPT_SANDBOX" in quiet[0].getMessage()
    assert len(billing_warnings()) == 1


def test_the_deploy_files_carry_the_hardening_flags():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    dockerfile = (root / "Dockerfile").read_text()
    caddy = (root / "deploy" / "Caddyfile").read_text()

    for flag in ('"--ws-max-size", "65536"', '"--timeout-keep-alive", "5"', '"--limit-concurrency", "2000"'):
        assert flag in dockerfile
    assert "max_size 256KB" in caddy and "includeSubDomains" in caddy
    assert 'X-Frame-Options "DENY"' in caddy and "Referrer-Policy" in caddy
