"""Agent 事件表

Revision ID: 20261215_0004
Revises: 20261215_0003
Create Date: 2026-12-15 05:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261215_0004"
down_revision: str | Sequence[str] | None = "20261215_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_events",
        sa.Column("thread_id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.ForeignKeyConstraint(["thread_id"], ["agent_threads.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_agent_events_thread_id_id",
        "agent_events",
        ["thread_id", "id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_agent_events_thread_id_id", table_name="agent_events")
    op.drop_table("agent_events")
