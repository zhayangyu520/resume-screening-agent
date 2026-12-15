"""认证与用户管理业务服务。"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password
from app.models.user import User
from app.schemas.contracts import UserRole


class AuthServiceError(Exception):
    """认证服务统一业务异常。"""


def get_user_by_username(db: Session, username: str) -> User | None:
    """按用户名查询用户。"""

    return db.scalar(select(User).where(User.username == username))


def get_user_by_id(db: Session, user_id: int) -> User | None:
    """按主键查询用户。"""

    return db.get(User, user_id)


def authenticate_user(db: Session, username: str, password: str) -> User | None:
    """验证用户名和密码；停用用户不允许登录。"""

    user = get_user_by_username(db, username)
    if user is None or not user.is_active:
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


def create_user(db: Session, username: str, password: str, role: UserRole) -> User:
    """创建新用户；用户名重复时拒绝。"""

    if get_user_by_username(db, username) is not None:
        raise AuthServiceError("用户名已存在")
    user = User(
        username=username, password_hash=hash_password(password), role=role.value, is_active=True
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def list_users(db: Session) -> list[User]:
    """返回全部用户，供管理员查看。"""

    return list(db.scalars(select(User).order_by(User.id)))


def update_user_role(db: Session, user_id: int, role: UserRole) -> User:
    """修改用户角色并保存。"""

    user = get_user_by_id(db, user_id)
    if user is None:
        raise AuthServiceError("用户不存在")
    user.role = role.value
    db.commit()
    db.refresh(user)
    return user


def set_user_active(db: Session, user_id: int, is_active: bool) -> User:
    """启用或停用用户。"""

    user = get_user_by_id(db, user_id)
    if user is None:
        raise AuthServiceError("用户不存在")
    user.is_active = is_active
    db.commit()
    db.refresh(user)
    return user
