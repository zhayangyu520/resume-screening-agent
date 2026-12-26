"""FastAPI 认证与 RBAC 依赖。

职责：
- 从 Authorization Bearer 头解析 Access Token；
- 校验 JWT 类型、签名、过期时间、用户存在性和启用状态；
- 提供 require_roles 闭包，把角色限制真正落实到后端路由依赖；
- 统一返回 401（未认证/令牌无效）和 403（已认证但角色无权）。

上游调用方：所有需要登录或角色权限的 FastAPI 路由。
下游依赖：core.security.decode_token、get_db、User、CurrentUser、UserRole。
"""

from collections.abc import Callable

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.security import TokenError, decode_token
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import CurrentUser
from app.schemas.contracts import UserRole

# auto_error=False 让缺少令牌时由本模块统一返回“缺少访问令牌”，而不是 FastAPI 默认 403。
bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> CurrentUser:
    """解析 Bearer Access Token 并返回当前登录用户。

    参数：
    - credentials：HTTPBearer 解析出的 Authorization 凭据，缺失时可为 None；
    - db：请求级数据库 Session。

    返回：
    - CurrentUser：包含 id、username、role、is_active 的当前用户。

    【被谁调用】：require_roles 生成的依赖以及需要登录的只读路由。
    【调用了谁】：decode_token、Session.get(User)、CurrentUser。
    """

    # 没有 Bearer 头属于未认证，返回 401 并给出明确错误。
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="缺少访问令牌")
    # 必须指定 access 类型，refresh token 不能直接访问业务接口。
    try:
        payload = decode_token(credentials.credentials, expected_type="access")
    except TokenError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    # JWT 的 sub 标准要求字符串，这里再转为 int；格式损坏按令牌无效处理。
    try:
        user_id = int(payload["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="令牌用户信息无效"
        ) from exc
    # 令牌有效不代表账号仍有效：每次请求都重新检查用户是否存在且未停用。
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户不存在或已停用")
    return CurrentUser(
        id=user.id, username=user.username, role=UserRole(user.role), is_active=user.is_active
    )


def require_roles(*allowed_roles: UserRole) -> Callable[[CurrentUser], CurrentUser]:
    """生成一个限制访问角色的 FastAPI 依赖。

    参数：
    - *allowed_roles：允许访问该路由的 UserRole 集合。

    返回：
    - Callable：依赖函数，校验通过返回 CurrentUser，否则抛 403。

    【被谁调用】：各路由模块在定义 Depends 时调用。
    【调用了谁】：创建静态闭包 dependency；实际执行时调用 get_current_user。
    """

    # 闭包捕获 allowed_roles，每个路由可以声明不同的角色白名单。
    def dependency(current_user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        """校验当前用户角色是否在 allowed_roles 中。

        参数：
        - current_user：先由 get_current_user 解析出的登录用户。

        返回：
        - CurrentUser：角色允许时原样返回。

        【被谁调用】：FastAPI 在受保护路由执行前自动调用。
        【调用了谁】：current_user.role、allowed_roles、HTTPException(403)。
        """
        # 已通过认证但角色不匹配时返回 403，区分 401（未登录）和 403（无权限）。
        if current_user.role not in allowed_roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="当前角色无权访问")
        return current_user

    return dependency
