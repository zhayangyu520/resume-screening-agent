"""认证、令牌和用户管理 Schema。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.contracts import UserRole


class AuthModel(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)


class LoginRequest(AuthModel):
    """用户名密码登录请求。"""

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class RefreshRequest(AuthModel):
    """使用 Refresh Token 换取新令牌。"""

    refresh_token: str = Field(min_length=1)


class TokenResponse(AuthModel):
    """登录或刷新后的令牌响应。"""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    role: UserRole


class CurrentUser(AuthModel):
    """当前登录用户信息。"""

    id: int
    username: str
    role: UserRole
    is_active: bool


class UserCreate(AuthModel):
    """管理员创建用户的请求。"""

    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    role: UserRole = UserRole.RECRUITER


class UserSummary(AuthModel):
    """管理员查看的用户摘要。"""

    id: int
    username: str
    role: UserRole
    is_active: bool
    created_at: datetime


class UserRoleUpdate(AuthModel):
    """管理员修改用户角色的请求。"""

    role: UserRole


class UserStatusUpdate(AuthModel):
    """管理员启用或停用用户的请求。"""

    is_active: bool
