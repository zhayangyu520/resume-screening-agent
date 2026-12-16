/**
 * 前端共享类型：定义岗位、筛选结果、人工处置、Agent 响应和认证/上传相关接口。
 */

export type Eligibility = 'eligible' | 'review_required' | 'rejected';
export type HumanDisposition = 'unreviewed' | 'shortlisted' | 'on_hold' | 'rejected_by_human';

export interface JobSummary {
  job_id: string;
  title: string;
  latest_version: number;
  created_by: string;
  updated_at: string;
}

export interface ScreeningResult {
  result_id: string;
  task_id: string;
  candidate_code: string;
  eligibility: Eligibility;
  human_disposition: HumanDisposition;
  evidence_coverage: number;
  scores?: {
    total_score: number;
    skill_score: number;
    experience_score: number;
    project_score: number;
  };
}

export interface ResultsResponse {
  task_id: string;
  total: number;
  items: ScreeningResult[];
}

export interface AgentResponse {
  thread_id: string;
  intent: string;
  answer: string;
  tool_name?: string | null;
  pending_confirmation?: PendingConfirmation | null;
  requires_confirmation: boolean;
  evidence_ids: string[];
}

/** 用户角色，与后端 UserRole 枚举一致。 */
export type UserRole = 'recruiter' | 'reviewer' | 'admin';

/** 登录请求体。 */
export interface LoginRequest {
  username: string;
  password: string;
}

/** 刷新令牌请求体。 */
export interface RefreshRequest {
  refresh_token: string;
}

/** 登录或刷新成功后的令牌响应。 */
export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  role: UserRole;
}

/** 当前登录用户，对应 GET /auth/me。 */
export interface CurrentUser {
  id: number;
  username: string;
  role: UserRole;
  is_active: boolean;
}

/** 文件上传响应，对应 POST /files/upload。 */
export interface FileUploadResponse {
  file_id: string;
  file_name: string;
  batch_id: number;
  batch_code: string;
  object_key: string;
  mime_type: string;
  size_bytes: number;
  sha256: string;
  duplicate: boolean;
  uploaded_by: number;
  status: string;
}

export interface AgentContext {
  job_id?: string | null;
  task_id?: string | null;
  candidate_code?: string | null;
  batch_code?: string | null;
  job_version_no?: number | null;
  weight_profile_id?: string | null;
}

interface ActionPreview {
  action: string;
  arguments: Record<string, unknown>;
  summary: string;
  impact: string;
  reversible: boolean;
  expires_at?: string | null;
}

export interface PendingConfirmation extends ActionPreview {
  confirmation_token?: string | null;
}

export interface ConfirmationCreated extends ActionPreview {
  confirmation_token: string;
}

export interface ConfirmationExecuted {
  success: boolean;
  action: string;
  task_id?: string | null;
  status: string;
  message: string;
  data?: Record<string, unknown> | null;
}

export interface AgentConfirmationHistoryItem extends ActionPreview {
  confirmation_id: string;
  status: 'pending' | 'expired' | 'used';
}

export interface AgentMessageHistoryItem {
  message_code: string;
  role: string;
  content: string;
  intent?: string | null;
  tool_name?: string | null;
  created_at: string;
}

export interface AgentToolInvocationHistoryItem {
  invocation_code: string;
  tool_name: string;
  arguments_masked?: Record<string, unknown> | null;
  result_masked?: Record<string, unknown> | null;
  status: string;
  duration_ms?: number | null;
  error_code?: string | null;
  created_at: string;
}

export interface AgentThreadDetail {
  thread_id: string;
  status: string;
  context: AgentContext;
  created_at: string;
  updated_at: string;
  latest_event_id: number;
  messages: AgentMessageHistoryItem[];
  tool_invocations: AgentToolInvocationHistoryItem[];
  latest_confirmation?: AgentConfirmationHistoryItem | null;
}

/** WP-09 约定。专用路由仍待接入，业务编号不可由数据库主键推断。 */
export type AnomalyType =
  | 'parse_failed'
  | 'missing_field'
  | 'hard_condition_unknown'
  | 'evidence_conflict'
  | 'llm_schema_failed'
  | 'unsupported_file'
  | 'manual_override_review';
export interface ReviewTarget {
  task_code: string;
  candidate_code: string;
  result_id: string;
}
export interface ReviewQueueItem extends ReviewTarget {
  review_item_id: string;
  job_code: string;
  anomaly_type: AnomalyType;
  priority: 'high' | 'medium' | 'low';
  waiting_since: string;
  owner: string | null;
  status: 'open' | 'in_review' | 'resolved';
}
export interface ReviewPageData<T> {
  total: number;
  items: T[];
  page: number;
  page_size: number;
}
export type ReviewQueuePage = ReviewPageData<ReviewQueueItem>;
export type QueueQuery = Partial<Pick<ReviewQueueItem, 'task_code' | 'status' | 'priority'>> & {
  page: number;
  page_size: number;
};
export interface ReviewActionRequest {
  result_id: string;
  action_type: string;
  old_value: Record<string, unknown>;
  new_value: Record<string, unknown>;
  reason: string;
}
export interface ReviewActionResponse extends Pick<
  ReviewActionRequest,
  'result_id' | 'action_type' | 'reason'
> {
  action_id: string;
  actor: string;
  created_at: string;
}
export interface ResolveUnknownRequest {
  rule_id: string;
  decision: 'pass' | 'fail';
  reason: string;
}
export interface HumanDispositionRequest {
  disposition: HumanDisposition;
  reason: string;
}
export type DraftStatus = 'draft' | 'approved' | 'returned';
export interface InterviewQuestion {
  question_id: string;
  result_id: string;
  question_type: 'project' | 'skill' | 'scenario';
  question: string;
  assessment_points: string[];
  jd_requirement_ids: string[];
  evidence_ids: string[];
  answer_guidance: string | null;
  draft_status: DraftStatus;
}
export type InterviewQuestionCreateRequest = { result_id: string } & (
  { mode: 'generate_all'; count: 6 } | { mode: 'regenerate_one'; replace_question_id: string }
);
export type InterviewQuestionUpdateRequest = Pick<InterviewQuestion, 'question'>;
export interface ReviewCommentCreateRequest {
  result_id: string;
  draft_text: string;
  evidence_ids: string[];
}
export interface ReviewComment extends ReviewCommentCreateRequest {
  comment_id: string;
  status: DraftStatus;
}
export interface ReviewCommentUpdateRequest {
  status: 'approved' | 'returned';
}

export interface ReviewDetail {
  result: ScreeningResult & {
    hard_conditions: {
      rule_id: string;
      result: string;
      reason: string;
      evidence_ids: string[];
      expected?: string | number | string[] | null;
      actual?: string | number | string[] | null;
    }[];
    evidence: { evidence_id: string; field_path: string; quote: string }[];
  };
  resume: { parse_status: string; missing_fields: string[] };
}
export interface ReviewAuditEvent {
  id: number;
  task_code?: string | null;
  action: string;
  actor_id?: number | null;
  entity_type?: string | null;
  created_at: string;
}
