"""mission_turns.words: timed words of a sent answer, for six-skill grading (docs/assessment-v1.md)

Revision ID: f4b6d8e0a2c5
Revises: e3a5c7d9f1b4
Create Date: 2026-12-12 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f4b6d8e0a2c5"
down_revision: str | None = "e3a5c7d9f1b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Nullable: live turns and answers sent before this have no timings; the previous release ignores it.
    op.add_column("mission_turns", sa.Column("words", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("mission_turns", "words")
