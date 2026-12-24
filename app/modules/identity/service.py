"""Sign-in with Apple or Google, and refresh-token rotation with reuse detection."""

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
from app.modules.identity.apple_tokens import AppleTokens
from app.modules.identity.email_code import email_code
from app.modules.identity.limits import SignInLimiter
from app.modules.identity.models import AuthIdentity, User
from app.modules.identity.schemas import TokenPairOut, UserOut
from app.modules.identity.tokens import AccessTokens, hash_refresh_token, new_refresh_token
from app.modules.remote.service import remote_values


def _invalid() -> AppError:
    return AppError("token_invalid", "Sign in again.", 401)


class AuthService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        limits: SignInLimiter,
        clock: Clock,
        invites: InviteGate | None = None,
    ) -> None:
        self._session = session
        self._settings = settings
        self._limits = limits
        self._clock = clock
        self._invites = invites
        self._access = AccessTokens(settings, clock)

    async def _admit_new_learner(self, ip: str, invite_code: str | None) -> uuid.UUID | None:
        """Checks run before a new account is made: the per-address cap, whether sign-up is open, and in beta
        mode an invite, one use of which is taken in this transaction. Firebase's `new_accounts` and
        `invite_only` (docs/remote-config-v1.md) come before the settings."""
        await self._limits.check_new_account(ip)
        remote = await remote_values(self._session)
        if remote.new_accounts is False:
            raise AppError("signup_unavailable", "New accounts are closed right now. Try again later.", 503)
        invite_only = self._settings.beta_mode if remote.invite_only is None else remote.invite_only
        if not invite_only or self._invites is None:
            return None
        return await self._invites.take(self._session, invite_code, ip, self._clock())

    async def social_sign_in(
        self, provider: str, subject: str, ip: str, invite_code: str | None = None, email: str | None = None
    ) -> TokenPairOut:
        """`subject` and `email` are verified by SocialVerifier. A deleted learner's identity starts a new
        learner. The address itself is not kept, only its code."""
        code = self._email_code(email)
        identity = await self._live_identity(provider, subject)
        if identity is not None:
            identity.email_code = code
            return await self._sign_in(identity.user_id, is_new=False)
        invite_id = await self._admit_new_learner(ip, invite_code)
        try:
            user_id = await self._link_new_learner(provider, subject, code)
            if invite_id is not None:
                await record_use(self._session, invite_id, user_id, self._clock())
        except IntegrityError:
            # A parallel first sign-in with the same account won the race: sign in to its learner.
            await self._session.rollback()
            identity = await self._live_identity(provider, subject)
            if identity is None:
                raise
            identity.email_code = code
            return await self._sign_in(identity.user_id, is_new=False)
        pair = await self._sign_in(user_id, is_new=True)
        await self._limits.count_new_account(ip)
        return pair

    async def keep_apple_token(self, apple: AppleTokens, subject: str, code: str) -> None:
        """Stores what ends our access to this Apple account later. A failed exchange keeps the old one."""
        token = await apple.exchange(code, subject)
        if token is None:
            return
        identity = await self._live_identity("apple", subject)
        if identity is not None:
            identity.apple_token = token
            await self._session.commit()

    def _email_code(self, email: str | None) -> str | None:
        """None for an address we cannot read: that must never stop a sign-in."""
        try:
            return email_code(self._settings.jwt_secret, email) if email is not None else None
        except ValueError:
            return None

    async def _live_identity(self, provider: str, subject: str) -> AuthIdentity | None:
        return await repo.live_identity(self._session, provider, subject)

    async def _link_new_learner(self, provider: str, subject: str, code: str | None) -> uuid.UUID:
        user = User()
        self._session.add(user)
        await self._session.flush()
        # A previous (deleted, not yet purged) learner may still hold this identity; the new learner takes it
        # over. A live learner's identity is never taken: the insert then fails on the unique constraint.
        # Its Apple token comes along: the access is in use again, and ends when the new learner is erased.
        deleted_learners = select(User.id).where(User.deleted_at.is_not(None))
        apple_token = await self._session.scalar(
            delete(AuthIdentity)
            .where(
                AuthIdentity.provider == provider,
                AuthIdentity.subject == subject,
                AuthIdentity.user_id.in_(deleted_learners),
            )
            .returning(AuthIdentity.apple_token)
        )
        self._session.add(
            AuthIdentity(
                user_id=user.id,
                provider=provider,
                subject=subject,
                email_code=code,
                apple_token=apple_token,
            )
        )
        await self._session.flush()
        return user.id

    async def _sign_in(self, user_id: uuid.UUID, is_new: bool) -> TokenPairOut:
        pair = await self._issue(user_id, is_new, family_id=uuid.uuid4())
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
        pair = await self._issue(user.id, False, family_id=stored.family_id)
        await self._session.commit()
        return pair

    async def logout(self, refresh_token: str) -> None:
        stored = await repo.find_refresh_token(self._session, hash_refresh_token(refresh_token))
        if stored is not None:
            await repo.revoke_family(self._session, stored.family_id, self._clock())
            await self._session.commit()

    async def _issue(self, user_id: uuid.UUID, is_new: bool, family_id: uuid.UUID) -> TokenPairOut:
        refresh = new_refresh_token()
        expires_at = self._clock() + timedelta(seconds=self._settings.refresh_token_ttl_s)
        await repo.add_refresh_token(
            self._session, user_id, family_id, hash_refresh_token(refresh), expires_at
        )
        return TokenPairOut(
            access_token=self._access.issue(user_id),
            refresh_token=refresh,
            expires_in_s=self._settings.access_token_ttl_s,
            user=UserOut(id=user_id, is_new=is_new),
        )
