"""认证与用户管理业务服务。"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password
from app.models.user import User
from app.schemas.contracts import UserRole


class AuthServiceError(Exception):
    """认证服务统一业务异常，携带 HTTP 状态码。"""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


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
        raise AuthServiceError("用户名已存在", 409)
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


def _active_admin_count(db: Session) -> int:
    """统计当前启用状态的管理员数量，防止系统失去可用管理员。"""

    return int(
        db.scalar(
            select(func.count())
            .select_from(User)
            .where(User.role == UserRole.ADMIN.value, User.is_active.is_(True))
        )
        or 0
    )


def update_user_role(
    db: Session,
    user_id: int,
    role: UserRole,
    *,
    actor_id: int | None = None,
) -> User:
    """修改用户角色；禁止管理员降级自己或移除最后一个启用管理员。"""

    user = get_user_by_id(db, user_id)
    if user is None:
        raise AuthServiceError("用户不存在", 404)
    if actor_id is not None and user.id == actor_id and role != UserRole.ADMIN:
        raise AuthServiceError("不能降级当前登录管理员", 409)
    if (
        user.role == UserRole.ADMIN.value
        and user.is_active
        and role != UserRole.ADMIN
        and _active_admin_count(db) <= 1
    ):
        raise AuthServiceError("至少保留一个启用的管理员账号", 409)
    user.role = role.value
    db.commit()
    db.refresh(user)
    return user


def set_user_active(
    db: Session,
    user_id: int,
    is_active: bool,
    *,
    actor_id: int | None = None,
) -> User:
    """启用或停用用户；禁止停用自己或最后一个启用管理员。"""

    user = get_user_by_id(db, user_id)
    if user is None:
        raise AuthServiceError("用户不存在", 404)
    if actor_id is not None and user.id == actor_id and not is_active:
        raise AuthServiceError("不能停用当前登录管理员", 409)
    if (
        user.role == UserRole.ADMIN.value
        and user.is_active
        and not is_active
        and _active_admin_count(db) <= 1
    ):
        raise AuthServiceError("至少保留一个启用的管理员账号", 409)
    user.is_active = is_active
    db.commit()
    db.refresh(user)
    return user
