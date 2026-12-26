"""筛选任务 API：任务快照、状态操作、结果查询和导出入口。

职责：
- 提供任务列表、创建、详情、结果分页、取消和失败文件重试接口；
- 提供 CSV、JSON 和 PDF 结果导出接口；
- 将服务层业务异常转换为 HTTP 状态码，区分读写角色权限；
- 不直接执行筛选或导出逻辑，只做参数校验、鉴权和响应适配。

上游调用方：FastAPI 注册 v1 路由；前端工作台、任务页、结果页和 Agent 工具。
下游依赖：get_current_user/require_roles、get_db、app.services.screening_tasks、
app.services.task_exports 和 contracts/tasks Schema。
"""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_roles
from app.db.session import get_db
from app.schemas.auth import CurrentUser
from app.schemas.contracts import ResultsPage, ScreeningTaskCreate, TaskStatusResponse, UserRole
from app.schemas.tasks import ScreeningTaskListPage
from app.services.screening_tasks import (
    TaskServiceError,
    cancel_screening_task,
    create_task,
    get_task_by_code,
    list_task_results,
    list_tasks,
    retry_failed_screening_task,
    task_to_response,
)
from app.services.task_exports import ExportFormat, export_task_results

router = APIRouter(prefix="/screening-tasks", tags=["screening-tasks"])
# 写操作只允许招聘人员和管理员；审核人员只能通过只读/人工复核权限访问结果。
write_roles = require_roles(UserRole.RECRUITER, UserRole.ADMIN)


@router.get("", response_model=ScreeningTaskListPage)
def list_screening_tasks(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ScreeningTaskListPage:
    """分页返回筛选任务列表，供工作台和结果入口展示。

    参数：
    - page：页码，至少为 1；
    - page_size：每页数量，限制为 1 到 100；
    - _：已认证用户依赖；
    - db：请求级数据库 Session。

    返回：
    - ScreeningTaskListPage：总数、当前页任务摘要和分页元数据。

    【被谁调用】：前端调用 GET /api/v1/screening-tasks 时执行。
    【调用了谁】：list_tasks。
    """

    # 分页参数由 FastAPI 的 Query 约束，服务层只负责查询和业务字段转换。
    return list_tasks(db, page=page, page_size=page_size)


@router.post("", response_model=TaskStatusResponse, status_code=status.HTTP_202_ACCEPTED)
def create_screening_task(
    payload: ScreeningTaskCreate,
    current_user: CurrentUser = Depends(write_roles),
    db: Session = Depends(get_db),
) -> TaskStatusResponse:
    """创建幂等筛选任务，并返回任务状态与冻结快照。

    参数：
    - payload：岗位编号/版本、批次编号、权重版本和幂等键；
    - current_user：招聘人员或管理员，作为任务创建人；
    - db：请求级数据库 Session。

    返回：
    - TaskStatusResponse：任务状态、进度、版本快照和重试字段。

    【被谁调用】：前端工作台或 Agent 调用 POST /api/v1/screening-tasks 时执行。
    【调用了谁】：create_task、task_to_response、HTTPException。
    """

    # 任务创建是幂等写操作：重复的幂等键会返回已有任务，但不会重复生成快照。
    try:
        task = create_task(db, payload, current_user.id)
    except TaskServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return task_to_response(db, task)


@router.post("/{task_id}/cancel", response_model=TaskStatusResponse)
def cancel_screening_task_endpoint(
    task_id: str,
    current_user: CurrentUser = Depends(write_roles),
    db: Session = Depends(get_db),
) -> TaskStatusResponse:
    """取消排队中或运行中的筛选任务。

    参数：
    - task_id：对外 TASK 编号；
    - current_user：招聘人员或管理员；
    - db：请求级数据库 Session。

    返回：
    - TaskStatusResponse：取消后的任务状态。

    【被谁调用】：前端任务页调用 POST /api/v1/screening-tasks/{task_id}/cancel。
    【调用了谁】：cancel_screening_task、task_to_response、HTTPException。
    """

    # 服务层负责幂等取消和状态冲突校验，路由层只把业务错误映射为 HTTP。
    try:
        task = cancel_screening_task(db, task_id, current_user.id)
    except TaskServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return task_to_response(db, task)


@router.post("/{task_id}/retry-failed", response_model=TaskStatusResponse)
def retry_failed_screening_task_endpoint(
    task_id: str,
    current_user: CurrentUser = Depends(write_roles),
    db: Session = Depends(get_db),
) -> TaskStatusResponse:
    """只重新排队解析失败的文件，成功结果和人工处置保持不变。

    参数：
    - task_id：对外 TASK 编号；
    - current_user：招聘人员或管理员；
    - db：请求级数据库 Session。

    返回：
    - TaskStatusResponse：重新进入 queued 的任务状态。

    【被谁调用】：前端任务页调用 POST /api/v1/screening-tasks/{task_id}/retry-failed。
    【调用了谁】：retry_failed_screening_task、task_to_response、HTTPException。
    """

    # 该接口不会重建整个任务，只把失败文件重新交给 Worker，成功结果保持不变。
    try:
        task = retry_failed_screening_task(db, task_id, current_user.id)
    except TaskServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return task_to_response(db, task)


def _build_export_response(
    db: Session,
    task_id: str,
    current_user: CurrentUser,
    export_format: ExportFormat,
) -> Response:
    """调用导出服务并构造带安全响应头的附件下载响应。

    参数：
    - db：数据库 Session；
    - task_id：对外 TASK 编号；
    - current_user：当前用户，用于导出权限和审计；
    - export_format：csv、json 或 pdf。

    返回：
    - Response：附件字节、媒体类型和下载响应头。

    【被谁调用】：三个 export_screening_* 路由函数。
    【调用了谁】：export_task_results、TaskServiceError、Response。
    """

    # 导出服务负责读取任务权限、生成内容和写审计；路由层只构造附件响应。
    try:
        artifact = export_task_results(
            db,
            task_id,
            export_format=export_format,
            actor=current_user,
        )
    except TaskServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    # no-store 防止结果附件被浏览器缓存；nosniff 防止浏览器把导出内容当成其他类型执行。
    return Response(
        content=artifact.content,
        media_type=artifact.media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{artifact.file_name}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{task_id}/export.csv")
def export_screening_results_csv(
    task_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """导出任务结果的 CSV 附件，并记录导出审计。

    参数：
    - task_id：对外 TASK 编号；
    - current_user：当前认证用户；
    - db：请求级数据库 Session。

    返回：
    - Response：CSV 内容及附件下载头。

    【被谁调用】：前端或 API 客户端请求 GET /api/v1/screening-tasks/{task_id}/export.csv。
    【调用了谁】：_build_export_response(..., "csv")。
    """

    # 三个导出路由共用同一套权限、审计和响应头逻辑，只是传给服务层的格式不同。
    return _build_export_response(db, task_id, current_user, "csv")


@router.get("/{task_id}/export.json")
def export_screening_results_json(
    task_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """导出任务结果的 JSON 附件，包含快照、分项分和证据。

    参数：
    - task_id：对外 TASK 编号；
    - current_user：当前认证用户；
    - db：请求级数据库 Session。

    返回：
    - Response：JSON 内容及附件下载头。

    【被谁调用】：前端或 API 客户端请求 GET /api/v1/screening-tasks/{task_id}/export.json。
    【调用了谁】：_build_export_response(..., "json")。
    """

    # JSON 格式保留结构化证据，适合程序化处理或归档。
    return _build_export_response(db, task_id, current_user, "json")


@router.get("/{task_id}/report.pdf")
def export_screening_report_pdf(
    task_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """导出任务的中文 PDF 报告，并记录导出审计。

    参数：
    - task_id：对外 TASK 编号；
    - current_user：当前认证用户；
    - db：请求级数据库 Session。

    返回：
    - Response：PDF 内容及附件下载头。

    【被谁调用】：前端或 API 客户端请求 GET /api/v1/screening-tasks/{task_id}/report.pdf。
    【调用了谁】：_build_export_response(..., "pdf")。
    """

    # PDF 格式面向人工阅读和归档，内部生成逻辑由导出服务负责。
    return _build_export_response(db, task_id, current_user, "pdf")

@router.get("/{task_id}", response_model=TaskStatusResponse)
def get_screening_task(
    task_id: str,
    _: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TaskStatusResponse:
    """按 TASK 编号查询筛选任务状态和冻结快照。

    参数：
    - task_id：接口路径参数，语义是 task_code 而不是数据库主键；
    - _：已认证用户依赖；
    - db：请求级数据库 Session。

    返回：
    - TaskStatusResponse：任务状态、进度、快照和重试信息。

    【被谁调用】：前端任务页调用 GET /api/v1/screening-tasks/{task_id}。
    【调用了谁】：get_task_by_code、task_to_response、HTTPException。
    """

    # 先按业务编号找到任务，再转换为包含岗位/批次业务编号的状态响应。
    try:
        return task_to_response(db, get_task_by_code(db, task_id))
    except TaskServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/{task_id}/results", response_model=ResultsPage)
def get_screening_results(
    task_id: str,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResultsPage:
    """分页查询某个筛选任务的结果列表。

    参数：
    - task_id：对外 TASK 编号；
    - page：页码，至少为 1；
    - page_size：每页数量，限制为 1 到 100；
    - _：已认证用户依赖；
    - db：请求级数据库 Session。

    返回：
    - ResultsPage：任务结果总数、当前页候选人结果及分页元数据。

    【被谁调用】：前端结果页调用 GET /api/v1/screening-tasks/{task_id}/results。
    【调用了谁】：list_task_results、HTTPException。
    """

    # 结果查询按总分和服务层稳定排序返回；任务不存在时映射为 404。
    try:
        return list_task_results(db, task_id, page=page, page_size=page_size)
    except TaskServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
