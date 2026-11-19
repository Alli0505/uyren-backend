"""Application settings, read from environment variables prefixed with UYREN_."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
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

    # Billing (docs/billing-v1.md). Free learners get this many spoken missions per Kazakhstan day.
    free_missions_per_day: int = Field(default=1, ge=0)
    # Kaspi web checkout: "none" until the merchant contract; "dev" is a local fake page (refused in prod).
    checkout_provider: Literal["none", "dev"] = "none"
    # Where the API is reached from outside, for links we hand out (the dev checkout page).
    public_base_url: str = "http://localhost:8100"
    # The bearer token set as the webhook's Authorization in RevenueCat. Unset or empty = route answers 404.
    revenuecat_webhook_secret: SecretStr | None = None
    # Sandbox purchases (TestFlight, App Review, Play testers) grant Plus while true. App Review needs it.
    revenuecat_accept_sandbox: bool = True

    # Push reminders (docs/reminders-v1.md). A platform without credentials logs reminders instead.
    # APNs token auth: key id, team id, the .p8 private key and the app's bundle id (the push topic).
    apns_key_id: str | None = None
    apns_team_id: str | None = None
    apns_key: SecretStr | None = None
    apns_topic: str | None = None
    apns_sandbox: bool = False  # true for development builds
    # FCM HTTP v1: the service-account JSON (one line or as stored by the secret manager).
    fcm_service_account: SecretStr | None = None

    @field_validator("revenuecat_webhook_secret", "apns_key", "fcm_service_account", mode="after")
    @classmethod
    def _empty_secret_is_unset(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None or not value.get_secret_value().strip():
            return None
        return value

    @field_validator("apns_key_id", "apns_team_id", "apns_topic", mode="after")
    @classmethod
    def _empty_is_unset(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None

    @model_validator(mode="after")
    def _require_real_secrets_in_prod(self) -> "Settings":
        if self.env != "prod":
            return self
        webhook = self.revenuecat_webhook_secret
        if webhook is not None and len(webhook.get_secret_value()) < _MIN_SECRET_LENGTH:
            raise ValueError(
                f"UYREN_REVENUECAT_WEBHOOK_SECRET must be at least {_MIN_SECRET_LENGTH} characters"
            )
        if self.checkout_provider == "dev":
            raise ValueError(
                "The dev checkout provider (UYREN_CHECKOUT_PROVIDER=dev) is a fake and is refused in prod"
            )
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
