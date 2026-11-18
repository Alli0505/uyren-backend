"""Application settings, read from environment variables prefixed with UYREN_."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INSECURE_SECRETS = {"", "change-me", "dev-only-secret"}
_MIN_SECRET_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="UYREN_", env_file=".env", extra="ignore", frozen=True)

    env: Literal["dev", "test", "prod"]  # required: a forgotten setting must not mean "dev"
    database_url: str = "postgresql+asyncpg://uyren:uyren@localhost:5441/uyren"
    redis_url: str = "redis://localhost:6381/0"

    jwt_secret: str = "dev-only-secret"  # noqa: S105 (refused in prod by the validator below)
    jwt_issuer: str = "uyren"
    access_token_ttl_s: int = 15 * 60
    refresh_token_ttl_s: int = 30 * 24 * 60 * 60

    otp_pepper: str = "dev-only-secret"  # noqa: S105 (refused in prod by the validator below)
    otp_ttl_s: int = 5 * 60
    otp_resend_after_s: int = 60
    otp_max_attempts: int = 5
    otp_per_phone_per_hour: int = 5
    otp_per_ip_per_hour: int = 20
    # Apple/Google token checks (sign-in and deletion) per client address.
    social_per_ip_per_hour: int = 30

    allowed_phone_regions: tuple[str, ...] = Field(default=("KZ",))
    # Proxies whose X-Forwarded-For we trust, as CIDRs. Empty = use the TCP peer address.
    trusted_proxies: tuple[str, ...] = ()
    adult_age: int = 18

    # Speech vendors. With no Soniox key the mission socket answers with `stt_unavailable`.
    soniox_api_key: SecretStr | None = None
    soniox_url: str = "wss://stt-rt.soniox.com/transcribe-websocket"
    tts_provider: Literal["say", "silent"] = "silent"
    tts_voice: str = "Samantha"

    # tilmate content API (read-only). Production uses only published tasks.
    tilmate_url: str = "https://api.tilmate.kz/v1"
    tilmate_published_only: bool = False

    # Apple / Google sign-in: the app ids that may appear as the token audience. Empty = provider disabled.
    apple_client_ids: tuple[str, ...] = ()
    google_client_ids: tuple[str, ...] = ()

    # Learners' turn recordings (local folder in development; object storage in production).
    audio_dir: str = "var/audio"

    @model_validator(mode="after")
    def _require_real_secrets_in_prod(self) -> "Settings":
        if self.env != "prod":
            return self
        secrets = (self.jwt_secret, self.otp_pepper)
        weak = any(s in _INSECURE_SECRETS or len(s) < _MIN_SECRET_LENGTH for s in secrets)
        if weak or self.jwt_secret == self.otp_pepper:
            raise ValueError(
                f"UYREN_JWT_SECRET and UYREN_OTP_PEPPER must be set to real secrets in prod: "
                f"at least {_MIN_SECRET_LENGTH} characters each, and different from each other"
            )
        return self


class RedisOnlySettings(BaseSettings):
    """Just the Redis address, for code that runs at import time (the arq worker class) where the full
    settings must not be required: CI and fresh machines have no .env."""

    model_config = SettingsConfigDict(env_prefix="UYREN_", env_file=".env", extra="ignore", frozen=True)

    redis_url: str = "redis://localhost:6381/0"


@lru_cache
def get_settings() -> Settings:
    return Settings()
