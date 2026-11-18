import pytest
from pydantic import ValidationError

from app.core.config import Settings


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
    settings = Settings(_env_file=None, env="prod", jwt_secret="x" * 40, otp_pepper="y" * 40)

    assert settings.env == "prod"
