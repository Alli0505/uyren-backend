"""The last good settings read from Firebase Remote Config (docs/remote-config-v1.md)

Revision ID: e9a1c3d5f7b8
Revises: d8f0b2c4e6a9
Create Date: 2026-12-21 13:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e9a1c3d5f7b8"
down_revision: str | None = "d8f0b2c4e6a9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "remote_config",
        sa.Column("id", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("values", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("template_version", sa.String(length=32), nullable=True),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_remote_config_one_row")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_remote_config")),
    )


def downgrade() -> None:
    op.drop_table("remote_config")
