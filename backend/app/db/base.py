"""数据库元数据入口：供 Alembic 和测试统一导入所有 ORM 模型。"""

from app.models import Base

__all__ = ["Base"]
