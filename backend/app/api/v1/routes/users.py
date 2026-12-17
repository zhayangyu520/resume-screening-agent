"""管理员用户管理接口。"""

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
admin_only = require_roles(UserRole.ADMIN)


@router.get("", response_model=list[UserSummary])
def get_users(
    _: CurrentUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> list[UserSummary]:
    """管理员查询全部用户。"""

    return [UserSummary.model_validate(user) for user in list_users(db)]


@router.post("", response_model=UserSummary, status_code=status.HTTP_201_CREATED)
def add_user(
    payload: UserCreate,
    current_user: CurrentUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> UserSummary:
    """管理员创建用户并指定角色。"""

    try:
        user = create_user(db, payload.username, payload.password, payload.role)
    except AuthServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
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
    """管理员修改用户角色。"""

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
    """管理员启用或停用用户。"""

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
