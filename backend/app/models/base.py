"""数据库 ORM 基类与公共字段。

职责：ORM 公共基类与主键/时间戳混入。
上游调用方：所有 SQLAlchemy 模型。
下游依赖：DeclarativeBase、func、DateTime/Integer。
"""

from datetime import datetime

from sqlalchemy import DateTime, Integer, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """所有 ORM 模型的声明式基类，Alembic 使用它的 metadata 生成迁移。

    职责：Base 定义本模块的数据/领域结构。
    上游调用方：路由/服务/前端
    下游依赖：DeclarativeBase 及 Pydantic/SQLAlchemy 基类。
    """


class IdMixin:
    """自增整数主键混入类。

    职责：IdMixin 定义本模块的数据/领域结构。
    上游调用方：路由/服务/前端
    下游依赖：无基类 及 Pydantic/SQLAlchemy 基类。
    """

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)


class TimestampMixin:
    """为业务表统一增加创建时间和更新时间。

    职责：TimestampMixin 定义本模块的数据/领域结构。
    上游调用方：路由/服务/前端
    下游依赖：无基类 及 Pydantic/SQLAlchemy 基类。
    """

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
