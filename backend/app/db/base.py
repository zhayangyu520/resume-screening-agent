"""数据库元数据入口：供 Alembic 和测试统一导入所有 ORM 模型。

职责：数据库元数据入口，供 Alembic 和测试统一导入 ORM Base。
上游调用方：Alembic env、测试和模型导入。
下游依赖：app.models.Base。
"""

from app.models import Base

__all__ = ["Base"]
