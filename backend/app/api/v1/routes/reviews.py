"""复核与面试后端 API 路由。"""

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
    """复核队列：从现有表动态投影，支持过滤与分页。"""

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
    """记录一条通用复核动作。"""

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
    """确认某条 unknown 硬性条件并重算 eligibility。"""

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
    """设置人工处置状态，不改变系统原始结论。"""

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
    """人工补录简历字段并生成新简历版本；不修改旧任务结果。"""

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
    """读取简历字段补录历史，包含前后值、版本、原因、人员和时间。"""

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
    """读取当前结果已落库的面试题草稿，供刷新和跨账号审核使用。"""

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
    """读取当前结果的评语草稿；不存在返回 null。"""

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
    """生成一组面试题草稿，或重生成指定单题。"""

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
    """修改面试题草稿；审批状态仅 reviewer/admin 可设置。"""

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
    """删除尚未审批的面试题草稿；已审批题目不可删除。"""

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
    """为一个结果创建唯一一条评语草稿。"""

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
    """修改或审核评语草稿。"""

    try:
        return update_review_comment(db, comment_id, payload, current_user)
    except ReviewServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
