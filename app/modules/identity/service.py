"""Sign-in by phone OTP and refresh-token rotation with reuse detection."""

import uuid
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock
from app.core.config import Settings
from app.core.errors import AppError
from app.modules.beta.invites import InviteGate, record_use
from app.modules.identity import repository as repo
from app.modules.identity.models import AuthIdentity, User
from app.modules.identity.otp import OtpService
from app.modules.identity.phone import normalize_phone
from app.modules.identity.schemas import TokenPairOut, UserOut
from app.modules.identity.tokens import AccessTokens, hash_refresh_token, new_refresh_token


def _invalid() -> AppError:
    return AppError("token_invalid", "Sign in again.", 401)


LOGIN = "login"


class AuthService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        otp: OtpService,
        clock: Clock,
        invites: InviteGate | None = None,
    ) -> None:
        self._session = session
        self._settings = settings
        self._otp = otp
        self._clock = clock
        self._invites = invites
        self._access = AccessTokens(settings, clock)

    async def request_otp(self, raw_phone: str, ip: str) -> dict[str, int]:
        phone = normalize_phone(raw_phone, self._settings.allowed_phone_regions)
        known = await repo.find_user_by_phone(self._session, phone) is not None
        return await self._otp.request(phone, purpose=LOGIN, ip=ip, known_phone=known)

    async def _admit_new_learner(self, ip: str, invite_code: str | None) -> uuid.UUID | None:
        """Checks run before a new account is made (and before a sign-in code is used): the per-address cap,
        and in beta mode an invite, one use of which is taken in this transaction."""
        await self._otp.check_new_account(ip)
        if not self._settings.beta_mode or self._invites is None:
            return None
        return await self._invites.take(self._session, invite_code, ip, self._clock())

    async def verify_otp(
        self, raw_phone: str, code: str, ip: str, invite_code: str | None = None
    ) -> TokenPairOut:
        phone = normalize_phone(raw_phone, self._settings.allowed_phone_regions)
        user = await repo.find_user_by_phone(self._session, phone)
        invite_id = None
        if user is None:
            # The code is checked first without using it up: a number without an account answers exactly like
            # one with an account until the code is right (no existence oracle), and an invite refusal leaves
            # the right code valid for the retry with the invite.
            await self._otp.check(phone, code, purpose=LOGIN, ip=ip)
            invite_id = await self._admit_new_learner(ip, invite_code)
        try:
            await self._otp.verify(phone, code, purpose=LOGIN, ip=ip)
        except AppError:
            await self._session.rollback()  # gives the invite use back
            raise
        if user is None:
            user = await repo.find_user_by_phone(self._session, phone)
            if user is not None and invite_id is not None:  # signed up meanwhile by a parallel request
                await self._invites.give_back(self._session, invite_id)  # type: ignore[union-attr]
        is_new = user is None
        if user is None:
            user = await repo.create_user(self._session, phone)
            if invite_id is not None:
                await record_use(self._session, invite_id, user.id, self._clock())
        pair = await self._issue(user.id, user.phone, is_new, family_id=uuid.uuid4())
        await self._session.commit()
        if is_new:
            await self._otp.count_new_account(ip)
        return pair

    async def social_sign_in(
        self, provider: str, subject: str, ip: str, invite_code: str | None = None
    ) -> TokenPairOut:
        """`subject` is verified by SocialVerifier. A deleted learner's identity starts a new learner."""
        identity = await self._live_identity(provider, subject)
        if identity is not None:
            return await self._sign_in(identity.user_id, is_new=False)
        invite_id = await self._admit_new_learner(ip, invite_code)
        try:
            user_id = await self._link_new_learner(provider, subject)
            if invite_id is not None:
                await record_use(self._session, invite_id, user_id, self._clock())
        except IntegrityError:
            # A parallel first sign-in with the same account won the race: sign in to its learner.
            await self._session.rollback()
            identity = await self._live_identity(provider, subject)
            if identity is None:
                raise
            return await self._sign_in(identity.user_id, is_new=False)
        pair = await self._sign_in(user_id, is_new=True)
        await self._otp.count_new_account(ip)
        return pair

    async def _live_identity(self, provider: str, subject: str) -> AuthIdentity | None:
        return await self._session.scalar(
            select(AuthIdentity)
            .join(User, User.id == AuthIdentity.user_id)
            .where(
                AuthIdentity.provider == provider, AuthIdentity.subject == subject, User.deleted_at.is_(None)
            )
        )

    async def _link_new_learner(self, provider: str, subject: str) -> uuid.UUID:
        user = User(phone=None)
        self._session.add(user)
        await self._session.flush()
        # A previous (deleted, not yet purged) learner may still hold this identity; the new learner takes it
        # over. A live learner's identity is never taken: the insert then fails on the unique constraint.
        deleted_learners = select(User.id).where(User.deleted_at.is_not(None))
        await self._session.execute(
            delete(AuthIdentity).where(
                AuthIdentity.provider == provider,
                AuthIdentity.subject == subject,
                AuthIdentity.user_id.in_(deleted_learners),
            )
        )
        self._session.add(AuthIdentity(user_id=user.id, provider=provider, subject=subject))
        await self._session.flush()
        return user.id

    async def _sign_in(self, user_id: uuid.UUID, is_new: bool) -> TokenPairOut:
        pair = await self._issue(user_id, None, is_new, family_id=uuid.uuid4())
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
        self, user_id: uuid.UUID, phone: str | None, is_new: bool, family_id: uuid.UUID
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
