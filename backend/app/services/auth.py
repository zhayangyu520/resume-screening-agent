"""认证与用户管理业务服务。

职责：
- 按用户名/主键查询用户；
- 校验密码和启用状态完成登录认证；
- 创建用户并保存 bcrypt 密码哈希；
- 管理用户角色和启用状态；
- 通过“当前管理员不可自我降级/停用”和“至少保留一个启用管理员”保护系统可用性。

上游调用方：routes.auth、routes.users 和认证测试。
下游依赖：core.security、models.user、schemas.contracts.UserRole。
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password
from app.models.user import User
from app.schemas.contracts import UserRole


class AuthServiceError(Exception):
    """认证与用户管理业务异常，携带可映射为 HTTP 的状态码。

    职责：统一表达用户名重复、用户不存在、管理员保护和非法状态变更。
    上游调用方：auth 服务内部 raise；routes.users 捕获并转换为 HTTPException。
    下游依赖：无，仅保存 message 和 status_code。
    """

    def __init__(self, message: str, status_code: int = 400) -> None:
        """创建认证服务异常。

        参数：
        - message：可安全返回前端的错误信息；
        - status_code：建议的 HTTP 状态码，默认 400。

        返回：
        - None；异常实例由调用方抛出。

        【被谁调用】：auth 服务所有业务校验失败分支。
        【调用了谁】：Exception.__init__。
        """
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def get_user_by_username(db: Session, username: str) -> User | None:
    """按用户名精确查询用户。

    参数：
    - db：数据库 Session；
    - username：登录或创建用户时提交的用户名。

    返回：
    - User | None：找到的用户，不存在返回 None。

    【被谁调用】：authenticate_user、create_user。
    【调用了谁】：Session.scalar、select(User)。
    """

    return db.scalar(select(User).where(User.username == username))


def get_user_by_id(db: Session, user_id: int) -> User | None:
    """按主键查询用户。

    参数：
    - db：数据库 Session；
    - user_id：users.id 主键。

    返回：
    - User | None：找到的用户，不存在返回 None。

    【被谁调用】：update_user_role、set_user_active、routes.users。
    【调用了谁】：Session.get(User)。
    """

    return db.get(User, user_id)


def authenticate_user(db: Session, username: str, password: str) -> User | None:
    """校验用户名、密码和启用状态。

    参数：
    - db：数据库 Session；
    - username：登录用户名；
    - password：登录明文密码。

    返回：
    - User | None：认证成功返回用户；用户不存在、停用或密码错误返回 None。

    【被谁调用】：routes.auth.login。
    【调用了谁】：get_user_by_username、verify_password。
    """

    user = get_user_by_username(db, username)
    # 用户不存在、停用和密码错误统一返回 None，登录接口不会区分“用户名是否存在”。
    if user is None or not user.is_active:
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


def create_user(db: Session, username: str, password: str, role: UserRole) -> User:
    """创建新用户并保存 bcrypt 密码哈希。

    参数：
    - db：数据库 Session；
    - username：唯一用户名；
    - password：明文密码，仅在内存中用于哈希；
    - role：新用户角色枚举。

    返回：
    - User：已持久化的新用户记录。

    【被谁调用】：routes.users.add_user。
    【调用了谁】：get_user_by_username、hash_password、Session.add/commit/refresh。
    """

    # 用户名唯一性先查一次，数据库唯一约束仍是并发创建时的最终防线。
    if get_user_by_username(db, username) is not None:
        raise AuthServiceError("用户名已存在", 409)
    # 只保存不可逆密码哈希；明文 password 不写入数据库或日志。
    user = User(
        username=username, password_hash=hash_password(password), role=role.value, is_active=True
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def list_users(db: Session) -> list[User]:
    """按用户主键顺序返回全部用户，供管理员查看。

    参数：
    - db：数据库 Session。

    返回：
    - list[User]：用户列表；无用户时返回空列表。

    【被谁调用】：routes.users.get_users。
    【调用了谁】：Session.scalars、select、order_by。
    """

    return list(db.scalars(select(User).order_by(User.id)))


def _active_admin_count(db: Session) -> int:
    """统计当前启用状态的管理员数量。

    参数：
    - db：数据库 Session。

    返回：
    - int：role=admin 且 is_active=true 的用户数。

    【被谁调用】：update_user_role、set_user_active。
    【调用了谁】：Session.scalar、func.count、User 条件查询。
    """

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
    """修改用户角色，并保护当前管理员和最后一个启用管理员。

    参数：
    - db：数据库 Session；
    - user_id：目标用户主键；
    - role：目标角色枚举；
    - actor_id：执行操作的管理员 ID，可为空。

    返回：
    - User：更新并刷新后的用户。

    【被谁调用】：routes.users.change_user_role。
    【调用了谁】：get_user_by_id、_active_admin_count、Session.commit/refresh。
    """

    user = get_user_by_id(db, user_id)
    if user is None:
        raise AuthServiceError("用户不存在", 404)
    # 防止当前管理员把自己降级后立即失去管理权限，造成会话与权限不一致。
    if actor_id is not None and user.id == actor_id and role != UserRole.ADMIN:
        raise AuthServiceError("不能降级当前登录管理员", 409)
    # 降级最后一个启用管理员会让系统无法再管理用户和角色，因此必须阻止。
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
    """启用或停用用户，并保护当前管理员和最后一个启用管理员。

    参数：
    - db：数据库 Session；
    - user_id：目标用户主键；
    - is_active：目标启用状态；
    - actor_id：执行操作的管理员 ID，可为空。

    返回：
    - User：更新并刷新后的用户。

    【被谁调用】：routes.users.change_user_status。
    【调用了谁】：get_user_by_id、_active_admin_count、Session.commit/refresh。
    """

    user = get_user_by_id(db, user_id)
    if user is None:
        raise AuthServiceError("用户不存在", 404)
    # 禁止管理员停用自己，避免当前请求返回后立刻无法继续管理。
    if actor_id is not None and user.id == actor_id and not is_active:
        raise AuthServiceError("不能停用当前登录管理员", 409)
    # 停用最后一个启用管理员会让系统锁死，必须保留至少一个可用管理员。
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
