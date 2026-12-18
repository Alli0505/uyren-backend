"""Drop users.phone and consents.guardian_phone: sign-in is Google only, with no phone or SMS anywhere

Revision ID: c7e9a1b3d5f7
Revises: b6d8f0a2c4e8
Create Date: 2026-12-18 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c7e9a1b3d5f7"
down_revision: str | None = "b6d8f0a2c4e8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The previous release still reads users.phone: deploy this together with the code that stops using it.
    op.drop_index("uq_users_phone_live", table_name="users", postgresql_where=sa.text("deleted_at IS NULL"))
    op.drop_column("users", "phone")
    op.drop_column("consents", "guardian_phone")


def downgrade() -> None:
    # The numbers themselves are gone; the columns come back empty.
    op.add_column("consents", sa.Column("guardian_phone", sa.String(length=16), nullable=True))
    op.add_column("users", sa.Column("phone", sa.String(length=16), nullable=True))
    op.create_index(
        "uq_users_phone_live", "users", ["phone"], unique=True, postgresql_where=sa.text("deleted_at IS NULL")
    )
