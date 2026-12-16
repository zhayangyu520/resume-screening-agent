import type { AgentThreadDetail, AgentToolInvocationHistoryItem, AgentConfirmationHistoryItem } from '../../api/types';
import type { SseEventType, SsePayload } from '../../api/sse';

export type History = Pick<AgentThreadDetail, 'messages' | 'tool_invocations' | 'latest_confirmation' | 'context'>;
export const empty: History = { messages: [], tool_invocations: [], context: {} };

// 实时事件与历史记录共用业务编码，工具开始和结束更新同一行。
export function mergeEvent(history: History, event: SseEventType, data: SsePayload): History {
  if (event === 'agent_message' && typeof data.message_id === 'number' && typeof data.content === 'string') {
    const message_code = 'MSG-' + data.message_id;
    if (history.messages.some(m => m.message_code === message_code)) return history;
    const card = history.latest_confirmation;
    return {
      ...history,
      messages: [...history.messages, { message_code, content: data.content, role: 'assistant', created_at: new Date().toISOString() }],
      latest_confirmation: card && card.confirmation_id === data.confirmation_id ? { ...card, status: 'used' } : card,
    };
  }
  if (event === 'confirmation_required' && typeof data.confirmation_id === 'string' && /^CONF-\d+$/.test(data.confirmation_id)) {
    const previous = history.latest_confirmation?.confirmation_id;
    if (previous === data.confirmation_id || (previous &&
      Number(previous.slice(5)) > Number(data.confirmation_id.slice(5)))) return history;
    if (typeof data.action !== 'string' || !data.arguments || typeof data.arguments !== 'object') return history;
    const card: AgentConfirmationHistoryItem = {
      confirmation_id: data.confirmation_id, action: data.action, status: 'pending',
      arguments: data.arguments as Record<string, unknown>, reversible: data.reversible === true,
      summary: String(data.summary ?? ''), impact: String(data.impact ?? ''), expires_at: String(data.expires_at ?? ''),
    };
    return { ...history, latest_confirmation: card };
  }
  if (!['tool_started', 'tool_completed', 'tool_failed'].includes(event) || typeof data.invocation_id !== 'number') return history;
  const invocation_code = 'TOOL-' + data.invocation_id;
  const tools = history.tool_invocations.slice();
  const index = tools.findIndex(t => t.invocation_code === invocation_code);
  const old = tools[index];
  if (old && old.status !== 'running' && event === 'tool_started') return history;
  const tool: AgentToolInvocationHistoryItem = {
    invocation_code, tool_name: typeof data.tool_name === 'string' ? data.tool_name : old?.tool_name ?? '工具',
    arguments_masked: event === 'tool_started' && data.arguments && typeof data.arguments === 'object'
      ? data.arguments as Record<string, unknown> : old?.arguments_masked,
    status: event === 'tool_started' ? 'running' : event === 'tool_failed' ? 'failed' : 'success',
    duration_ms: typeof data.duration_ms === 'number' ? data.duration_ms : null,
    result_masked: { message: data.message, evidence_ids: data.evidence_ids, task_id: data.task_id, retry_count: data.retry_count },
    created_at: old?.created_at ?? new Date().toISOString(),
  };
  tools[index < 0 ? tools.length : index] = tool;
  return { ...history, tool_invocations: tools };
}
