"""用户与角色 ORM 模型。

职责：
- User 保存登录用户名、bcrypt 密码哈希、角色和启用状态；
- 密码列只允许保存不可逆哈希，禁止保存明文；
- role 与 UserRole 枚举保持一致，is_active 控制账号是否可登录。
上游调用方：auth 服务、RBAC 依赖、审计/业务表外键。
下游依赖：Base、IdMixin、TimestampMixin 和 SQLAlchemy 列定义。
"""

from sqlalchemy import Boolean, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin


class User(IdMixin, TimestampMixin, Base):
    """系统用户记录。

    职责：保存登录凭证、角色和启用状态，是认证、RBAC 和审计 actor 的主体；
    username 唯一，password_hash 只保存 bcrypt 哈希。
    上游调用方：services.auth、api.deps、routes.users 和审计查询。
    下游依赖：Base/IdMixin/TimestampMixin、users 表唯一索引。
    """

    __tablename__ = "users"

    # username 唯一且建索引，登录和创建用户都按用户名精确查询。
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    # 只保存 bcrypt 哈希；明文密码不能写入数据库、日志或审计详情。
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    # role 保存 recruiter/reviewer/admin，并由 RBAC 依赖在每次请求时实时校验。
    role: Mapped[str] = mapped_column(String(32), default="recruiter", index=True, nullable=False)
    # is_active=false 会让登录、刷新和已持有的 access token 都被拒绝。
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
