"""Application settings, read from environment variables prefixed with UYREN_."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INSECURE_SECRETS = {"", "change-me", "dev-only-secret"}
_DEV_DATABASE_URL = "postgresql+asyncpg://uyren:uyren@localhost:5441/uyren"
_MIN_SECRET_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="UYREN_", env_file=".env", extra="ignore", frozen=True)

    env: Literal["dev", "test", "prod"]  # required: a forgotten setting must not mean "dev"
    database_url: str = _DEV_DATABASE_URL
    redis_url: str = "redis://localhost:6381/0"
    # SQLAlchemy connection pool per process (docs/hardening-v1.md, load test results).
    db_pool_size: int = Field(default=5, ge=1, le=100)
    db_max_overflow: int = Field(default=10, ge=0, le=100)

    jwt_secret: str = "dev-only-secret"  # noqa: S105 (refused in prod by the validator below)
    jwt_issuer: str = "uyren"
    access_token_ttl_s: int = 15 * 60
    refresh_token_ttl_s: int = 30 * 24 * 60 * 60

    otp_pepper: str = "dev-only-secret"  # noqa: S105 (refused in prod by the validator below)
    otp_ttl_s: int = 5 * 60
    otp_resend_after_s: int = 60
    otp_max_attempts: int = 5
    otp_per_phone_per_hour: int = 5
    # SMS pumping guards (docs/hardening-v1.md). Kazakh carriers put many learners behind one address (CGNAT),
    # so the per-address limits are coarse; the global breaker is the hard stop.
    otp_per_ip_per_hour: int = 30
    otp_per_net_per_hour: int = 150  # per /24 (IPv6 /64)
    sms_per_hour_global: int = Field(default=1000, ge=1)  # over it: 503 sms_unavailable until the hour ends
    # Share of the global budget only numbers with an account may use, so returning learners still get codes.
    sms_reserved_for_known_share: float = Field(default=0.2, ge=0, le=0.9)
    otp_verify_per_ip_per_hour: int = 20
    otp_failures_per_phone: int = 10  # wrong codes for one phone from one /24 within an hour …
    otp_failure_lock_s: int = 15 * 60  # … lock that phone's sign-in from that /24 for this long
    # Apple/Google token checks (sign-in and deletion) per client address.
    social_per_ip_per_hour: int = 30
    # Apple/Google sign-in needs a token issued at most this long ago.
    social_sign_in_max_age_s: int = Field(default=300, ge=30)
    # Google ID tokens must carry the nonce the app sent (Apple always must). Off until the app sends one.
    google_require_nonce: bool = False
    new_accounts_per_ip_per_day: int = 50  # created accounts only; CGNAT puts many learners on one address
    auth_logout_per_ip_per_minute: int = 600  # a flood guard only; /auth/refresh is not limited

    # Per-learner and per-address request limits (docs/hardening-v1.md, "Rate limits").
    consent_writes_per_user_per_day: int = 10
    guardian_per_user_per_hour: int = 10
    deletion_requests_per_user_per_hour: int = 5
    profile_writes_per_user_per_hour: int = 30  # devices, reminders, level, profile
    review_writes_per_user_per_hour: int = 120
    practice_writes_per_user_per_hour: int = (
        120  # posted exercise sets and word reviews (docs/practice-v1.md)
    )
    kaspi_orders_per_user_per_hour: int = 20  # coarse; the exact cap (10/h, 3 pending) is in the database
    turn_audio_per_user_per_minute: int = 60
    answers_per_user_per_hour: int = 20  # sent recordings (docs/answers-v1.md)
    reads_per_user_per_minute: int = 120  # authenticated GETs
    polls_per_user_per_minute: int = 120  # report and Kaspi order status, polled every 2 s; own bucket
    topics_per_user_per_minute: int = 120  # free talk shuffles (`/v1/topics/random`); own bucket
    webhook_per_ip_per_minute: int = 120

    # Closed beta (docs/beta-v1.md): new accounts need an invite code while on.
    beta_mode: bool = False
    invite_wrong_per_ip_per_hour: int = 20
    feedback_per_user_per_day: int = 10

    # Mission socket guards (docs/mission-ws-v1.md, "Limits").
    ws_connects_per_ip_per_minute: int = 300  # coarse flood guard before auth; per-learner limits follow
    ws_connects_per_user_per_hour: int = 30
    mission_runs_per_user_per_hour: int = 20
    mission_sockets_per_user: int = Field(default=2, ge=1)
    stt_max_streams: int = Field(default=1000, ge=1)  # speech streams open at once, across all API processes
    daily_audio_minutes: int = Field(default=60, ge=1)  # spoken audio per learner per Almaty day

    allowed_phone_regions: tuple[str, ...] = Field(default=("KZ",))
    # Proxies whose X-Forwarded-For we trust, as CIDRs. Empty = use the TCP peer address.
    trusted_proxies: tuple[str, ...] = ()
    adult_age: int = 18

    # Speech vendors. With no Soniox key the mission socket answers with `stt_unavailable`.
    soniox_api_key: SecretStr | None = None
    soniox_url: str = "wss://stt-rt.soniox.com/transcribe-websocket"
    soniox_async_url: str = "https://api.soniox.com"  # sent answers (docs/answers-v1.md)
    # Grading (docs/answers-v1.md). Without a key the stub grader is used.
    anthropic_api_key: SecretStr | None = None
    grader_model: str = "claude-sonnet-5-5"
    # Pronunciation (Azure AI Speech). Without both, the area is `not_scored`.
    azure_speech_key: SecretStr | None = None
    azure_speech_region: str | None = None
    tts_provider: Literal["say", "silent"] = "silent"
    tts_voice: str = "Samantha"
    # "fake": a deterministic STT and silent TTS for load tests and local runs (docs/hardening-v1.md).
    # Refused in prod. The fake STT answers each turn after this many milliseconds.
    speech_provider: Literal["soniox", "fake"] = "soniox"
    fake_stt_ms: int = Field(default=300, ge=0, le=10_000)

    # tilmate content API (read-only). Production uses only published tasks.
    tilmate_url: str = "https://api.tilmate.kz/v1"
    tilmate_published_only: bool = False

    # Apple / Google sign-in: the app ids that may appear as the token audience. Empty = provider disabled.
    apple_client_ids: tuple[str, ...] = ()
    google_client_ids: tuple[str, ...] = ()
    # Local testing: `dev:<account>` is accepted as an Apple/Google token, no provider. Refused in prod.
    dev_social_sign_in: bool = False

    # Learners' turn recordings (local folder in development; object storage in production).
    audio_dir: str = "var/audio"

    # Billing (docs/billing-v1.md). Free learners get this many spoken missions per Kazakhstan day.
    free_missions_per_day: int = Field(default=1, ge=0)
    # Writing (docs/writing-v1.md): Plus learners' graded texts a day; share of 4-word runs copied from the
    # model answer at which a text is refused as copied.
    plus_writing_per_day: int = Field(default=10, ge=0)
    writing_copy_threshold: float = Field(default=0.30, gt=0, le=1)
    # Kaspi web checkout: "none" until the merchant contract; "dev" is a local fake page (refused in prod).
    checkout_provider: Literal["none", "dev"] = "none"
    # Where the API is reached from outside, for links we hand out (the dev checkout page).
    public_base_url: str = "http://localhost:8100"
    # The bearer token set as the webhook's Authorization in RevenueCat. Unset or empty = route answers 404.
    revenuecat_webhook_secret: SecretStr | None = None
    # Sandbox purchases (TestFlight, App Review, Play testers) grant Plus while true. App Review needs it.
    revenuecat_accept_sandbox: bool = False

    # Push reminders (docs/reminders-v1.md). A platform without credentials logs reminders instead.
    # APNs token auth: key id, team id, the .p8 private key and the app's bundle id (the push topic).
    apns_key_id: str | None = None
    apns_team_id: str | None = None
    apns_key: SecretStr | None = None
    apns_topic: str | None = None
    apns_sandbox: bool = False  # true for development builds
    # FCM HTTP v1: the service-account JSON (one line or as stored by the secret manager).
    fcm_service_account: SecretStr | None = None

    # `GET /metrics` bearer token (docs/hardening-v1.md). Unset: open in dev/test, 404 in prod.
    metrics_token: SecretStr | None = None

    @field_validator(
        "revenuecat_webhook_secret",
        "apns_key",
        "fcm_service_account",
        "metrics_token",
        "soniox_api_key",
        "anthropic_api_key",
        "azure_speech_key",
        mode="after",
    )
    @classmethod
    def _empty_secret_is_unset(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None or not value.get_secret_value().strip():
            return None
        return value

    @field_validator("apns_key_id", "apns_team_id", "apns_topic", "azure_speech_region", mode="after")
    @classmethod
    def _empty_is_unset(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None

    @model_validator(mode="after")
    def _require_real_secrets_in_prod(self) -> "Settings":
        if self.env != "prod":
            return self
        for name, secret in (
            ("UYREN_REVENUECAT_WEBHOOK_SECRET", self.revenuecat_webhook_secret),
            ("UYREN_METRICS_TOKEN", self.metrics_token),
        ):
            if secret is not None and len(secret.get_secret_value()) < _MIN_SECRET_LENGTH:
                raise ValueError(f"{name} must be at least {_MIN_SECRET_LENGTH} characters")
        if self.checkout_provider == "dev":
            raise ValueError(
                "The dev checkout provider (UYREN_CHECKOUT_PROVIDER=dev) is a fake and is refused in prod"
            )
        if self.dev_social_sign_in:
            raise ValueError(
                "Dev sign-in (UYREN_DEV_SOCIAL_SIGN_IN=true) skips the providers and is refused in prod"
            )
        if self.speech_provider == "fake":
            raise ValueError("The fake speech vendors (UYREN_SPEECH_PROVIDER=fake) are refused in prod")
        secrets = (self.jwt_secret, self.otp_pepper)
        weak = any(s in _INSECURE_SECRETS or len(s) < _MIN_SECRET_LENGTH for s in secrets)
        if weak or self.jwt_secret == self.otp_pepper:
            raise ValueError(
                f"UYREN_JWT_SECRET and UYREN_OTP_PEPPER must be set to real secrets in prod: "
                f"at least {_MIN_SECRET_LENGTH} characters each, and different from each other"
            )
        self._require_prod_deployment()
        return self

    def _require_prod_deployment(self) -> None:
        """Settings that are only right for a laptop: refused in prod (docs/deploy.md)."""
        problems = {
            "UYREN_TRUSTED_PROXIES must list the proxy network (else all clients share one limit)": (
                not self.trusted_proxies
            ),
            "UYREN_TILMATE_PUBLISHED_ONLY must be true": not self.tilmate_published_only,
            "UYREN_PUBLIC_BASE_URL must be https": not self.public_base_url.startswith("https://"),
            "UYREN_DATABASE_URL must not be the development database": self.database_url == _DEV_DATABASE_URL,
            "UYREN_TTS_PROVIDER=say only works on a Mac": self.tts_provider == "say",
        }
        failed = [message for message, bad in problems.items() if bad]
        if failed:
            raise ValueError("Not a production configuration: " + "; ".join(failed))


class RedisOnlySettings(BaseSettings):
    """Just the Redis address, for code that runs at import time (the arq worker class) where the full
    settings must not be required: CI and fresh machines have no .env."""

    model_config = SettingsConfigDict(env_prefix="UYREN_", env_file=".env", extra="ignore", frozen=True)

    redis_url: str = "redis://localhost:6381/0"


class DatabaseOnlySettings(BaseSettings):
    """Just the database address, for migrations: they must not depend on the API's production checks."""

    model_config = SettingsConfigDict(env_prefix="UYREN_", env_file=".env", extra="ignore", frozen=True)

    database_url: str = _DEV_DATABASE_URL


@lru_cache
def get_settings() -> Settings:
    return Settings()
