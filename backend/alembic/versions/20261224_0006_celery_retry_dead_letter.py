"""Celery 自动重试字段与死信任务表的数据库迁移。

职责：
- 给 screening_tasks 增加重试次数、错误码、下次重试时间和死信时间字段；
- 新建 dead_letter_tasks 保存终态失败的参数快照、安全错误摘要和人工处理状态；
- 创建查询索引和指向任务/用户的级联外键。

上游调用方：Alembic 在执行 upgrade/downgrade 时调用本版本。
下游依赖：screening_tasks、users 表；后续 ORM 模型必须与本迁移保持一致。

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
    """把任务重试字段和死信表添加到数据库。

    参数：无。
    返回：None；Alembic 通过 op 生成并执行 DDL。

    【被谁调用】：alembic upgrade head 或部署脚本执行迁移时调用。
    【调用了谁】：op.add_column、op.create_table、op.create_index。
    """
    # 第一步：给筛选任务补充“等待重试”所需的状态字段；
    # server_default 保证存量任务迁移后仍有合法的 0 次重试和默认 3 次上限。
    # retry_count/max_retries 用于展示和计算重试预算，last_error_code 保存安全错误码。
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

    # 第二步：建死信事实表。task_id 使用 SET NULL，保证原任务被清理后仍能保留处理现场；
    # error_message 只存安全摘要，args_json/kwargs_json 用于管理员核对重投入口。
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
    # 第三步：按常见查询路径建立索引：按任务查、按任务编号查、按 Celery ID 幂等查，
    # 以及管理员列表最常用的“状态 + 创建时间”过滤排序。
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
    """回滚本迁移创建的死信表和筛选任务重试字段。

    参数：无。
    返回：None；Alembic 逆向执行 DDL。

    【被谁调用】：alembic downgrade 回退到 20261223_0005 时调用。
    【调用了谁】：op.drop_table、op.drop_column。
    """
    # 先删表再删列：MySQL 不允许先删除被外键依赖的索引/列；
    # 直接 drop_table 会同步清理外键和索引，随后才能安全移除 screening_tasks 字段。
    op.drop_table("dead_letter_tasks")
    op.drop_column("screening_tasks", "dead_lettered_at")
    op.drop_column("screening_tasks", "next_retry_at")
    op.drop_column("screening_tasks", "last_error_code")
    op.drop_column("screening_tasks", "max_retries")
    op.drop_column("screening_tasks", "retry_count")