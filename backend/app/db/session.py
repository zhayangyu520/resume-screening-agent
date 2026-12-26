"""SQLAlchemy 引擎和数据库会话工厂，为后续 MySQL 持久化提供统一入口。

职责：SQLAlchemy 引擎和数据库会话工厂。
上游调用方：FastAPI get_db、Worker SessionLocal 和脚本。
下游依赖：SQLAlchemy、settings。
"""

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

engine = create_engine(settings.database_url, pool_pre_ping=True, pool_recycle=3600)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """为 FastAPI 请求提供 SQLAlchemy 会话，并确保请求结束后关闭连接。

    参数：无。
    返回：
    - Generator[Session, None, None]。
    【被谁调用】：模块内部/入口调用
    【调用了谁】：SessionLocal, close
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
