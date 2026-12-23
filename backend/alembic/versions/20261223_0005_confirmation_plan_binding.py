"""确认令牌绑定计划步骤

Revision ID: 20261223_0005
Revises: 20261215_0004
Create Date: 2026-12-23 12:45:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261223_0005"
down_revision: str | Sequence[str] | None = "20261215_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("confirmation_tokens", sa.Column("plan_id", sa.String(length=64), nullable=True))
    op.add_column("confirmation_tokens", sa.Column("step_id", sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column("confirmation_tokens", "step_id")
    op.drop_column("confirmation_tokens", "plan_id")
