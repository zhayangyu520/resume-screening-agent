"""密码哈希与 JWT 令牌工具。

职责：
- 使用 bcrypt 对密码做不可逆哈希和校验；
- 签发访问令牌与刷新令牌，统一写入用户、角色、类型、jti 和过期时间；
- 校验 JWT 签名、过期时间和令牌类型，拒绝 refresh token 当作 access token 使用。

上游调用方：app.services.auth、app.api.v1.routes.auth、app.api.deps 和认证测试。
下游依赖：bcrypt、PyJWT、app.core.config.settings。
"""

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
    """令牌无效、过期或类型不符合预期时的业务异常。

    职责：把 PyJWT 的底层异常转换为认证层可统一处理的 TokenError。
    上游调用方：decode_token 抛出；认证服务和 deps 捕获。
    下游依赖：无，继承 Exception。
    """


def hash_password(password: str) -> str:
    """使用 bcrypt 生成不可逆密码哈希。

    参数：
    - password：用户提交的明文密码。

    返回：
    - str：带随机盐的 bcrypt 哈希字符串，可安全写入 users.password_hash。

    【被谁调用】：services.auth.create_user。
    【调用了谁】：bcrypt.hashpw、bcrypt.gensalt。
    """

    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """验证明文密码是否与数据库中的 bcrypt 哈希匹配。

    参数：
    - password：登录时提交的明文密码；
    - password_hash：数据库中保存的哈希字符串。

    返回：
    - bool：匹配返回 True；哈希格式错误也安全返回 False。

    【被谁调用】：services.auth.authenticate_user。
    【调用了谁】：bcrypt.checkpw。
    """

    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    # 数据库哈希格式异常时按验证失败处理，不能把内部异常暴露成登录 500。
    except (ValueError, TypeError):
        return False


def _create_token(
    user_id: int, username: str, role: str, token_type: str, expires_delta: timedelta
) -> str:
    """签发一个包含用户身份、角色、令牌类型和过期时间的 JWT。

    参数：
    - user_id：用户数据库主键；
    - username：用户名快照；
    - role：用户角色字符串；
    - token_type：access 或 refresh；
    - expires_delta：有效期长度。

    返回：
    - str：HS256 签名后的 JWT 字符串。

    【被谁调用】：create_access_token、create_refresh_token。
    【调用了谁】：datetime、uuid4、jwt.encode、settings.jwt_secret。
    """

    now = datetime.now(UTC)
    # sub 必须使用字符串以符合 JWT 标准；type 字段用于阻止 refresh token 冒充 access token。
    # jti 给每次签发唯一编号，iat/exp 提供签发时间和过期时间。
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
    """签发短期 Access Token。

    参数：
    - user_id：用户主键；
    - username：用户名；
    - role：用户角色字符串。

    返回：
    - str：有效期由 jwt_access_ttl_minutes 控制的 JWT。

    【被谁调用】：routes.auth._token_response。
    【调用了谁】：_create_token。
    """

    return _create_token(
        user_id,
        username,
        role,
        ACCESS_TOKEN_TYPE,
        timedelta(minutes=settings.jwt_access_ttl_minutes),
    )


def create_refresh_token(user_id: int, username: str, role: str) -> str:
    """签发长期 Refresh Token。

    参数：
    - user_id：用户主键；
    - username：用户名；
    - role：用户角色字符串。

    返回：
    - str：有效期由 jwt_refresh_ttl_days 控制的 JWT。

    【被谁调用】：routes.auth._token_response。
    【调用了谁】：_create_token。
    """

    return _create_token(
        user_id,
        username,
        role,
        REFRESH_TOKEN_TYPE,
        timedelta(days=settings.jwt_refresh_ttl_days),
    )


def decode_token(token: str, expected_type: str | None = None) -> dict[str, Any]:
    """校验 JWT 签名、过期时间和预期令牌类型。

    参数：
    - token：请求携带的 JWT 字符串；
    - expected_type：可选期望类型，access 或 refresh；不传则不检查类型。

    返回：
    - dict[str, Any]：解码后的 JWT payload。

    【被谁调用】：routes.auth.refresh、api.deps.get_current_user。
    【调用了谁】：jwt.decode、jwt.ExpiredSignatureError、jwt.InvalidTokenError。
    """

    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise TokenError("令牌已过期") from exc
    except jwt.InvalidTokenError as exc:
        raise TokenError("令牌无效") from exc
    # 类型校验是访问令牌与刷新令牌隔离的关键：refresh 不能调用业务 API，access 不能刷新。
    if expected_type and payload.get("type") != expected_type:
        raise TokenError("令牌类型不正确")
    return payload
