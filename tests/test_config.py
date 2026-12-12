import pytest
from pydantic import ValidationError

from app.core.config import Settings
from tests.prod_settings import PROD


def test_env_must_be_set_explicitly(monkeypatch):
    monkeypatch.delenv("UYREN_ENV", raising=False)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_prod_refuses_default_secrets():
    with pytest.raises(ValidationError, match="real secret"):
        Settings(_env_file=None, env="prod")


def test_prod_refuses_a_short_secret():
    with pytest.raises(ValidationError, match="real secret"):
        Settings(_env_file=None, env="prod", jwt_secret="short")


def test_the_removed_sms_settings_are_gone():
    fields = set(Settings.model_fields)

    assert not [name for name in fields if name.startswith(("otp_", "sms_"))]
    assert "allowed_phone_regions" not in fields and "guardian_per_user_per_hour" not in fields


def test_prod_accepts_real_secrets():
    settings = Settings(**PROD)

    assert settings.env == "prod"


def test_the_database_pool_is_sized_from_settings(settings):
    from app.main import create_app

    app = create_app(settings.model_copy(update={"db_pool_size": 7, "db_max_overflow": 3}))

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
        # Sign-in is Apple/Google only: with neither configured nobody could sign in.
        ({"google_client_ids": (), "apple_client_ids": ()}, "UYREN_GOOGLE_CLIENT_IDS"),
    ],
)
def test_prod_refuses_laptop_settings(override, message):
    with pytest.raises(ValidationError, match=message):
        Settings(**{**PROD, **override})


def test_prod_accepts_apple_sign_in_alone():
    settings = Settings(**{**PROD, "google_client_ids": (), "apple_client_ids": ("kz.uyren.uyren",)})

    assert settings.apple_client_ids == ("kz.uyren.uyren",)


def test_sandbox_purchases_are_off_by_default():
    assert Settings(_env_file=None, env="test").revenuecat_accept_sandbox is False


def test_prod_warns_at_startup_when_sandbox_purchases_grant_plus(caplog):
    import logging

    from app.main import create_app

    def billing_warnings() -> list[logging.LogRecord]:
        # Other startup warnings (e.g. no ffmpeg on the machine) are not this test's business.
        return [r for r in caplog.records if r.name == "uyren.billing"]

    with caplog.at_level(logging.WARNING, logger="uyren.billing"):
        create_app(Settings(**PROD, revenuecat_accept_sandbox=True))
        quiet = billing_warnings()
        create_app(Settings(**PROD))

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


@pytest.mark.parametrize(
    "given",
    [
        "postgresql://u:p@db.internal:5432/railway",
        "postgres://u:p@db.internal:5432/railway",
        "postgresql+asyncpg://u:p@db.internal:5432/railway",
    ],
)
def test_a_hosts_plain_postgres_url_is_used_with_asyncpg(given):
    """Railway and most hosts hand out `postgresql://` (or `postgres://`); the app talks asyncpg."""
    from app.core.config import DatabaseOnlySettings

    expected = "postgresql+asyncpg://u:p@db.internal:5432/railway"
    assert Settings(_env_file=None, env="dev", database_url=given).database_url == expected
    assert DatabaseOnlySettings(_env_file=None, database_url=given).database_url == expected


def test_the_railway_start_script_migrates_then_runs_worker_and_api():
    from pathlib import Path

    script = Path("scripts/railway-start.sh").read_text()
    config = Path("railway.toml").read_text()

    assert script.index("alembic upgrade head") < script.index("arq app.worker.WorkerSettings")
    assert '--port "${PORT:-8100}"' in script
    assert "--ws-max-size 65536" in script and "--limit-concurrency 2000" in script
    assert 'startCommand = "sh scripts/railway-start.sh"' in config
