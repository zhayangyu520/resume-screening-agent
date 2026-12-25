/**  * 前端共享类型：定义岗位、筛选结果、人工处置、Agent 响应和认证/上传相关接口。  */  export type Eligibility = 'eligible' | 'review_required' | 'rejected'; export type HumanDisposition = 'unreviewed' | 'shortlisted' | 'on_hold' | 'rejected_by_human';  export interface JobSummary {   job_id: string;   title: string;   latest_version: number;   created_by: string;   updated_at: string; }  /** 创建岗位请求体，对应 POST /jobs。 */
export interface JobCreateRequest {
  title: string;
  jd_raw: string;
}

/** JD 结构化结果中的单条硬性规则（WP-07 只展示后端已解析的字段，不自行构造）。 */
export interface RuleConditionView {
  rule_id: string;
  type: string;
  operator: string;
  value?: string | number | string[] | null;
  mandatory?: boolean;
  evidence?: EvidenceRef[];
}

/** JD 技能规则组：与后端 ParsedJD.skill_groups 字段保持一致。 */
export interface SkillRuleGroupView {
  group_id: string;
  operator: 'all_of' | 'any_of';
  skills: string[];
  weight: number;
  evidence?: EvidenceRef[];
}

/** 岗位详情，对应 GET /jobs/{job_id}；parsed_jd 可能为 null。 */
export interface JobDetail extends JobSummary {
  parsed_jd?: {
    job_id: string;
    version_no: number;
    title?: string | null;
    hard_conditions: RuleConditionView[];
    skill_groups: SkillRuleGroupView[];
    soft_requirements: string[];
    missing_fields?: string[];
    parse_status?: string;
    evidence?: EvidenceRef[];
  } | null;
}

/** JD 版本，对应 GET/POST /jobs/{job_id}/versions。 */
export interface JobVersion {
  job_code: string;
  version_no: number;
  jd_raw: string;
  parsed_jd?: JobDetail['parsed_jd'];
  rule_version: string;
  is_active: boolean;
  created_by: string;
  created_at: string;
}

/** 创建简历批次响应，对应 POST /resume-batches（当前请求体传 {}）。 */
export interface ResumeBatch {
  id: number;
  batch_code: string;
  job_id: number | null;
  created_by: number;
  status: string;
}

/** 筛选任务版本快照，对应 TaskStatusResponse.snapshot。 */
export interface TaskSnapshot {
  job_version_id: string;
  resume_batch_id: string;
  model_version: string;
  prompt_version: string;
  rule_version: string;
  weight_version: string;
  input_hash: string;
}

/** 筛选任务状态，对应 GET /screening-tasks/{task_id}。 */
export type TaskStatus =
  | 'queued'
  | 'running'
  | 'waiting_review'
  | 'completed'
  | 'completed_with_errors'
  | 'failed'
  | 'cancelled';

export interface TaskStatusResponse {
  task_id: string;
  job_code: string;
  job_title: string;
  job_version_no: number;
  status: TaskStatus;
  /** 后端为 0–1 小数，页面展示百分比时乘以 100。 */
  progress: number;
  snapshot: TaskSnapshot;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

/** 创建筛选任务请求体，对应 POST /screening-tasks。 */
export interface ScreeningTaskCreate {
  job_code: string;
  job_version_no: number;
  batch_code: string;
  weight_profile_id: string;
  idempotency_key: string;
}
/** 分数拆解，直接来自后端，不在前端重算。 */ export interface ScoreBreakdown {   skill_score: number;   experience_score: number;   project_score: number;   skill_weight: number;   experience_weight: number;   project_weight: number;   total_score: number; }  /** 原文证据引用，对应后端 EvidenceRef。 */ export interface EvidenceRef {   evidence_id: string;   field_path: string;   quote: string;   page_no?: number | null;   paragraph_no?: number | null;   char_start?: number | null;   char_end?: number | null;   source_file_hash?: string | null;   source_type?: string; }  /** 单个技能匹配结论，来自后端。 */ export interface SkillMatch {   skill: string;   status: string;   evidence_ids: string[];   explanation: string; }  /** 单条硬性条件结果，来自后端。 */ export interface HardConditionResult {   rule_id: string;   type: string;   result: string;   expected?: string | number | string[] | null;   actual?: string | number | string[] | null;   evidence_ids: string[];   reason: string; }  export interface ScreeningResult {   result_id: string;   task_id: string;   candidate_code: string;   eligibility: Eligibility;   human_disposition: HumanDisposition;   evidence_coverage: number;   scores?: ScoreBreakdown | null;   skill_matches?: SkillMatch[];   hard_conditions?: HardConditionResult[];   ranking_reasons?: string[];   profile_summary?: string | null;   evidence?: EvidenceRef[]; }  export interface ResultsResponse {   task_id: string;   total: number;   items: ScreeningResult[];   page?: number;   page_size?: number; }  /** 结构化简历中的通用条目（教育/经历/项目/技能/证书的共同可选字段）。 */ export interface ResumeItem {   [key: string]: unknown;   evidence?: EvidenceRef[]; }  /** 候选人详情响应，对应 GET /candidates/{candidate_code}?task_code=...。 */ export interface CandidateDetail {   result: ScreeningResult;   resume: {     resume_version_id: string;     preferred_city?: string | null;     job_intent?: string | null;     education: ResumeItem[];     experiences: ResumeItem[];     projects: ResumeItem[];     skills: ResumeItem[];     certificates: ResumeItem[];     missing_fields?: string[];     parse_status?: string;   }; }  /** 从后端错误响应中提取 detail；不读取请求头或令牌，避免敏感信息进入 UI。 */ export function apiErrorMessage(error: unknown, fallback = '请求失败，请稍后重试'): string {   if (typeof error === 'object' && error !== null && 'response' in error) {     const detail = (error as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;     if (typeof detail === 'string' && detail.length > 0) return detail;   }   return fallback; }  /** 判断是否为 403 无权限错误。 */ export function isForbidden(error: unknown): boolean {   return (     typeof error === 'object' &&     error !== null &&     'response' in error &&     (error as { response?: { status?: number } }).response?.status === 403   ); }  export type AgentMode = 'single' | 'plan' | 'react';
export type PlanStatus =
  | 'pending'
  | 'running'
  | 'waiting_confirmation'
  | 'completed'
  | 'partial'
  | 'failed'
  | 'cancelled';
export type PlanStepStatus =
  | 'pending'
  | 'running'
  | 'success'
  | 'failed'
  | 'skipped'
  | 'waiting_confirmation';

export interface AgentPlanStep {
  step_id: string;
  intent: string;
  tool_name: string;
  arguments: Record<string, unknown>;
  depends_on: string[];
  bindings: Record<string, string>;
  requires_confirmation: boolean;
  status: PlanStepStatus;
  error_code?: string | null;
  result_summary?: string | null;
  evidence_ids: string[];
  duration_ms?: number | null;
  retry_count: number;
}

export interface AgentPlan {
  plan_id: string;
  mode: AgentMode;
  original_message: string;
  steps: AgentPlanStep[];
  status: PlanStatus;
  stop_reason?: string | null;
  evidence_ids: string[];
}

export interface AgentResponse {   thread_id: string;   intent: string;   answer: string;   tool_name?: string | null;   pending_confirmation?: PendingConfirmation | null;   requires_confirmation: boolean;   evidence_ids: string[];   mode?: AgentMode;   plan?: AgentPlan | null;   plan_status?: PlanStatus | null;   trace_id?: string | null;   stop_reason?: string | null; }  /** 用户角色，与后端 UserRole 枚举一致。 */ export type UserRole = 'recruiter' | 'reviewer' | 'admin';  /** 登录请求体。 */ export interface LoginRequest {   username: string;   password: string; }  /** 刷新令牌请求体。 */ export interface RefreshRequest {   refresh_token: string; }  /** 登录或刷新成功后的令牌响应。 */ export interface TokenResponse {   access_token: string;   refresh_token: string;   token_type: string;   expires_in: number;   role: UserRole; }  /** 当前登录用户，对应 GET /auth/me。 */ export interface CurrentUser {   id: number;   username: string;   role: UserRole;   is_active: boolean; }  /** 文件上传响应，对应 POST /files/upload。 */ export interface FileUploadResponse {   file_id: string;   file_name: string;   batch_id: number;   batch_code: string;   object_key: string;   mime_type: string;   size_bytes: number;   sha256: string;   duplicate: boolean;   uploaded_by: number;   status: string; }  export interface AgentContext {   job_id?: string | null;   task_id?: string | null;   candidate_code?: string | null;   result_id?: string | null;   batch_code?: string | null;   job_version_no?: number | null;   weight_profile_id?: string | null; }  interface ActionPreview {   action: string;   arguments: Record<string, unknown>;   summary: string;   impact: string;   reversible: boolean;   expires_at?: string | null; }  export interface PendingConfirmation extends ActionPreview {   confirmation_token?: string | null;   plan_id?: string | null;   step_id?: string | null; }  export interface ConfirmationCreated extends ActionPreview {   confirmation_token: string; }  export interface ConfirmationExecuted {   success: boolean;   action: string;   task_id?: string | null;   status: string;   message: string;   data?: Record<string, unknown> | null; }  export interface AgentConfirmationHistoryItem extends ActionPreview {   confirmation_id: string;   status: 'pending' | 'expired' | 'used';   plan_id?: string | null;   step_id?: string | null; }  export interface AgentMessageHistoryItem {   message_code: string;   role: string;   content: string;   intent?: string | null;   tool_name?: string | null;   created_at: string; }  export interface AgentToolInvocationHistoryItem {   invocation_code: string;   tool_name: string;   arguments_masked?: Record<string, unknown> | null;   result_masked?: Record<string, unknown> | null;   status: string;   duration_ms?: number | null;   error_code?: string | null;   created_at: string; }  export interface AgentThreadDetail {   thread_id: string;   status: string;   context: AgentContext;   created_at: string;   updated_at: string;   latest_event_id: number;   messages: AgentMessageHistoryItem[];   tool_invocations: AgentToolInvocationHistoryItem[];   latest_confirmation?: AgentConfirmationHistoryItem | null;   latest_plan?: AgentPlan | null; }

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
export interface FieldCorrectionRequest {
  field_path: string;
  new_value: string | string[];
  reason: string;
  expected_version_no: number;
}
export interface FieldCorrectionResponse {
  action_id: string;
  correction_id: string;
  result_id: string;
  field_path: string;
  old_value?: string | string[] | null;
  new_value: string | string[];
  previous_version_no: number;
  new_version_no: number;
  actor: string;
  reason: string;
  created_at: string;
}
export interface FieldCorrectionHistoryItem {
  correction_id: string;
  result_id: string;
  field_path: string;
  old_value?: string | string[] | null;
  new_value: string | string[];
  previous_version_no: number;
  new_version_no: number;
  actor: string;
  reason: string;
  created_at: string;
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
  reviewer?: string | null;
  created_at?: string;
  updated_at?: string;
}
export interface ReviewCommentUpdateRequest {
  draft_text?: string;
  evidence_ids?: string[];
  status?: DraftStatus;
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
  resume: {
    resume_version_id?: string;
    preferred_city?: string | null;
    job_intent?: string | null;
    education?: ResumeItem[];
    experiences?: ResumeItem[];
    projects?: ResumeItem[];
    skills?: ResumeItem[];
    certificates?: ResumeItem[];
    parse_status: string;
    missing_fields: string[];
  };
}
export interface ReviewAuditEvent {
  id: number;
  task_code?: string | null;
  action: string;
  actor_id?: number | null;
  entity_type?: string | null;
  created_at: string;
}


/** 筛选任务列表项：对应 GET /screening-tasks。 */
export interface ScreeningTaskListItem {
  task_id: string;
  status: TaskStatus;
  progress: number;
  job_code: string;
  job_title: string;
  job_version_no: number;
  batch_code: string;
  model_version: string;
  prompt_version: string;
  rule_version: string;
  weight_version: string;
  created_by: string;
  result_count: number;
  created_at: string;
  updated_at: string;
}

export interface ScreeningTaskListPage {
  total: number;
  items: ScreeningTaskListItem[];
  page: number;
  page_size: number;
}

/** 真实审计日志：对应 GET /audit-logs。 */
export interface AuditLogEvent {
  id: number;
  actor_id?: number | null;
  actor_username?: string | null;
  action: string;
  request_id?: string | null;
  trace_id?: string | null;
  task_id?: number | null;
  task_code?: string | null;
  entity_type?: string | null;
  entity_id?: string | null;
  detail_json?: Record<string, unknown> | null;
  model_version?: string | null;
  prompt_version?: string | null;
  rule_version?: string | null;
  created_at: string;
}

export interface AuditLogPage {
  total: number;
  items: AuditLogEvent[];
  page: number;
  page_size: number;
}
/** 用户管理返回的用户摘要，对应 GET /users。 */
export interface UserSummary {
  id: number;
  username: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
}

/** 管理员创建用户请求，对应 POST /users。 */
export interface UserCreateRequest {
  username: string;
  password: string;
  role: UserRole;
}

/** 管理员修改用户角色请求。 */
export interface UserRoleUpdateRequest {
  role: UserRole;
}

/** 管理员启用/停用用户请求。 */
export interface UserStatusUpdateRequest {
  is_active: boolean;
}
