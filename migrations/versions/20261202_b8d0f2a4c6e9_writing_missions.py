"""writing missions

Revision ID: b8d0f2a4c6e9
Revises: a7c9e1b3d5f8
Create Date: 2026-12-02 15:15:49.615633
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b8d0f2a4c6e9"
down_revision: str | None = "a7c9e1b3d5f8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_TARGET = (
    "(kind IN ('task', 'checkpoint') AND tilmate_task_id IS NOT NULL AND library_id IS NULL"
    " AND library_source IS NULL)"
    " OR (kind IN ('listening', 'reading') AND tilmate_task_id IS NULL AND library_source = kind"
    " AND library_id IS NOT NULL)"
)
_TARGET = (
    "(kind IN ('task', 'checkpoint') AND tilmate_task_id IS NOT NULL AND library_id IS NULL"
    " AND library_source IS NULL AND writing_task_id IS NULL)"
    " OR (kind IN ('listening', 'reading') AND tilmate_task_id IS NULL AND library_source = kind"
    " AND library_id IS NOT NULL AND writing_task_id IS NULL)"
    " OR (kind = 'writing' AND writing_task_id IS NOT NULL AND tilmate_task_id IS NULL"
    " AND library_id IS NULL AND library_source IS NULL)"
)


def upgrade() -> None:
    op.add_column("missions", sa.Column("writing_task_id", sa.String(length=24), nullable=True))
    op.create_index(op.f("ix_missions_writing_task_id"), "missions", ["writing_task_id"], unique=False)
    op.create_foreign_key(
        op.f("fk_missions_writing_task_id_writing_tasks"),
        "missions",
        "writing_tasks",
        ["writing_task_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    # Autogenerate does not see check constraints: rewritten by hand (docs/writing-v1.md).
    op.drop_constraint(op.f("ck_missions_target"), "missions", type_="check")
    op.create_check_constraint(op.f("ck_missions_target"), "missions", _TARGET)


def downgrade() -> None:
    # Fails while any writing mission exists: delete those curriculum versions first.
    op.drop_constraint(op.f("ck_missions_target"), "missions", type_="check")
    op.create_check_constraint(op.f("ck_missions_target"), "missions", _OLD_TARGET)
    op.drop_constraint(op.f("fk_missions_writing_task_id_writing_tasks"), "missions", type_="foreignkey")
    op.drop_index(op.f("ix_missions_writing_task_id"), table_name="missions")
    op.drop_column("missions", "writing_task_id")
