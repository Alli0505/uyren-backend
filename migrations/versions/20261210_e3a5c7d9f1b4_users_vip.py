"""users.vip: the owner's own accounts open every set at once (docs/daily-sets-v1.md)

Revision ID: e3a5c7d9f1b4
Revises: d2f4b6c8e0a3
Create Date: 2026-12-10 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e3a5c7d9f1b4"
down_revision: str | None = "d2f4b6c8e0a3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A new column with a default: existing rows read false, and the previous release ignores it.
    op.add_column("users", sa.Column("vip", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    op.drop_column("users", "vip")
