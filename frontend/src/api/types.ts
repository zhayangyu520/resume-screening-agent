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

/** 分数拆解，直接来自后端，不在前端重算。 */
export interface ScoreBreakdown {
  skill_score: number;
  experience_score: number;
  project_score: number;
  skill_weight: number;
  experience_weight: number;
  project_weight: number;
  total_score: number;
}

/** 原文证据引用，对应后端 EvidenceRef。 */
export interface EvidenceRef {
  evidence_id: string;
  field_path: string;
  quote: string;
  page_no?: number | null;
  paragraph_no?: number | null;
  char_start?: number | null;
  char_end?: number | null;
  source_file_hash?: string | null;
  source_type?: string;
}

/** 单个技能匹配结论，来自后端。 */
export interface SkillMatch {
  skill: string;
  status: string;
  evidence_ids: string[];
  explanation: string;
}

/** 单条硬性条件结果，来自后端。 */
export interface HardConditionResult {
  rule_id: string;
  type: string;
  result: string;
  expected?: string | number | string[] | null;
  actual?: string | number | string[] | null;
  evidence_ids: string[];
  reason: string;
}

export interface ScreeningResult {
  result_id: string;
  task_id: string;
  candidate_code: string;
  eligibility: Eligibility;
  human_disposition: HumanDisposition;
  evidence_coverage: number;
  scores?: ScoreBreakdown | null;
  skill_matches?: SkillMatch[];
  hard_conditions?: HardConditionResult[];
  ranking_reasons?: string[];
  profile_summary?: string | null;
  evidence?: EvidenceRef[];
}

export interface ResultsResponse {
  task_id: string;
  total: number;
  items: ScreeningResult[];
  page?: number;
  page_size?: number;
}

/** 结构化简历中的通用条目（教育/经历/项目/技能/证书的共同可选字段）。 */
export interface ResumeItem {
  [key: string]: unknown;
  evidence?: EvidenceRef[];
}

/** 候选人详情响应，对应 GET /candidates/{candidate_code}?task_code=...。 */
export interface CandidateDetail {
  result: ScreeningResult;
  resume: {
    resume_version_id: string;
    preferred_city?: string | null;
    job_intent?: string | null;
    education: ResumeItem[];
    experiences: ResumeItem[];
    projects: ResumeItem[];
    skills: ResumeItem[];
    certificates: ResumeItem[];
    missing_fields?: string[];
    parse_status?: string;
  };
}

/** 从后端错误响应中提取 detail；不读取请求头或令牌，避免敏感信息进入 UI。 */
export function apiErrorMessage(error: unknown, fallback = '请求失败，请稍后重试'): string {
  if (typeof error === 'object' && error !== null && 'response' in error) {
    const detail = (error as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
    if (typeof detail === 'string' && detail.length > 0) return detail;
  }
  return fallback;
}

/** 判断是否为 403 无权限错误。 */
export function isForbidden(error: unknown): boolean {
  return (
    typeof error === 'object' &&
    error !== null &&
    'response' in error &&
    (error as { response?: { status?: number } }).response?.status === 403
  );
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
