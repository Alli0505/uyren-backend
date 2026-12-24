"""Ends Uyren's access to an Apple account when the learner deletes theirs (App Store rule 5.1.1(v)).

At sign-in the app sends Apple's one-time authorization code. We exchange it for a refresh token and store
that encrypted; the erase job revokes it. The encryption key comes from `UYREN_JWT_SECRET`, so a copy of the
database alone does not give anyone the tokens. After a new secret old tokens
cannot be read, until the next sign-in.
"""

import base64
import hashlib
import hmac
import logging
from datetime import timedelta

import httpx
import jwt
from cryptography.fernet import Fernet, InvalidToken

from app.core.clock import Clock, system_clock
from app.core.config import Settings
from app.core.ec_key import load_ec_key

logger = logging.getLogger("uyren.apple")
ISSUER = "https://appleid.apple.com"
TOKEN_URL = f"{ISSUER}/auth/token"
REVOKE_URL = f"{ISSUER}/auth/revoke"
CLIENT_SECRET_TTL = timedelta(minutes=5)
TIMEOUT_S = 5.0  # the exchange runs inside a sign-in
_PURPOSE = b"uyren:apple-token:v1"
_KEY_SETTINGS = ("apple_sign_in_key_id", "apple_sign_in_team_id", "apple_sign_in_key")


def _error(response: httpx.Response) -> str:
    """Apple's error code only: never the body, which could hold a token."""
    try:
        body = response.json()
    except ValueError:
        return "unreadable"
    return str(body.get("error")) if isinstance(body, dict) else "unreadable"


class AppleTokens:
    def __init__(
        self,
        client_id: str,
        key_id: str,
        team_id: str,
        key: str,
        secret: str,
        http: httpx.AsyncClient,
        clock: Clock = system_clock,
    ) -> None:
        self._client_id = client_id
        self._key_id = key_id
        self._team_id = team_id
        self._key = load_ec_key(key, "Apple sign-in key (UYREN_APPLE_SIGN_IN_KEY)")
        digest = hmac.digest(secret.encode(), _PURPOSE, hashlib.sha256)
        self._box = Fernet(base64.urlsafe_b64encode(digest))
        self._http = http
        self._clock = clock

    def _client_secret(self) -> str:
        now = self._clock()
        claims = {
            "iss": self._team_id,
            "iat": int(now.timestamp()),
            "exp": int((now + CLIENT_SECRET_TTL).timestamp()),
            "aud": ISSUER,
            "sub": self._client_id,
        }
        return jwt.encode(claims, self._key, algorithm="ES256", headers={"kid": self._key_id})

    async def _post(self, url: str, fields: dict[str, str]) -> httpx.Response:
        form = {"client_id": self._client_id, "client_secret": self._client_secret(), **fields}
        return await self._http.post(url, data=form, timeout=TIMEOUT_S)

    async def exchange(self, code: str, subject: str) -> str | None:
        """The encrypted refresh token for a sign-in's code; None when Apple gives none, or when the code
        belongs to another Apple account. Never raises: a sign-in must not fail because of this."""
        try:
            response = await self._post(TOKEN_URL, {"grant_type": "authorization_code", "code": code})
            if response.status_code != httpx.codes.OK:
                logger.warning("Apple refused a sign-in code: %s %s", response.status_code, _error(response))
                return None
            body = response.json()
            # Straight from Apple over TLS, so the signature adds nothing here.
            claims = jwt.decode(body["id_token"], options={"verify_signature": False})
            token = body["refresh_token"]
        except (httpx.HTTPError, jwt.InvalidTokenError, ValueError, KeyError, TypeError) as exc:
            logger.warning("Could not exchange an Apple sign-in code: %s", type(exc).__name__)
            return None
        if claims.get("sub") != subject or not isinstance(token, str) or not token:
            logger.warning("Apple's answer does not match the sign-in; its token is not kept")
            return None
        return self._box.encrypt(token.encode()).decode()

    async def revoke(self, sealed: str) -> bool:
        """True when there is nothing left to revoke; False when it should be tried again later. Apple answers
        200 for a token that is already invalid too."""
        try:
            token = self._box.decrypt(sealed.encode()).decode()
        except InvalidToken:
            logger.error("A stored Apple token cannot be read (was UYREN_JWT_SECRET changed?); not revoked")
            return True
        try:
            response = await self._post(REVOKE_URL, {"token": token, "token_type_hint": "refresh_token"})
        except httpx.HTTPError as exc:
            logger.warning("Could not reach Apple to revoke access: %s", type(exc).__name__)
            return False
        if response.status_code == httpx.codes.OK:
            return True
        logger.warning("Apple refused to revoke access: %s %s", response.status_code, _error(response))
        return False


def build_apple_tokens(
    settings: Settings, http: httpx.AsyncClient, clock: Clock = system_clock
) -> AppleTokens | None:
    """None without the Sign in with Apple key: then no token is kept and none can be revoked. The app's id is
    the first of `UYREN_APPLE_CLIENT_IDS`."""
    missing = [name for name in _KEY_SETTINGS if not getattr(settings, name)]
    key = settings.apple_sign_in_key
    if missing or key is None or not settings.apple_client_ids:
        if settings.apple_client_ids:
            names = ", ".join(f"UYREN_{name.upper()}" for name in missing)
            logger.warning("Apple access is not revoked when an account is deleted: %s not set", names)
        return None
    return AppleTokens(
        client_id=settings.apple_client_ids[0],
        key_id=str(settings.apple_sign_in_key_id),
        team_id=str(settings.apple_sign_in_team_id),
        key=key.get_secret_value(),
        secret=settings.jwt_secret,
        http=http,
        clock=clock,
    )
