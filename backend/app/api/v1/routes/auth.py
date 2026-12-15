"""登录、刷新令牌和当前用户接口。"""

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
    """根据用户对象签发 Access Token 和 Refresh Token。"""

    return TokenResponse(
        access_token=create_access_token(user.id, user.username, user.role),
        refresh_token=create_refresh_token(user.id, user.username, user.role),
        expires_in=settings.jwt_access_ttl_minutes * 60,
        role=UserRole(user.role),
    )


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """校验用户名密码并返回两种 JWT 令牌。"""

    user = authenticate_user(db, payload.username, payload.password)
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
    record_audit_event(
        db,
        actor_id=user.id,
        action="auth.login_success",
        entity_type="user",
        entity_id=str(user.id),
        detail_json={"role": user.role},
    )
    return _token_response(user)


@router.post("/refresh", response_model=TokenResponse)
def refresh(payload: RefreshRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """使用 Refresh Token 换取新的 Access Token 和 Refresh Token。"""

    try:
        token_payload = decode_token(payload.refresh_token, expected_type="refresh")
        user_id = int(token_payload["sub"])
    except (TokenError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh Token 无效"
        ) from exc
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户不存在或已停用")
    return _token_response(user)


@router.get("/me", response_model=CurrentUser)
def me(current_user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    """返回当前登录用户的身份与角色。"""

    return current_user
