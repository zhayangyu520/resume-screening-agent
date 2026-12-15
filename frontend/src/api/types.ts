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
  tool_name?: string;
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
