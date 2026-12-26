"""人工复核与面试 API 路由。

职责：
- 暴露复核队列、通用复核动作、unknown 确认和人工处置接口；
- 暴露字段补录、修改历史和面试题/评语接口；
- 校验招聘人员、审核人员和管理员的角色边界；
- 将 reviews 服务异常转换为稳定的 HTTP 响应。

上游调用方：FastAPI 注册 v1 路由；前端复核工作台、面试工作台和候选人详情页。
下游依赖：require_roles、get_db、app.services.reviews、app.schemas.review。
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.api.deps import require_roles
from app.db.session import get_db
from app.schemas.auth import CurrentUser
from app.schemas.contracts import UserRole
from app.schemas.review import (
    FieldCorrectionHistoryItem,
    FieldCorrectionRequest,
    FieldCorrectionResponse,
    HumanDispositionRequest,
    HumanDispositionResponse,
    InterviewQuestionCreateRequest,
    InterviewQuestionCreateResponse,
    InterviewQuestionResponse,
    InterviewQuestionUpdateRequest,
    ResolveUnknownRequest,
    ResolveUnknownResponse,
    ReviewActionCreate,
    ReviewActionResponse,
    ReviewCommentCreateRequest,
    ReviewCommentResponse,
    ReviewCommentUpdateRequest,
    ReviewQueuePage,
)
from app.services.reviews import (
    ReviewServiceError,
    correct_resume_field,
    create_interview_questions,
    create_review_comment,
    delete_interview_question,
    get_review_comment,
    list_field_corrections,
    list_interview_questions,
    list_review_queue,
    record_review_action,
    resolve_unknown_condition,
    set_human_disposition,
    update_interview_question,
    update_review_comment,
)

router = APIRouter(tags=["reviews"])
# 复核与面试接口允许招聘人员、审核人员和管理员；候选人写操作仍由服务层细分角色。
review_roles = require_roles(UserRole.RECRUITER, UserRole.REVIEWER, UserRole.ADMIN)


@router.get("/review-queue", response_model=ReviewQueuePage)
def get_review_queue(
    task_code: str | None = Query(default=None),
    status: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    anomaly_type: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _: CurrentUser = Depends(review_roles),
    db: Session = Depends(get_db),
) -> ReviewQueuePage:
    """分页查询动态生成的复核队列。

    参数：
    - task_code：可选任务业务编号；
    - status：可选队列状态；
    - priority：可选优先级；
    - anomaly_type：可选异常类型；
    - page：页码，至少为 1；
    - page_size：每页数量，1 到 100；
    - _：review_roles 鉴权依赖；
    - db：请求级数据库 Session。

    返回：
    - ReviewQueuePage：复核队列和分页信息。

    【被谁调用】：前端调用 GET /api/v1/review-queue。
    【调用了谁】：list_review_queue、HTTPException。
    """

    # 列表接口只做参数透传，异常类型、优先级和状态由服务层动态推导。
    try:
        return list_review_queue(
            db,
            task_code=task_code,
            status=status,
            priority=priority,
            anomaly_type=anomaly_type,
            page=page,
            page_size=page_size,
        )
    except ReviewServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/review-actions", response_model=ReviewActionResponse)
def create_review_action(
    payload: ReviewActionCreate,
    current_user: CurrentUser = Depends(review_roles),
    db: Session = Depends(get_db),
) -> ReviewActionResponse:
    """记录一条通用复核动作。

    参数：
    - payload：动作类型、前后值和原因；
    - current_user：当前招聘/审核/管理员用户；
    - db：请求级数据库 Session。

    返回：
    - ReviewActionResponse：已记录的动作。

    【被谁调用】：前端调用 POST /api/v1/review-actions。
    【调用了谁】：record_review_action、HTTPException。
    """

    # 通用动作是否改写结果由 action_type 决定，路由层不复制这条业务判断。
    try:
        return record_review_action(db, payload, current_user)
    except ReviewServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post(
    "/screening-results/{result_id}/resolve-unknown",
    response_model=ResolveUnknownResponse,
)
def resolve_unknown(
    result_id: str,
    payload: ResolveUnknownRequest,
    current_user: CurrentUser = Depends(review_roles),
    db: Session = Depends(get_db),
) -> ResolveUnknownResponse:
    """确认一条 unknown 硬性条件并重算候选人 eligibility。

    参数：
    - result_id：RESULT 业务编号；
    - payload：规则编号、pass/fail 决策和原因；
    - current_user：当前复核用户；
    - db：请求级数据库 Session。

    返回：
    - ResolveUnknownResponse：确认结果和新的 eligibility。

    【被谁调用】：前端调用 POST /api/v1/screening-results/{id}/resolve-unknown。
    【调用了谁】：resolve_unknown_condition、HTTPException。
    """

    # unknown 确认会同时写复核动作、重算 eligibility 和审计，全部由服务层保证原子性。
    try:
        return resolve_unknown_condition(db, result_id, payload, current_user)
    except ReviewServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post(
    "/screening-results/{result_id}/human-disposition",
    response_model=HumanDispositionResponse,
)
def human_disposition(
    result_id: str,
    payload: HumanDispositionRequest,
    current_user: CurrentUser = Depends(review_roles),
    db: Session = Depends(get_db),
) -> HumanDispositionResponse:
    """设置候选人的人工处置状态。

    参数：
    - result_id：RESULT 业务编号；
    - payload：处置状态和原因；
    - current_user：当前复核用户；
    - db：请求级数据库 Session。

    返回：
    - HumanDispositionResponse：处置动作结果。

    【被谁调用】：前端调用 POST /api/v1/screening-results/{id}/human-disposition。
    【调用了谁】：set_human_disposition、HTTPException。
    """

    # 人工处置与系统原始分数/资格分离，接口只允许修改 human_disposition。
    try:
        return set_human_disposition(db, result_id, payload, current_user)
    except ReviewServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post(
    "/screening-results/{result_id}/field-corrections",
    response_model=FieldCorrectionResponse,
)
def create_field_correction(
    result_id: str,
    payload: FieldCorrectionRequest,
    current_user: CurrentUser = Depends(review_roles),
    db: Session = Depends(get_db),
) -> FieldCorrectionResponse:
    """人工补录简历字段并生成新的简历版本。

    参数：
    - result_id：RESULT 业务编号；
    - payload：字段路径、新值、原因和期望版本号；
    - current_user：当前复核用户；
    - db：请求级数据库 Session。

    返回：
    - FieldCorrectionResponse：新旧值、版本号和审计编号。

    【被谁调用】：前端调用 POST /api/v1/screening-results/{id}/field-corrections。
    【调用了谁】：correct_resume_field、HTTPException。
    """

    # 补录会创建新简历版本和修正记录，不会改写旧任务引用的旧版本。
    try:
        return correct_resume_field(db, result_id, payload, current_user)
    except ReviewServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get(
    "/screening-results/{result_id}/field-corrections",
    response_model=list[FieldCorrectionHistoryItem],
)
def get_field_corrections(
    result_id: str,
    _: CurrentUser = Depends(review_roles),
    db: Session = Depends(get_db),
) -> list[FieldCorrectionHistoryItem]:
    """读取简历字段补录历史。

    参数：
    - result_id：RESULT 业务编号；
    - _：复核角色鉴权依赖；
    - db：请求级数据库 Session。

    返回：
    - list[FieldCorrectionHistoryItem]：按时间排序的补录历史。

    【被谁调用】：前端调用 GET /api/v1/screening-results/{id}/field-corrections。
    【调用了谁】：list_field_corrections、HTTPException。
    """

    # 查询历史需要复核角色鉴权，但不产生写审计。
    try:
        return list_field_corrections(db, result_id)
    except ReviewServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

@router.get(
    "/screening-results/{result_id}/interview-questions",
    response_model=list[InterviewQuestionResponse],
)
def get_interview_questions(
    result_id: str,
    _: CurrentUser = Depends(review_roles),
    db: Session = Depends(get_db),
) -> list[InterviewQuestionResponse]:
    """读取当前结果已落库的面试题草稿。

    参数：
    - result_id：RESULT 业务编号；
    - _：复核角色鉴权依赖；
    - db：请求级数据库 Session。

    返回：
    - list[InterviewQuestionResponse]：面试题列表。

    【被谁调用】：前端调用 GET /api/v1/screening-results/{id}/interview-questions。
    【调用了谁】：list_interview_questions、HTTPException。
    """

    # 刷新页面或跨账号审核时，题目必须从数据库恢复而不是依赖前端缓存。
    try:
        return list_interview_questions(db, result_id)
    except ReviewServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get(
    "/screening-results/{result_id}/review-comment",
    response_model=ReviewCommentResponse | None,
)
def read_review_comment(
    result_id: str,
    _: CurrentUser = Depends(review_roles),
    db: Session = Depends(get_db),
) -> ReviewCommentResponse | None:
    """读取当前结果的评语草稿，不存在返回 null。

    参数：
    - result_id：RESULT 业务编号；
    - _：复核角色鉴权依赖；
    - db：请求级数据库 Session。

    返回：
    - ReviewCommentResponse | None：评语草稿或 None。

    【被谁调用】：前端调用 GET /api/v1/screening-results/{id}/review-comment。
    【调用了谁】：get_review_comment、HTTPException。
    """

    # 评语未创建是正常状态，服务层返回 None，HTTP 响应保持 200。
    try:
        return get_review_comment(db, result_id)
    except ReviewServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/interview-questions", response_model=InterviewQuestionCreateResponse)
def create_questions(
    payload: InterviewQuestionCreateRequest,
    current_user: CurrentUser = Depends(review_roles),
    db: Session = Depends(get_db),
) -> InterviewQuestionCreateResponse:
    """生成一组面试题草稿，或重生成指定单题。

    参数：
    - payload：结果编号、模式、数量和替换题编号；
    - current_user：当前复核用户；
    - db：请求级数据库 Session。

    返回：
    - InterviewQuestionCreateResponse：生成后的题目列表。

    【被谁调用】：前端调用 POST /api/v1/interview-questions。
    【调用了谁】：create_interview_questions、HTTPException。
    """

    # 生成题目只产生 draft 或替换未审批题目，真实 LLM 不在本路由中调用。
    try:
        return create_interview_questions(db, payload, current_user)
    except ReviewServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.patch(
    "/interview-questions/{question_id}",
    response_model=InterviewQuestionResponse,
)
def update_question(
    question_id: str,
    payload: InterviewQuestionUpdateRequest,
    current_user: CurrentUser = Depends(review_roles),
    db: Session = Depends(get_db),
) -> InterviewQuestionResponse:
    """修改面试题草稿或提交审批状态。

    参数：
    - question_id：QUESTION 业务编号；
    - payload：要修改的字段；
    - current_user：当前复核用户；
    - db：请求级数据库 Session。

    返回：
    - InterviewQuestionResponse：更新后的题目。

    【被谁调用】：前端调用 PATCH /api/v1/interview-questions/{id}。
    【调用了谁】：update_interview_question、HTTPException。
    """

    # 审批状态和已审批题目的修改权限由服务层再次校验，不能只依赖前端按钮隐藏。
    try:
        return update_interview_question(db, question_id, payload, current_user)
    except ReviewServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.delete("/interview-questions/{question_id}", status_code=204)
def delete_question(
    question_id: str,
    current_user: CurrentUser = Depends(review_roles),
    db: Session = Depends(get_db),
) -> Response:
    """删除一道尚未审批的面试题草稿。

    参数：
    - question_id：QUESTION 业务编号；
    - current_user：当前复核用户；
    - db：请求级数据库 Session。

    返回：
    - Response：204 No Content；服务失败时抛 HTTPException。

    【被谁调用】：前端调用 DELETE /api/v1/interview-questions/{id}。
    【调用了谁】：delete_interview_question、HTTPException。
    """

    # 服务层只允许删除 draft；删除成功后接口返回 204，不返回题目内容。
    try:
        delete_interview_question(db, question_id, current_user)
    except ReviewServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return Response(status_code=204)


@router.post("/review-comments", response_model=ReviewCommentResponse)
def create_comment(
    payload: ReviewCommentCreateRequest,
    current_user: CurrentUser = Depends(review_roles),
    db: Session = Depends(get_db),
) -> ReviewCommentResponse:
    """为一个结果创建唯一评语草稿。

    参数：
    - payload：结果编号、评语文本和证据编号；
    - current_user：当前复核用户；
    - db：请求级数据库 Session。

    返回：
    - ReviewCommentResponse：新建评语草稿。

    【被谁调用】：前端调用 POST /api/v1/review-comments。
    【调用了谁】：create_review_comment、HTTPException。
    """

    # 每个结果最多一条评语，重复创建由服务层返回 409。
    try:
        return create_review_comment(db, payload, current_user)
    except ReviewServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.patch("/review-comments/{comment_id}", response_model=ReviewCommentResponse)
def update_comment(
    comment_id: str,
    payload: ReviewCommentUpdateRequest,
    current_user: CurrentUser = Depends(review_roles),
    db: Session = Depends(get_db),
) -> ReviewCommentResponse:
    """修改或审核一条评语草稿。

    参数：
    - comment_id：COMMENT 业务编号；
    - payload：评语文本、证据和状态修改；
    - current_user：当前复核用户；
    - db：请求级数据库 Session。

    返回：
    - ReviewCommentResponse：更新后的评语。

    【被谁调用】：前端调用 PATCH /api/v1/review-comments/{id}。
    【调用了谁】：update_review_comment、HTTPException。
    """

    # 修改/审批评语由服务层按角色和状态机判断，路由层只转换错误。
    try:
        return update_review_comment(db, comment_id, payload, current_user)
    except ReviewServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
