"""Consent history: every change is a new row; the row with the highest `seq` is the current state."""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, Index, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamped

GRANTED = "granted"
WITHDRAWN = "withdrawn"
NONE = "none"


class Consent(Timestamped, Base):
    __tablename__ = "consents"
    __table_args__ = (Index("ix_consents_user_seq", "user_id", "seq"),)

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    version: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(20))
    birth_year: Mapped[int] = mapped_column(SmallInteger)
    # No longer written (the parent's SMS code is gone); kept so old rows and the schema stay as they are.
    guardian_phone: Mapped[str | None] = mapped_column(String(16))
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # When a parent or guardian confirmed on the learner's device (under-18 learners only).
    guardian_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
