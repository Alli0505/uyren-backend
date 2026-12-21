"""A one-way code of the Google account's email, to recognise the VIP list (docs/remote-config-v1.md)

Revision ID: f0b2d4e6a8c0
Revises: e9a1c3d5f7b8
Create Date: 2026-12-21 15:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f0b2d4e6a8c0"
down_revision: str | None = "e9a1c3d5f7b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("auth_identities", sa.Column("email_code", sa.String(length=64), nullable=True))


def downgrade() -> None:
    op.drop_column("auth_identities", "email_code")
