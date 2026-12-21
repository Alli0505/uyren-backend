"""When the retention job erased a run's, text's or answer's content (docs/retention-v1.md)

Revision ID: d8f0b2c4e6a9
Revises: c7e9a1b3d5f7
Create Date: 2026-12-21 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d8f0b2c4e6a9"
down_revision: str | None = "c7e9a1b3d5f7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("mission_runs", "writing_attempts", "comprehension_runs")


def upgrade() -> None:
    for table in TABLES:
        op.add_column(table, sa.Column("content_erased_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    for table in TABLES:
        op.drop_column(table, "content_erased_at")
