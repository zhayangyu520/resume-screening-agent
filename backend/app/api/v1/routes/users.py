"""管理员用户管理接口。"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.db.session import get_db
from app.schemas.auth import CurrentUser, UserCreate, UserRoleUpdate, UserStatusUpdate, UserSummary
from app.schemas.contracts import UserRole
from app.services.auth import (
    AuthServiceError,
    create_user,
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
    _: CurrentUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> UserSummary:
    """管理员创建用户并指定角色。"""

    try:
        user = create_user(db, payload.username, payload.password, payload.role)
    except AuthServiceError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return UserSummary.model_validate(user)


@router.patch("/{user_id}/role", response_model=UserSummary)
def change_user_role(
    user_id: int,
    payload: UserRoleUpdate,
    _: CurrentUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> UserSummary:
    """管理员修改用户角色。"""

    try:
        user = update_user_role(db, user_id, payload.role)
    except AuthServiceError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return UserSummary.model_validate(user)


@router.patch("/{user_id}/status", response_model=UserSummary)
def change_user_status(
    user_id: int,
    payload: UserStatusUpdate,
    _: CurrentUser = Depends(admin_only),
    db: Session = Depends(get_db),
) -> UserSummary:
    """管理员启用或停用用户。"""

    try:
        user = set_user_active(db, user_id, payload.is_active)
    except AuthServiceError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return UserSummary.model_validate(user)
