"""审计日志查询接口。"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.db.session import get_db
from app.schemas.audit import AuditLogPage
from app.schemas.auth import CurrentUser
from app.schemas.contracts import UserRole
from app.services.audit import AuditServiceError, list_audit_events

router = APIRouter(prefix="/audit-logs", tags=["audit"])
audit_roles = require_roles(UserRole.REVIEWER, UserRole.ADMIN)


@router.get("", response_model=AuditLogPage)
def get_audit_logs(
    task_code: str | None = Query(default=None),
    action: str | None = Query(default=None),
    entity_type: str | None = Query(default=None),
    actor_id: int | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    _: CurrentUser = Depends(audit_roles),
    db: Session = Depends(get_db),
) -> AuditLogPage:
    """审核人员和管理员分页查询审计日志，普通招聘人员返回 403。"""

    try:
        return list_audit_events(
            db,
            task_code=task_code,
            action=action,
            entity_type=entity_type,
            actor_id=actor_id,
            page=page,
            page_size=page_size,
        )
    except AuditServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
