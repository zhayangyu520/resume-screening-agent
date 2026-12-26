"""审计日志查询 API 路由。

职责：
- 暴露只读审计日志查询接口；
- 只允许 reviewer/admin 访问，招聘人员调用时由 require_roles 返回 403；
- 将审计服务业务异常转换为 HTTP 错误。

上游调用方：FastAPI 注册 v1 路由；前端管理员/审核人员审计页面。
下游依赖：require_roles、get_db、audit 服务、AuditLogPage。
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.db.session import get_db
from app.schemas.audit import AuditLogPage
from app.schemas.auth import CurrentUser
from app.schemas.contracts import UserRole
from app.services.audit import AuditServiceError, list_audit_events

router = APIRouter(prefix="/audit-logs", tags=["audit"])
# 审计日志只对审核人员和管理员开放；招聘人员不应看到全量操作审计。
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
    """分页查询审计日志。

    参数：
    - task_code：可选 TASK 编号；
    - action：可选动作名；
    - entity_type：可选实体类型；
    - actor_id：可选操作者用户 ID；
    - page：页码，至少为 1；
    - page_size：每页数量，1 到 200；
    - _：reviewer/admin 鉴权依赖；
    - db：请求级数据库 Session。

    返回：
    - AuditLogPage：审计事件总数、当前页条目和分页信息。

    【被谁调用】：前端调用 GET /api/v1/audit-logs。
    【调用了谁】：list_audit_events、HTTPException。
    """

    # 路由层不直接拼 SQL，过滤和分页由审计服务统一实现。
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
