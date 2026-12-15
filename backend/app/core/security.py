"""密码哈希与 JWT 令牌服务。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import bcrypt
import jwt

from app.core.config import settings

ALGORITHM = "HS256"
ACCESS_TOKEN_TYPE = "access"
REFRESH_TOKEN_TYPE = "refresh"


class TokenError(Exception):
    """令牌无效、过期或类型不符合预期时抛出的业务异常。"""


def hash_password(password: str) -> str:
    """使用 bcrypt 生成不可逆密码哈希。"""

    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """验证明文密码与数据库哈希是否匹配。"""

    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def _create_token(
    user_id: int, username: str, role: str, token_type: str, expires_delta: timedelta
) -> str:
    """签发指定类型的 JWT，包含用户、角色、类型、唯一编号和过期时间。"""

    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "username": username,
        "role": role,
        "type": token_type,
        "jti": uuid4().hex,
        "iat": now,
        "exp": now + expires_delta,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)


def create_access_token(user_id: int, username: str, role: str) -> str:
    """签发 Access Token，默认有效期为配置中的 30 分钟。"""

    return _create_token(
        user_id,
        username,
        role,
        ACCESS_TOKEN_TYPE,
        timedelta(minutes=settings.jwt_access_ttl_minutes),
    )


def create_refresh_token(user_id: int, username: str, role: str) -> str:
    """签发 Refresh Token，默认有效期为配置中的 7 天。"""

    return _create_token(
        user_id,
        username,
        role,
        REFRESH_TOKEN_TYPE,
        timedelta(days=settings.jwt_refresh_ttl_days),
    )


def decode_token(token: str, expected_type: str | None = None) -> dict[str, Any]:
    """校验 JWT 签名和过期时间，并检查令牌类型。"""

    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise TokenError("令牌已过期") from exc
    except jwt.InvalidTokenError as exc:
        raise TokenError("令牌无效") from exc
    if expected_type and payload.get("type") != expected_type:
        raise TokenError("令牌类型不正确")
    return payload
