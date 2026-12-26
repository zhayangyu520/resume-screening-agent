"""管理员用户管理接口。

职责：
- 查询全部用户；
- 创建新用户并指定初始角色；
- 修改用户角色和启用状态；
- 所有接口仅管理员可访问，并记录用户管理审计；
- 不返回 password_hash 等敏感字段。

上游调用方：FastAPI 注册 /api/v1/users 路由；前端管理员用户管理页面。
下游依赖：require_roles、get_db、auth 服务、audit 服务、auth Schema。
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.db.session import get_db
from app.schemas.auth import CurrentUser, UserCreate, UserRoleUpdate, UserStatusUpdate, UserSummary
from app.schemas.contracts import UserRole
from app.services.audit import record_audit_event
from app.services.auth import (
    AuthServiceError,
    create_user,
    get_user_by_id,
    list_users,
    set_user_active,
    update_user_role,
)

router = APIRouter(prefix="/users", tags=["users"])
# 用户管理只允许 admin；reviewer 和 recruiter 即使已登录也不能访问这些接口。
admin_only = require_roles(UserRole.ADMIN)


@router.get("", response_model=list[UserSummary])
def get_users(
    _: CurrentUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> list[UserSummary]:
    """管理员查询全部用户摘要。

    参数：
    - _：admin_only 鉴权依赖；
    - db：请求级数据库 Session。

    返回：
    - list[UserSummary]：用户 id、用户名、角色、启用状态和创建时间。

    【被谁调用】：前端调用 GET /api/v1/users。
    【调用了谁】：list_users、UserSummary.model_validate。
    """

    # UserSummary 是白名单响应，不会把 password_hash 序列化给前端。
    return [UserSummary.model_validate(user) for user in list_users(db)]


@router.post("", response_model=UserSummary, status_code=status.HTTP_201_CREATED)
def add_user(
    payload: UserCreate,
    current_user: CurrentUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> UserSummary:
    """管理员创建一个新用户。

    参数：
    - payload：用户名、密码和初始角色；
    - current_user：当前管理员，写入创建审计；
    - db：请求级数据库 Session。

    返回：
    - UserSummary：新建用户摘要，不返回密码哈希。

    【被谁调用】：前端调用 POST /api/v1/users。
    【调用了谁】：create_user、record_audit_event、UserSummary.model_validate、HTTPException。
    """

    # 服务层只保存密码哈希；用户名重复由服务层返回 409。
    try:
        user = create_user(db, payload.username, payload.password, payload.role)
    except AuthServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    # 创建用户成功后再写审计，记录管理员、目标用户和初始角色。
    record_audit_event(
        db,
        actor_id=current_user.id,
        action="user.created",
        entity_type="user",
        entity_id=str(user.id),
        detail_json={"username": user.username, "role": user.role},
    )
    return UserSummary.model_validate(user)


@router.patch("/{user_id}/role", response_model=UserSummary)
def change_user_role(
    user_id: int,
    payload: UserRoleUpdate,
    current_user: CurrentUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> UserSummary:
    """管理员修改目标用户角色。

    参数：
    - user_id：目标用户主键；
    - payload：目标角色；
    - current_user：执行修改的管理员；
    - db：请求级数据库 Session。

    返回：
    - UserSummary：更新后的用户摘要。

    【被谁调用】：前端调用 PATCH /api/v1/users/{user_id}/role。
    【调用了谁】：get_user_by_id、update_user_role、record_audit_event、UserSummary。
    """

    # 先保存修改前角色用于审计，再交给服务层检查“不能自我降级/最后一个管理员”。
    target = get_user_by_id(db, user_id)
    old_role = target.role if target is not None else None
    try:
        user = update_user_role(db, user_id, payload.role, actor_id=current_user.id)
    except AuthServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    record_audit_event(
        db,
        actor_id=current_user.id,
        action="user.role_changed",
        entity_type="user",
        entity_id=str(user.id),
        detail_json={"old_role": old_role, "new_role": user.role},
    )
    return UserSummary.model_validate(user)


@router.patch("/{user_id}/status", response_model=UserSummary)
def change_user_status(
    user_id: int,
    payload: UserStatusUpdate,
    current_user: CurrentUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> UserSummary:
    """管理员启用或停用目标用户。

    参数：
    - user_id：目标用户主键；
    - payload：目标启用状态；
    - current_user：执行修改的管理员；
    - db：请求级数据库 Session。

    返回：
    - UserSummary：更新后的用户摘要。

    【被谁调用】：前端调用 PATCH /api/v1/users/{user_id}/status。
    【调用了谁】：get_user_by_id、set_user_active、record_audit_event、UserSummary。
    """

    # 保存修改前启用状态，审计中比较 old/new；最后管理员保护由服务层统一执行。
    target = get_user_by_id(db, user_id)
    old_status = target.is_active if target is not None else None
    try:
        user = set_user_active(db, user_id, payload.is_active, actor_id=current_user.id)
    except AuthServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    record_audit_event(
        db,
        actor_id=current_user.id,
        action="user.status_changed",
        entity_type="user",
        entity_id=str(user.id),
        detail_json={"old_is_active": old_status, "new_is_active": user.is_active},
    )
    return UserSummary.model_validate(user)
