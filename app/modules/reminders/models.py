"""Push devices, the learner's reminder choice and the log of reminders sent (docs/reminders-v1.md)."""

import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

PLATFORMS = ("ios", "android")
LANGS = ("en", "kk", "ru")
DEFAULT_LANG = "en"
TOKEN_MAX_LENGTH = 512
DEFAULT_ENABLED = True
DEFAULT_HOUR = 19
EARLIEST_HOUR, LATEST_HOUR = 8, 21


class PushDevice(Base):
    __tablename__ = "push_devices"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # APNs or FCM token; unique, so a phone shared by two accounts reaches only the last one to register.
    token: Mapped[str] = mapped_column(String(TOKEN_MAX_LENGTH), unique=True)
    platform: Mapped[str] = mapped_column(String(8))
    lang: Mapped[str] = mapped_column(String(2))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Set when the push service reports the token invalid; registering it again clears it.
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ReminderSetting(Base):
    __tablename__ = "reminder_settings"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean)
    hour: Mapped[int] = mapped_column(SmallInteger)  # Almaty hour, 8..21
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ReminderSent(Base):
    __tablename__ = "reminders_sent"
    __table_args__ = (UniqueConstraint("user_id", "day"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    day: Mapped[date] = mapped_column(Date)  # Almaty day
    kind: Mapped[str] = mapped_column(String(8))
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
