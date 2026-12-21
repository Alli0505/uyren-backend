"""Verifies Apple and Google ID tokens against the providers' published keys (JWKS)."""

import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx
import jwt
from jwt.algorithms import RSAAlgorithm

from app.core.clock import Clock, system_clock
from app.core.errors import AppError
from app.modules.identity.email_code import is_gmail

logger = logging.getLogger("uyren.social")
KEYS_TTL_S = 3600
MIN_REFETCH_S = 60  # an unknown key id, or a failed fetch, allows at most one refetch a minute
LEEWAY_S = 30  # clock skew allowed on exp / iat
DEV_TOKEN_PREFIX = "dev:"  # noqa: S105 (a marker, not a secret)
_DEV_ACCOUNT = re.compile(r"[A-Za-z0-9_-]{8,64}")


@dataclass(frozen=True)
class Provider:
    name: str
    issuers: tuple[str, ...]
    jwks_url: str
    hashed_nonce: bool  # Apple signs sha256(nonce); Google signs the nonce as given


APPLE = Provider("apple", ("https://appleid.apple.com",), "https://appleid.apple.com/auth/keys", True)
GOOGLE = Provider(
    "google",
    ("https://accounts.google.com", "accounts.google.com"),
    "https://www.googleapis.com/oauth2/v3/certs",
    False,
)
PROVIDERS = {p.name: p for p in (APPLE, GOOGLE)}


@dataclass(frozen=True)
class VerifiedAccount:
    subject: str  # the provider's stable user id (`sub`)
    email: str | None = None  # only an address Google vouches for


def _google_email(claims: dict[str, Any]) -> str | None:
    """The account's address when Google itself runs it: Gmail, or a Workspace domain (`hd`). Another address
    on a Google account was only checked once and may belong to someone else by now."""
    email = claims.get("email")
    if not isinstance(email, str) or claims.get("email_verified") not in (True, "true"):
        return None
    return email if is_gmail(email) or claims.get("hd") else None


def _invalid() -> AppError:
    return AppError("social_token_invalid", "Sign-in with this provider failed. Try again.", 401)


class SocialVerifier:
    def __init__(
        self,
        http: httpx.AsyncClient,
        apple_client_ids: tuple[str, ...],
        google_client_ids: tuple[str, ...],
        clock: Clock = system_clock,
        require_google_nonce: bool = False,
        accept_dev_tokens: bool = False,
    ) -> None:
        self._http = http
        self.accepts_dev_tokens = accept_dev_tokens
        self._require_google_nonce = require_google_nonce
        self._audiences = {"apple": apple_client_ids, "google": google_client_ids}
        self._clock = clock
        self._keys: dict[str, dict[str, Any]] = {}
        self._fetched_at: dict[str, float] = {}
        self._refetched_at: dict[str, float] = {}
        self._failed_at: dict[str, float] = {}

    async def aclose(self) -> None:
        await self._http.aclose()

    async def verify(
        self, provider_name: str, id_token: str, nonce: str | None = None, max_age_s: int | None = None
    ) -> str:
        """The provider's stable user id (`sub`) for a valid token."""
        return (await self.verify_account(provider_name, id_token, nonce, max_age_s)).subject

    async def verify_account(
        self, provider_name: str, id_token: str, nonce: str | None = None, max_age_s: int | None = None
    ) -> VerifiedAccount:
        """The account a valid token is for.

        `max_age_s` also requires the token to be issued at most that long ago (a fresh sign-in)."""
        if self.accepts_dev_tokens and id_token.startswith(DEV_TOKEN_PREFIX):
            return VerifiedAccount(self._dev_subject(provider_name, id_token))
        provider = PROVIDERS.get(provider_name)
        audiences = self._audiences.get(provider_name, ())
        if provider is None or not audiences:
            raise AppError("provider_disabled", "This sign-in method is not available", 404)
        try:
            kid = jwt.get_unverified_header(id_token).get("kid", "")
            key = await self._key(provider, kid)
            claims = jwt.decode(
                id_token,
                key,
                algorithms=["RS256"],
                audience=list(audiences),
                issuer=list(provider.issuers),
                options={"require": ["exp", "iat", "sub", "iss", "aud"]},
                leeway=LEEWAY_S,
            )
        except (jwt.InvalidTokenError, ValueError, KeyError) as exc:
            raise _invalid() from exc
        self._check_nonce(provider, claims, nonce)
        if max_age_s is not None and self._clock().timestamp() - float(claims["iat"]) > max_age_s:
            raise _invalid()
        email = _google_email(claims) if provider is GOOGLE else None
        return VerifiedAccount(str(claims["sub"]), email)

    @staticmethod
    def _dev_subject(provider_name: str, id_token: str) -> str:
        """Local development only (refused in prod): `dev:<account>` signs in as that made-up account.
        The subject keeps the prefix, so it can never match a real provider's `sub`."""
        account = id_token.removeprefix(DEV_TOKEN_PREFIX)
        if provider_name not in PROVIDERS or not _DEV_ACCOUNT.fullmatch(account):
            raise _invalid()
        return f"{DEV_TOKEN_PREFIX}{account}"

    def _check_nonce(self, provider: Provider, claims: dict[str, Any], nonce: str | None) -> None:
        # Apple must carry a nonce, so a captured token cannot be replayed; Google once the app sends one.
        required = provider.hashed_nonce or self._require_google_nonce
        if required and not nonce:
            raise _invalid()
        if nonce:
            expected = hashlib.sha256(nonce.encode()).hexdigest() if provider.hashed_nonce else nonce
            if claims.get("nonce") != expected:
                raise _invalid()

    async def _key(self, provider: Provider, kid: str) -> Any:
        """Keys are cached for an hour. An unknown key id (the provider rotated keys) triggers one refetch,
        at most once a minute per provider, so random key ids cannot make us hammer the provider."""
        now = time.monotonic()
        keys = self._keys.get(provider.name)
        if now - self._failed_at.get(provider.name, -MIN_REFETCH_S) < MIN_REFETCH_S:
            pass  # the provider just failed: answer from the cache rather than wait on it again
        elif keys is None or now - self._fetched_at.get(provider.name, 0.0) > KEYS_TTL_S:
            keys = await self._fetch(provider)
        elif kid not in keys and now - self._refetched_at.get(provider.name, -MIN_REFETCH_S) >= MIN_REFETCH_S:
            self._refetched_at[provider.name] = now
            keys = await self._fetch(provider)
        if keys is None or kid not in keys:
            raise _invalid()
        return RSAAlgorithm.from_jwk(json.dumps(keys[kid]))

    async def _fetch(self, provider: Provider) -> dict[str, Any] | None:
        try:
            response = await self._http.get(provider.jwks_url, timeout=10)
            response.raise_for_status()
            keys = {k["kid"]: k for k in response.json()["keys"] if "kid" in k}
        except (httpx.HTTPError, ValueError, KeyError):
            logger.warning("Could not fetch %s signing keys", provider.name, exc_info=True)
            self._failed_at[provider.name] = time.monotonic()
            return self._keys.get(provider.name)
        self._keys[provider.name] = keys
        self._fetched_at[provider.name] = time.monotonic()
        return keys
