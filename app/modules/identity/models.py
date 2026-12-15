"""Identity tables: users and refresh tokens (grouped into rotation families)."""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, UniqueConstraint, false, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamped


class User(Timestamped, Base):
    __tablename__ = "users"
    # A phone is unique among live accounts only, so a deleted account's number can sign up again.
    __table_args__ = (
        Index("uq_users_phone_live", "phone", unique=True, postgresql_where=text("deleted_at IS NULL")),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # Null for accounts made with Apple/Google sign-in, and after a deleted account is purged.
    phone: Mapped[str | None] = mapped_column(String(16))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Every set of every level opens at once, with Plus (docs/daily-sets-v1.md, "VIP"). Set only by
    # `scripts/vip.py`, never through the API.
    vip: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # The learner's own "open everything" switch on test servers (docs/dev-flags-v1.md), set through
    # `PUT /v1/dev/flags`. Opens what VIP opens, but only outside prod; prod ignores it.
    dev_open: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class AuthIdentity(Timestamped, Base):
    """An Apple or Google account linked to a learner. One provider account = one learner."""

    __tablename__ = "auth_identities"
    __table_args__ = (UniqueConstraint("provider", "subject", name="uq_auth_identities_provider_subject"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(16))
    subject: Mapped[str] = mapped_column(String(255))


class RefreshToken(Timestamped, Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    family_id: Mapped[uuid.UUID] = mapped_column(index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
