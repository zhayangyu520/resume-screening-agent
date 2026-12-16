"""筛选结果明细字段

Revision ID: 20261215_0003
Revises: 20261215_0002
Create Date: 2026-12-15 04:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261215_0003"
down_revision: str | Sequence[str] | None = "20261215_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("screening_results", sa.Column("skill_matches_json", sa.JSON(), nullable=True))
    op.add_column("screening_results", sa.Column("hard_conditions_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("screening_results", "hard_conditions_json")
    op.drop_column("screening_results", "skill_matches_json")
