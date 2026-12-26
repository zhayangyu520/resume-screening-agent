"""登录、刷新令牌和当前用户认证接口。

职责：
- 校验用户名密码并签发 Access/Refresh Token；
- 使用 Refresh Token 换取新令牌，并重新检查用户状态；
- 提供 /auth/me 恢复前端登录态；
- 登录成功和失败写入审计事件。

上游调用方：FastAPI 注册 /api/v1/auth 路由；前端登录页和会话恢复逻辑。
下游依赖：auth 服务、core.security、get_current_user、User、审计服务和 auth Schema。
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.security import TokenError, create_access_token, create_refresh_token, decode_token
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import CurrentUser, LoginRequest, RefreshRequest, TokenResponse
from app.schemas.contracts import UserRole
from app.services.audit import record_audit_event
from app.services.auth import authenticate_user

router = APIRouter(prefix="/auth", tags=["auth"])


def _token_response(user: User) -> TokenResponse:
    """为当前数据库用户签发一对 Access/Refresh Token。

    参数：
    - user：已通过认证或刷新校验的用户 ORM 对象。

    返回：
    - TokenResponse：access_token、refresh_token、token_type、过期秒数和当前角色。

    【被谁调用】：login、refresh。
    【调用了谁】：create_access_token、create_refresh_token、settings。
    """

    return TokenResponse(
        access_token=create_access_token(user.id, user.username, user.role),
        refresh_token=create_refresh_token(user.id, user.username, user.role),
        expires_in=settings.jwt_access_ttl_minutes * 60,
        role=UserRole(user.role),
    )


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """校验用户名密码并返回登录令牌。

    参数：
    - payload：用户名和明文密码请求体；
    - db：请求级数据库 Session。

    返回：
    - TokenResponse：登录成功后的双令牌和角色。

    【被谁调用】：前端调用 POST /api/v1/auth/login。
    【调用了谁】：authenticate_user、record_audit_event、_token_response、HTTPException。
    """

    user = authenticate_user(db, payload.username, payload.password)
    # 登录失败使用统一提示，不区分“用户名不存在”和“密码错误”，避免账号枚举。
    if user is None:
        record_audit_event(
            db,
            actor_id=None,
            action="auth.login_failed",
            entity_type="user",
            entity_id=payload.username,
            detail_json={"reason": "invalid_credentials"},
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误")
    # 登录成功记录 actor、角色和审计事件；失败记录 actor_id=None，只记录尝试的用户名。
    record_audit_event(
        db,
        actor_id=user.id,
        action="auth.login_success",
        entity_type="user",
        entity_id=str(user.id),
        detail_json={"role": user.role},
    )
    # 新令牌中的 role 来自数据库当前角色，而不是信任旧 token 中的过期角色声明。
    return _token_response(user)


@router.post("/refresh", response_model=TokenResponse)
def refresh(payload: RefreshRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """使用 Refresh Token 换取新的双令牌。

    参数：
    - payload：包含 refresh_token 的请求体；
    - db：请求级数据库 Session。

    返回：
    - TokenResponse：刷新后的 Access/Refresh Token。

    【被谁调用】：前端 Axios 拦截器调用 POST /api/v1/auth/refresh。
    【调用了谁】：decode_token、Session.get(User)、_token_response、HTTPException。
    """

    # 刷新必须指定 refresh 类型，防止拿 access token 无限续期。
    try:
        token_payload = decode_token(payload.refresh_token, expected_type="refresh")
        user_id = int(token_payload["sub"])
    except (TokenError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh Token 无效"
        ) from exc
    # 刷新时重新读取用户状态；账户停用后旧 refresh token 不能继续换取新令牌。
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户不存在或已停用")
    return _token_response(user)


@router.get("/me", response_model=CurrentUser)
def me(current_user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    """返回当前已认证用户的信息。

    参数：
    - current_user：由 get_current_user 依赖解析出的当前用户。

    返回：
    - CurrentUser：用户 id、用户名、角色和启用状态。

    【被谁调用】：前端页面刷新时调用 GET /api/v1/auth/me。
    【调用了谁】：get_current_user。
    """

    return current_user
