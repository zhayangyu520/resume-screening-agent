import { apiClient } from './client';
import type {
  QueueQuery,
  ReviewQueuePage,
  ReviewActionRequest,
  ReviewActionResponse,
  ResolveUnknownRequest,
  HumanDispositionRequest,
  InterviewQuestion,
  InterviewQuestionCreateRequest,
  InterviewQuestionUpdateRequest,
  ReviewComment,
  ReviewCommentCreateRequest,
  ReviewCommentUpdateRequest,
  FieldCorrectionRequest,
  FieldCorrectionResponse,
  FieldCorrectionHistoryItem,
  ReviewPageData,
  ReviewDetail,
  ReviewAuditEvent,
  ScreeningResult,
} from './types';

const code = encodeURIComponent;
export async function getReviewQueue(params: QueueQuery) {
  return (await apiClient.get<ReviewQueuePage>('/review-queue', { params })).data;
}
export async function resolveUnknown(resultId: string, payload: ResolveUnknownRequest) {
  return (await apiClient.post<unknown>('/screening-results/' + code(resultId) + '/resolve-unknown', payload))
    .data;
}
export async function submitReviewAction(payload: ReviewActionRequest) {
  return (await apiClient.post<ReviewActionResponse>('/review-actions', payload)).data;
}
export async function setHumanDisposition(resultId: string, payload: HumanDispositionRequest) {
  return (
    await apiClient.post<unknown>('/screening-results/' + code(resultId) + '/human-disposition', payload)
  ).data;
}
// 批量、更新及评语响应尚未冻结。校验后才能进入页面状态。
export async function createInterviewQuestions(payload: InterviewQuestionCreateRequest) {
  return (await apiClient.post<unknown>('/interview-questions', payload)).data;
}
export async function updateInterviewQuestion(questionId: string, payload: InterviewQuestionUpdateRequest) {
  return (await apiClient.patch<unknown>('/interview-questions/' + code(questionId), payload)).data;
}
export async function deleteInterviewQuestion(questionId: string) {
  await apiClient.delete('/interview-questions/' + code(questionId));
}
export async function createReviewComment(payload: ReviewCommentCreateRequest) {
  return (await apiClient.post<unknown>('/review-comments', payload)).data;
}
export async function updateReviewComment(commentId: string, payload: ReviewCommentUpdateRequest) {
  return (await apiClient.patch<unknown>('/review-comments/' + code(commentId), payload)).data;
}


export async function getInterviewQuestions(resultId: string) {
  return (
    await apiClient.get<InterviewQuestion[]>(
      '/screening-results/' + code(resultId) + '/interview-questions',
    )
  ).data;
}
export async function getReviewComment(resultId: string) {
  return (
    await apiClient.get<ReviewComment | null>(
      '/screening-results/' + code(resultId) + '/review-comment',
    )
  ).data;
}

export async function getReviewDetail(task_code: string, candidate: string) {
  return (await apiClient.get<ReviewDetail>('/candidates/' + code(candidate), { params: { task_code } }))
    .data;
}
export async function getTaskAudit(task_code: string, page: number) {
  return (
    await apiClient.get<ReviewPageData<ReviewAuditEvent>>('/audit-logs', {
      params: { task_code, page, page_size: 20 },
    })
  ).data;
}
export async function getTaskResults(task: string, page: number) {
  return (
    await apiClient.get<ReviewPageData<ScreeningResult> & { task_id: string }>(
      '/screening-tasks/' + code(task) + '/results',
      { params: { page, page_size: 20 } },
    )
  ).data;
}

/** 人工补录简历字段并生成新简历版本；旧任务保持不变。 */
export async function correctResumeField(resultId: string, payload: FieldCorrectionRequest) {
  return (
    await apiClient.post<FieldCorrectionResponse>(
      '/screening-results/' + code(resultId) + '/field-corrections',
      payload,
    )
  ).data;
}

/** 读取字段补录历史，刷新后恢复前后值、版本、原因、人员和时间。 */
export async function getFieldCorrections(resultId: string) {
  return (
    await apiClient.get<FieldCorrectionHistoryItem[]>(
      '/screening-results/' + code(resultId) + '/field-corrections',
    )
  ).data;
}
