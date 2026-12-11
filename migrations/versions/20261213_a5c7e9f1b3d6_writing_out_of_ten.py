"""writing out of 10: graded texts move from tilmate's 6 to 10 (2.5 a criterion, 0.5 a sub-criterion)

Revision ID: a5c7e9f1b3d6
Revises: f4b6d8e0a2c5
Create Date: 2026-12-13 10:00:00.000000
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "a5c7e9f1b3d6"
down_revision: str | None = "f4b6d8e0a2c5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD, NEW = 6.0, 10.0


def _rescaled(report: dict[str, Any], factor: float, new_max: float) -> dict[str, Any]:
    """The same report on another scale: totals, criterion scores and every sub-criterion's max and score."""
    criteria = {
        name: [
            {**s, "max": round(s["max"] * factor, 2), "score": round(s["score"] * factor, 2)} for s in subs
        ]
        for name, subs in (report.get("criteria") or {}).items()
    }
    return {
        **report,
        "max_total": new_max,
        "total": round(float(report.get("total") or 0) * factor, 2),
        "scores": {k: round(float(v) * factor, 2) for k, v in (report.get("scores") or {}).items()},
        "criteria": criteria,
    }


def _moved(
    total: float | None, report: dict[str, Any] | None, from_max: float, to_max: float
) -> tuple[float | None, dict[str, Any] | None] | None:
    """A text's (total, report) on the new scale, or None when there is nothing to change. A report says
    which scale it is on; a total with no report was on tilmate's 6 like every text before this."""
    if report is not None and float(report.get("max_total") or OLD) != from_max:
        return None  # already on the target scale
    if total is None and report is None:
        return None
    factor = to_max / from_max
    return (
        None if total is None else round(total * factor, 2),
        None if report is None else _rescaled(report, factor, to_max),
    )


def _move(from_max: float, to_max: float) -> None:
    conn = op.get_bind()
    table = sa.table(
        "writing_attempts",
        sa.column("id"),
        sa.column("total", sa.Float),
        sa.column("report", sa.dialects.postgresql.JSONB),
    )
    scored = sa.or_(table.c.report.is_not(None), table.c.total.is_not(None))
    rows = conn.execute(sa.select(table.c.id, table.c.total, table.c.report).where(scored)).all()
    for row_id, total, report in rows:
        moved = _moved(total, report, from_max, to_max)
        if moved is not None:
            new_total, new_report = moved
            conn.execute(
                table.update().where(table.c.id == row_id).values(total=new_total, report=new_report)
            )


def upgrade() -> None:
    _move(OLD, NEW)


def downgrade() -> None:
    _move(NEW, OLD)
