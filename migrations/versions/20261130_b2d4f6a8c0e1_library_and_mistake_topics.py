"""library copy of tilmate practice content; grammar topic on mistakes

Revision ID: b2d4f6a8c0e1
Revises: a1c3e5f7b9d2
Create Date: 2026-11-30 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b2d4f6a8c0e1"
down_revision: str | None = "a1c3e5f7b9d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "library_items",
        sa.Column("source", sa.String(length=24), nullable=False),
        sa.Column("id", sa.String(length=48), nullable=False),
        sa.Column("level", sa.String(length=2), nullable=True),
        sa.Column("topic", sa.String(length=24), nullable=True),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("payload_hash", sa.String(length=32), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("source", "id", name=op.f("pk_library_items")),
    )
    op.create_index("ix_library_items_source_level_topic", "library_items", ["source", "level", "topic"])
    op.add_column("mistakes", sa.Column("topic_id", sa.String(length=24), nullable=True))


def downgrade() -> None:
    op.drop_column("mistakes", "topic_id")
    op.drop_index("ix_library_items_source_level_topic", table_name="library_items")
    op.drop_table("library_items")
