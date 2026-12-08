"""learner_profiles.avatar: any id the app picks (up to 32 characters), or none

Revision ID: d2f4b6c8e0a3
Revises: c1e3a5b7d9f2
Create Date: 2026-12-08 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d2f4b6c8e0a3"
down_revision: str | None = "c1e3a5b7d9f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The column existed (one of a1 … a8, required). It is only widened and made optional: every stored
    # value stays valid, and code running the previous release keeps working while this is applied.
    op.alter_column(
        "learner_profiles",
        "avatar",
        existing_type=sa.String(length=8),
        type_=sa.String(length=32),
        existing_nullable=False,
        nullable=True,
    )


def downgrade() -> None:
    # Longer ids and missing avatars do not fit the old column: they become the first picture.
    op.execute("UPDATE learner_profiles SET avatar = 'a1' WHERE avatar IS NULL OR length(avatar) > 8")
    op.alter_column(
        "learner_profiles",
        "avatar",
        existing_type=sa.String(length=32),
        type_=sa.String(length=8),
        existing_nullable=True,
        nullable=False,
    )
