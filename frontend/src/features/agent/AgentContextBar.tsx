import { Button, Input, Space, Tag } from 'antd';
import type { AgentContext } from '../../api/types';

import { fields } from './context';
import { redact } from './privacy';

interface Props {
  context: AgentContext;
  editing: boolean;
  valid: boolean;
  change: (key: keyof AgentContext, value: string) => void;
  apply: () => void;
  cancel: () => void;
  reset: () => void;
  disabled: boolean;
}

export function AgentContextBar({ context, change, reset, disabled, editing, valid, apply, cancel }: Props) {
  return <details className="agent-context">
    <summary>{editing ? '上下文草稿' : '当前上下文'}　<span>{editing ? '待应用' : '编辑'}</span>
      <div>{fields.map(([key, label, re]) => context[key] && re.test(String(context[key])) ?
        <Tag color="blue" key={key}>{label} {redact(String(context[key]))}</Tag> : null)}
        {!Object.values(context).some(Boolean) && '未选择岗位、任务或候选人'}</div>
    </summary>
    <Space direction="vertical" style={{ width: '100%' }}>
      {fields.map(([key, label, re]) => <label key={key} className="agent-field">{label}
        <Input size="small"
        aria-label={label} disabled={disabled} value={context[key] == null ? '' : redact(String(context[key]))} placeholder={key}
        status={context[key] && !re.test(String(context[key])) ? 'error' : undefined}
        onChange={event => change(key, event.target.value)} /></label>)}
      <small>切换业务对象会隔离旧会话，旧消息仅供回看。</small>
      {editing ? <Space>
        <Button size="small" type="primary" disabled={disabled || !valid} onClick={apply}>应用上下文</Button>
        <Button size="small" onClick={cancel}>取消修改</Button>
      </Space> : <Button size="small" disabled={disabled} onClick={reset}>清除并新建会话</Button>}
    </Space>
  </details>;
}
