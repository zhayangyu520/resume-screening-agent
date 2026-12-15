import type { AgentToolInvocationHistoryItem } from '../../api/types';
import { redact } from './ChatMessage';

const states: Record<string, string> = {
  running: '调用中', pending: '排队中', success: '成功', failed: '失败',
  waiting_confirmation: '请求人工确认', requires_confirmation: '请求人工确认', retrying: '重试中',
};
export function ToolTraceItem({ tool }: { tool: AgentToolInvocationHistoryItem }) {
  const result = tool.result_masked;
  const ids = Array.isArray(result?.evidence_ids) ? result.evidence_ids.filter(id => /^EVID-[\w-]+$/.test(id)) : [];
  return <details className={'trace ' + tool.status} open={tool.status === 'failed' || undefined}>
    <summary>{tool.tool_name} · {states[tool.status] ?? tool.status}
      {tool.duration_ms != null && ' · ' + tool.duration_ms + ' ms'}</summary>
    {redact(String(result?.message || tool.error_code || '暂无结果摘要'))}
    {ids.length > 0 && <div>证据编号 {ids.join('、')}</div>}
  </details>;
}
