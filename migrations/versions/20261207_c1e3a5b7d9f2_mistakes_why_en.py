"""mistakes.why_en: the English explanation of a fix

Revision ID: c1e3a5b7d9f2
Revises: b8d0f2a4c6e9
Create Date: 2026-12-07 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c1e3a5b7d9f2"
down_revision: str | None = "b8d0f2a4c6e9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Existing fixes have no English explanation: "" (the app then shows none).
    op.add_column("mistakes", sa.Column("why_en", sa.Text(), server_default="", nullable=False))


def downgrade() -> None:
    op.drop_column("mistakes", "why_en")
