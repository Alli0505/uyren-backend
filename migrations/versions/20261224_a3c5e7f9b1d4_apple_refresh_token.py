"""Apple's refresh token, encrypted, to end the access when the account is deleted (docs/api-v1.md)

Revision ID: a3c5e7f9b1d4
Revises: f0b2d4e6a8c0
Create Date: 2026-12-24 15:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a3c5e7f9b1d4"
down_revision: str | None = "f0b2d4e6a8c0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("auth_identities", sa.Column("apple_token", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("auth_identities", "apple_token")
