"""候选人详情与源文件下载接口。

职责：
- 按 candidate_code 返回安全的筛选结果和简历详情；
- 支持用可选 task_code 查看指定历史任务；
- 提供候选人原始文件下载，不向客户端暴露 MinIO 对象键；
- 将候选人/文件服务异常转换为 HTTP 状态码。

上游调用方：FastAPI 注册 v1 路由；前端候选人详情和任务结果页面。
下游依赖：get_current_user、get_db、candidates 服务、files 服务、attachment_response。
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.v1.downloads import attachment_response
from app.db.session import get_db
from app.schemas.auth import CurrentUser
from app.schemas.contracts import CandidateDetail
from app.services.candidates import (
    CandidateServiceError,
    get_candidate_detail,
    get_candidate_source_file_code,
)
from app.services.files import FileServiceError, read_stored_file

router = APIRouter(prefix="/candidates", tags=["candidates"])


@router.get("/{candidate_code}/source-file")
def download_candidate_source_file(
    candidate_code: str,
    task_code: str | None = Query(default=None),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """下载候选人指定简历版本的原始文件。

    参数：
    - candidate_code：候选人业务编号；
    - task_code：可选任务编号，用于定位历史任务版本；
    - current_user：当前认证用户，写入文件下载审计；
    - db：请求级数据库 Session。

    返回：
    - Response：带附件响应头的原始简历文件。

    【被谁调用】：前端调用 GET /api/v1/candidates/{candidate_code}/source-file。
    【调用了谁】：get_candidate_source_file_code、read_stored_file、attachment_response、HTTPException。
    """

    # 两步都走服务层：先定位当前版本对应的 FILE 编号，再由文件服务做完整性校验和下载审计。
    try:
        file_code = get_candidate_source_file_code(db, candidate_code, task_code=task_code)
        stored, content = read_stored_file(db, file_code, actor_id=current_user.id)
    except CandidateServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except FileServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return attachment_response(stored, content)


@router.get("/{candidate_code}", response_model=CandidateDetail)
def get_candidate(
    candidate_code: str,
    task_code: str | None = Query(default=None),
    _: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CandidateDetail:
    """查询候选人的筛选结果和安全简历详情。

    参数：
    - candidate_code：候选人业务编号；
    - task_code：可选任务编号，用于回看历史任务结果；
    - _：已认证用户依赖；
    - db：请求级数据库 Session。

    返回：
    - CandidateDetail：结果、证据和安全 ResumeParsed。

    【被谁调用】：前端调用 GET /api/v1/candidates/{candidate_code}。
    【调用了谁】：get_candidate_detail、HTTPException。
    """

    # 服务层只返回白名单安全字段；当前用户信息不参与候选人内容过滤，但由鉴权依赖确保已登录。
    try:
        return get_candidate_detail(db, candidate_code, task_code=task_code)
    except CandidateServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
