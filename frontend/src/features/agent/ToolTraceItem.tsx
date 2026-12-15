import { useState } from 'react';
import { Button } from 'antd';
import { apiClient } from '../../api/client';
import type { AgentToolInvocationHistoryItem } from '../../api/types';
import { redact } from './privacy';
import { evidenceTarget } from './trace';

const states: Record<string, string> = {
  running: '调用中', pending: '排队中', success: '成功', failed: '失败',
  waiting_confirmation: '请求人工确认', requires_confirmation: '请求人工确认', retrying: '重试中',
};

type Evidence = { evidence_id: string; quote: string; page_no?: number };
type Detail = { result: { task_id: string; candidate_code: string; evidence: Evidence[] } };
interface Props {
  tool: AgentToolInvocationHistoryItem;
  retry?: () => void;
  reload: () => void;
  disabled: boolean;
}

export function ToolTraceItem({ tool, retry, reload, disabled }: Props) {
  const [excerpt, setExcerpt] = useState('');
  const [loading, setLoading] = useState(false);
  const result = tool.result_masked;
  const ids = Array.isArray(result?.evidence_ids) ? result.evidence_ids.filter((id): id is string =>
    typeof id === 'string' && /^EVID-[\w-]+$/.test(id) && redact(id) === id) : [];
  const target = evidenceTarget(tool);
  const failed = tool.status === 'failed';
  const reason = redact(result?.message) || redact(tool.error_code);
  const count = result?.retry_count;
  async function view() {
    if (!target || loading) return;
    setLoading(true);
    try {
      const { data: { result: detail } } = await apiClient.get<Detail>('/candidates/' + target.candidate,
        { params: { task_code: target.task } });
      const rows = detail.candidate_code === target.candidate && detail.task_id === target.task ?
        detail.evidence.filter(e => ids.includes(e.evidence_id)) : [];
      setExcerpt(rows.map(e => e.evidence_id + ' · ' + redact(e.quote).slice(0, 200)).join('\n') || '当前结果没有匹配的证据。');
    } catch { setExcerpt('证据暂时无法读取，请稍后重试。'); }
    finally { setLoading(false); }
  }
  return <details className={'trace ' + (failed ? 'failed' : tool.status === 'success' ? 'success' : '')} open={failed || undefined}>
    <summary>{redact(tool.tool_name)} · {Object.hasOwn(states, tool.status) ? states[tool.status] : '未知状态'}
      {typeof tool.duration_ms === 'number' && ' · ' + tool.duration_ms + ' ms'}</summary>
    <div>{failed && '失败原因：'}{reason || (failed ? '服务端未返回具体原因' : '暂无结果摘要')}</div>
    {typeof count === 'number' && Number.isSafeInteger(count) && count >= 0 && <div>重试次数 {count}</div>}
    {failed && <Button size="small" disabled={disabled} onClick={retry ?? reload}>{retry ? '重试只读查询' : '刷新会话状态'}</Button>}
    {ids.length > 0 && <div>证据编号 {ids.join('、')}
      {target ? <Button type="link" size="small" loading={loading} disabled={disabled} onClick={view}>查看证据</Button> :
        '（缺少对应任务或候选人，仅提供编号）'}</div>}
    {excerpt && <div style={{ whiteSpace: 'pre-wrap' }}>{excerpt}</div>}
  </details>;
}
