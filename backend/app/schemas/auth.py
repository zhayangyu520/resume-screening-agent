"""认证、令牌和用户管理 API 数据契约。

职责：
- 约束登录、刷新、创建用户、角色修改和状态修改的请求字段；
- 定义令牌响应、当前用户和管理员用户摘要；
- 保证请求严格禁止额外字段，响应不暴露 password_hash。

上游调用方：routes.auth、routes.users、api.deps 和前端认证页面。
下游依赖：Pydantic BaseModel/ConfigDict/Field、contracts.UserRole。
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.contracts import UserRole


class AuthModel(BaseModel):
    """认证域 Schema 基类。

    职责：统一设置 extra=forbid 和 from_attributes=True；
    既拒绝未知请求字段，也允许从 User ORM 对象构造响应。
    上游调用方：本文件所有认证和用户 Schema。
    下游依赖：Pydantic BaseModel、ConfigDict。
    """
    # extra=forbid 防止客户端注入未声明字段；from_attributes 支持直接转换 User ORM。
    model_config = ConfigDict(extra="forbid", from_attributes=True)


class LoginRequest(AuthModel):
    """用户名密码登录请求。

    职责：限制用户名长度 1 到 64、密码长度 1 到 128，并拒绝额外字段。
    上游调用方：routes.auth.login。
    下游依赖：AuthModel、Field。
    """

    # 登录请求限制长度但不暴露用户名是否存在，便于服务层统一返回 401。
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class RefreshRequest(AuthModel):
    """刷新令牌请求。

    职责：要求提交非空 refresh_token 字符串。
    上游调用方：routes.auth.refresh。
    下游依赖：AuthModel、Field。
    """

    # refresh_token 必须非空；真正的签名/过期/类型校验在 core.security 中完成。
    refresh_token: str = Field(min_length=1)


class TokenResponse(AuthModel):
    """登录或刷新成功后的令牌响应。

    职责：返回 access/refresh 两个令牌、Bearer 类型、过期秒数和数据库当前角色。
    上游调用方：routes.auth._token_response。
    下游依赖：AuthModel、UserRole。
    """

    access_token: str
    refresh_token: str
    # token_type 固定为 bearer；expires_in 是 access_token 剩余秒数，供前端安排刷新。
    token_type: str = "bearer"
    expires_in: int
    role: UserRole


class CurrentUser(AuthModel):
    """当前已认证用户信息。

    职责：供 /auth/me、RBAC 依赖和前端菜单显示使用，不包含密码或敏感字段。
    上游调用方：api.deps.get_current_user、routes.auth.me。
    下游依赖：AuthModel、UserRole。
    """

    id: int
    username: str
    # role 为数据库当前角色，用于前端菜单显示；真正的权限仍由后端 RBAC 决定。
    role: UserRole
    is_active: bool


class UserCreate(AuthModel):
    """管理员创建用户请求。

    职责：用户名 3 到 64 字符、密码 8 到 128 字符，未指定角色时默认 recruiter。
    上游调用方：routes.users.add_user。
    下游依赖：AuthModel、Field、UserRole。
    """

    username: str = Field(min_length=3, max_length=64)
    # 创建用户要求至少 8 位密码；密码只传服务层哈希，不出现在任何响应 Schema。
    password: str = Field(min_length=8, max_length=128)
    role: UserRole = UserRole.RECRUITER


class UserSummary(AuthModel):
    """管理员查看的用户摘要。

    职责：只返回 id、用户名、角色、启用状态和创建时间，绝不返回 password_hash。
    上游调用方：routes.users 的查询、创建、角色和状态接口。
    下游依赖：AuthModel、UserRole。
    """

    id: int
    username: str
    role: UserRole
    is_active: bool
    # 用户摘要不含 password_hash 和内部敏感字段，只返回管理员列表所需信息。
    created_at: datetime


class UserRoleUpdate(AuthModel):
    """管理员修改用户角色请求。

    职责：只接受合法 UserRole 枚举值。
    上游调用方：routes.users.change_user_role。
    下游依赖：AuthModel、UserRole。
    """

    role: UserRole


class UserStatusUpdate(AuthModel):
    """管理员启用或停用用户请求。

    职责：接收明确的布尔型 is_active 目标状态。
    上游调用方：routes.users.change_user_status。
    下游依赖：AuthModel。
    """

    is_active: bool
