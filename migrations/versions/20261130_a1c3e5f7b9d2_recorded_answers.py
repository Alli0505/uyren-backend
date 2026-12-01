"""recorded answers: turns stored before transcription

Revision ID: a1c3e5f7b9d2
Revises: f9d3278b777e
Create Date: 2026-11-30 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a1c3e5f7b9d2"
down_revision: str | None = "f9d3278b777e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "mission_turns",
        sa.Column("needs_transcript", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("mission_turns", "needs_transcript")
