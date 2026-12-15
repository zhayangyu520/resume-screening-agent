import { Button, Input, Space, Tag } from 'antd';
import type { AgentContext } from '../../api/types';

const fields = [
  ['job_id', '岗位', /^JOB-[\w-]+$/],
  ['task_id', '任务', /^TASK-[\w-]+$/],
  ['candidate_code', '候选人', /^CAND-[\w-]+$/],
  ['batch_code', '批次', /^BATCH-[\w-]+$/],
  ['job_version_no', '岗位版本', /^[1-9]\d{0,8}$/],
  ['weight_profile_id', '权重配置', /^[\w.-]{1,32}$/],
] as const;

export function pageContext(path: string, search: string): AgentContext {
  const [, page, id] = path.split('/');
  const query = new URLSearchParams(search);
  const paths: Record<string, string> = { jobs: 'job_id', candidates: 'candidate_code', results: 'task_id', tasks: 'task_id' };
  const context: AgentContext = {};
  for (const [name,, pattern] of fields) {
    const value = paths[page] === name && id ? id : (page === 'uploads' ? query.get(name) : null);
    if (value && pattern.test(value)) {
      if (name === 'job_version_no') context[name] = Number(value);
      else context[name] = value;
    }
  }
  return context;
}

export function validContext(context: AgentContext) {
  return fields.every(([key,, re]) => !context[key] || re.test(String(context[key])));
}

interface Props {
  context: AgentContext;
  change: (value: AgentContext) => void;
  reset: () => void;
  disabled: boolean;
}

export function AgentContextBar({ context, change, reset, disabled }: Props) {
  return <details className="agent-context">
    <summary>当前上下文　<span>编辑</span>
      <div>{fields.map(([key, label, re]) => context[key] && re.test(String(context[key])) ?
        <Tag color="blue" key={key}>{label} {context[key]}</Tag> : null)}
        {!Object.values(context).some(Boolean) && '未选择岗位、任务或候选人'}</div>
    </summary>
    <Space direction="vertical" style={{ width: '100%' }}>
      {fields.map(([key, label, re]) => <label key={key} className="agent-field">{label}
        <Input size="small"
        aria-label={label} disabled={disabled} value={context[key] ?? ''} placeholder={key}
        status={context[key] && !re.test(String(context[key])) ? 'error' : undefined}
        onChange={event => {
          const value = event.target.value.trim();
          change({ ...context, [key]: !value ? undefined : key === 'job_version_no' && re.test(value) ? Number(value) : value });
        }} /></label>)}
      <small>留空时服务端可能沿用本轮会话的对象。切换无关任务时请新建会话。</small>
      <Button size="small" disabled={disabled} onClick={reset}>清除并新建会话</Button>
    </Space>
  </details>;
}
