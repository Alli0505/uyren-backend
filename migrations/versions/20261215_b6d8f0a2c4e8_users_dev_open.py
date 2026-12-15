"""users.dev_open: a learner's own "open everything" switch on test servers (docs/dev-flags-v1.md)

Revision ID: b6d8f0a2c4e8
Revises: a5c7e9f1b3d6
Create Date: 2026-12-15 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b6d8f0a2c4e8"
down_revision: str | None = "a5c7e9f1b3d6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A new column with a default: existing rows read false, and the previous release ignores it.
    op.add_column("users", sa.Column("dev_open", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    op.drop_column("users", "dev_open")
