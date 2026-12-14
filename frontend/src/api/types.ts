/**
 * 前端共享类型：定义岗位、筛选结果、人工处置和 Agent 响应的 TypeScript 接口。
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
