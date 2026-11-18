"""Sign-in by phone OTP and refresh-token rotation with reuse detection."""

import uuid
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import AppError
from app.modules.identity import repository as repo
from app.modules.identity.otp import OtpService
from app.modules.identity.phone import normalize_phone
from app.modules.identity.schemas import TokenPairOut, UserOut
from app.modules.identity.tokens import AccessTokens, hash_refresh_token, new_refresh_token


def _invalid() -> AppError:
    return AppError("token_invalid", "Sign in again.", 401)


LOGIN = "login"


class AuthService:
    def __init__(self, session: AsyncSession, settings: Settings, otp: OtpService, clock: Clock) -> None:
        self._session = session
        self._settings = settings
        self._otp = otp
        self._clock = clock
        self._access = AccessTokens(settings, clock)

    async def request_otp(self, raw_phone: str, ip: str) -> dict[str, int]:
        phone = normalize_phone(raw_phone, self._settings.allowed_phone_regions)
        return await self._otp.request(phone, purpose=LOGIN, ip=ip)

    async def verify_otp(self, raw_phone: str, code: str) -> TokenPairOut:
        phone = normalize_phone(raw_phone, self._settings.allowed_phone_regions)
        await self._otp.verify(phone, code, purpose=LOGIN)
        user = await repo.find_user_by_phone(self._session, phone)
        is_new = user is None
        if user is None:
            user = await repo.create_user(self._session, phone)
        pair = await self._issue(user.id, user.phone, is_new, family_id=uuid.uuid4())
        await self._session.commit()
        return pair

    async def refresh(self, refresh_token: str) -> TokenPairOut:
        now = self._clock()
        stored = await repo.find_refresh_token(self._session, hash_refresh_token(refresh_token))
        if stored is None or stored.revoked_at is not None:
            raise _invalid()
        if stored.used_at is not None:
            await repo.revoke_family(self._session, stored.family_id, now)
            await self._session.commit()
            raise _invalid()
        if stored.expires_at <= now:
            raise AppError("token_expired", "The session has expired.", 401)
        user = await repo.get_user(self._session, stored.user_id)
        if user is None:
            raise _invalid()
        await repo.mark_used(self._session, stored.id, now)
        pair = await self._issue(user.id, user.phone, False, family_id=stored.family_id)
        await self._session.commit()
        return pair

    async def logout(self, refresh_token: str) -> None:
        stored = await repo.find_refresh_token(self._session, hash_refresh_token(refresh_token))
        if stored is not None:
            await repo.revoke_family(self._session, stored.family_id, self._clock())
            await self._session.commit()

    async def _issue(
        self, user_id: uuid.UUID, phone: str, is_new: bool, family_id: uuid.UUID
    ) -> TokenPairOut:
        refresh = new_refresh_token()
        expires_at = self._clock() + timedelta(seconds=self._settings.refresh_token_ttl_s)
        await repo.add_refresh_token(
            self._session, user_id, family_id, hash_refresh_token(refresh), expires_at
        )
        return TokenPairOut(
            access_token=self._access.issue(user_id),
            refresh_token=refresh,
            expires_in_s=self._settings.access_token_ttl_s,
            user=UserOut(id=user_id, phone=phone, is_new=is_new),
        )
