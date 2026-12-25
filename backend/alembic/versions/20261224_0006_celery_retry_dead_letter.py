"""Celery 重试字段与死信任务表

Revision ID: 20261224_0006
Revises: 20261223_0005
Create Date: 2026-12-24 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "20261224_0006"
down_revision: str | Sequence[str] | None = "20261223_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "screening_tasks",
        sa.Column("retry_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column(
        "screening_tasks",
        sa.Column("max_retries", sa.Integer(), server_default=sa.text("3"), nullable=False),
    )
    op.add_column(
        "screening_tasks",
        sa.Column("last_error_code", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "screening_tasks",
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "screening_tasks",
        sa.Column("dead_lettered_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "dead_letter_tasks",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=True),
        sa.Column("task_code", sa.String(length=36), nullable=True),
        sa.Column("celery_task_id", sa.String(length=64), nullable=True),
        sa.Column("task_name", sa.String(length=64), nullable=False),
        sa.Column("queue_name", sa.String(length=64), nullable=False),
        sa.Column("args_json", sa.JSON(), nullable=False),
        sa.Column("kwargs_json", sa.JSON(), nullable=False),
        sa.Column("error_code", sa.String(length=64), nullable=False),
        sa.Column("error_type", sa.String(length=128), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=False),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("max_retries", sa.Integer(), nullable=False),
        sa.Column("trace_id", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("handled_by_user_id", sa.Integer(), nullable=True),
        sa.Column("handled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("handling_note", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["task_id"], ["screening_tasks.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["handled_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_dead_letter_tasks_task_id",
        "dead_letter_tasks",
        ["task_id"],
        unique=False,
    )
    op.create_index(
        "ix_dead_letter_tasks_task_code",
        "dead_letter_tasks",
        ["task_code"],
        unique=False,
    )
    op.create_index(
        "ix_dead_letter_tasks_celery_task_id",
        "dead_letter_tasks",
        ["celery_task_id"],
        unique=False,
    )
    op.create_index(
        "ix_dead_letter_tasks_status_created",
        "dead_letter_tasks",
        ["status", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    # MySQL 不允许先删除外键依赖的 task_id 索引；直接删表会同步清理外键与索引。
    op.drop_table("dead_letter_tasks")
    op.drop_column("screening_tasks", "dead_lettered_at")
    op.drop_column("screening_tasks", "next_retry_at")
    op.drop_column("screening_tasks", "last_error_code")
    op.drop_column("screening_tasks", "max_retries")
    op.drop_column("screening_tasks", "retry_count")