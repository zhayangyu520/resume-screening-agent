import type { AgentContext, AgentToolInvocationHistoryItem } from '../../api/types';

// 只允许从确定的只读工具和完全匹配的业务编码构造固定查询，不重放原始消息。
export function retryQuery(tool: AgentToolInvocationHistoryItem, context: AgentContext) {
  if (tool.status !== 'failed') return;
  const args = tool.arguments_masked;
  if (!args) return;
  if (tool.tool_name === 'get_job' && context.job_id && context.job_id === args.job_id) return '岗位详情';
  if (!context.task_id || args.task_id !== context.task_id) return;
  if (tool.tool_name === 'get_task_status') return '任务状态';
  if (tool.tool_name === 'get_rankings' && typeof args.limit === 'number' &&
    Number.isInteger(args.limit) && args.limit > 0 && args.limit <= 20) return '排名前' + args.limit + '名';
  if (!context.candidate_code || args.candidate_code !== context.candidate_code) return;
  if (tool.tool_name === 'get_candidate_detail') return '候选人详情';
  if (tool.tool_name === 'explain_candidate') return '解释候选人';
}

export function evidenceTarget(tool: AgentToolInvocationHistoryItem) {
  const candidate = tool.arguments_masked?.candidate_code;
  const task = tool.arguments_masked?.task_id ?? tool.result_masked?.task_id;
  if (typeof candidate !== 'string' || !/^CAND-[\w-]+$/.test(candidate) ||
      typeof task !== 'string' || !/^TASK-[\w-]+$/.test(task)) return;
  return { candidate, task };
}
