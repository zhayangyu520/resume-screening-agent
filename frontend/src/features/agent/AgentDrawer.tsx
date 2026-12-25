import { RobotOutlined, SendOutlined } from '@ant-design/icons';
import { Button, Drawer, Input, Spin } from 'antd';
import { useEffect, useRef, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { useAuth } from '../../api/session';
import type { AgentContext } from '../../api/types';
import { changeDraft, resolveDraft, type ContextDraft, selectContext, sameContext, messageContext, matchesCard, pageContext, validContext } from './context';
import { PreviousMessages } from './PreviousMessages';
import { redact } from './privacy';
import { AgentContextBar } from './AgentContextBar';
import { AgentErrorState } from './AgentErrorState';
import { ChatMessage } from './ChatMessage';
import { ConfirmationCard } from './ConfirmationCard';
import { ModeBadge, PlanTimeline } from './PlanTimeline';
import { retryQuery } from './trace';
import { ToolTraceItem } from './ToolTraceItem';
import { useAgentStream } from './useAgentStream';
import './drawer.css';

interface Props { open: boolean; onClose: () => void }

export default function AgentDrawer(props: Props) {
  const { currentUser } = useAuth();
  const { pathname, search } = useLocation();
  const page = pageContext(pathname, search);
  // 主键切换同步卸载旧流、确认卡及编辑草稿。页面标识不包含原始 URL。
  const scope = JSON.stringify([redact(pathname.split('/')[1]), Object.entries(page).map(([k, v]) => [k, redact(String(v))])]);
  return currentUser && <Conversation key={currentUser.id + scope} {...props}
    userId={currentUser.id} page={page} scope={scope} />;
}

function Conversation({ open, onClose, userId, page, scope }: Props & {
  userId: number; page: AgentContext; scope: string;
}) {
  const agent = useAgentStream(open, userId, scope);
  const { history, pending, outgoing, busy, ready, stopped } = agent;
  const [input, setInput] = useState('');
  const [edited, setEdited] = useState<AgentContext>();
  const [draft, setDraft] = useState<ContextDraft>({});
  const editing = Object.keys(draft).length > 0;
  const log = useRef<HTMLDivElement>(null);
  const base = selectContext(agent.manual ? {} : page, edited, history.context, agent.linked);
  const target = editing ? resolveDraft(base, draft) : messageContext(input, base);
  const context = target ?? base;
  const valid = !!target && validContext(context) && Object.values(context).every(v =>
    v == null || redact(String(v)) === String(v));
  const card = history.latest_confirmation;
  // 新的 SSE 卡片不能复用另一动作的令牌。
  const preview = pending && card && (card.action === pending.action &&
    matchesCard(pending, context) && matchesCard(card, context) &&
    card.arguments.idempotency_key === pending.arguments.idempotency_key &&
    card.confirmation_id === pending.confirmationId) ? pending : card;
  const cardKey = card?.confirmation_id ?? preview?.expires_at ?? '';
  const disabledByStream = busy || !ready || stopped;
  const disabled = disabledByStream || editing;
  const canSend = !disabled && valid && !!input.trim() && input.length <= 8000;
  const running = history.tool_invocations.some(tool => tool.status === 'running');
  const plan = history.latest_plan ?? null;
  const mode = history.mode ?? (plan && plan.mode !== 'single' ? plan.mode : undefined);

  useEffect(() => {
    if (open && log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [open, history, outgoing, pending]);

  async function send() {
    if (!canSend) return;
    if (await agent.send(input.trim(), context)) {
      setEdited(context);
      setInput('');
    }
  }

  return <Drawer open={open} width={420} onClose={onClose} afterOpenChange={visible => {
      if (visible && log.current) log.current.scrollTop = log.current.scrollHeight;
    }}
    title={<><RobotOutlined /> 招聘助手</>}
    extra={stopped ? <Button onClick={() => agent.refresh()}>恢复连接</Button> :
      <Button size="small" disabled={!ready} onClick={agent.stop}>停止接收</Button>}
    styles={{ body: { padding: 0, display: 'flex', flexDirection: 'column' } }}>
    <AgentContextBar context={context} editing={editing} valid={valid}
      change={(key, value) => setDraft(previous => changeDraft(base, previous, key, value))}
      apply={() => {
        if (!editing || !valid || disabledByStream) return;
        if (!sameContext(base, context)) {
          agent.edit();
          setEdited(context);
        }
        setDraft({});
      }}
      cancel={() => setDraft({})}
      disabled={disabledByStream}
      reset={() => { setDraft({}); setEdited({}); setInput(''); agent.refresh(true); }} />
    <div className="agent-log" role="log" ref={log}>
      {agent.archives.map((id, i) => <PreviousMessages key={id} id={id} index={agent.archives.length - i} />)}
      <ModeBadge mode={mode} />
      {!ready && !agent.error && !agent.notice && !stopped && <Spin />}
      {ready && !history.messages.length && !outgoing && <div className="welcome">
        <RobotOutlined style={{ fontSize: 30, color: '#205689' }} />
        <strong>想先了解什么？</strong>
        <span>可以查询岗位、查看排名，或为一批简历发起筛选。</span>
        {['搜索岗位', '这个任务前 3 名是谁', '帮我筛选这批简历'].map(q =>
          <Button key={q} onClick={() => setInput(q)}>{q}</Button>)}
      </div>}
      {history.messages.map(m => <ChatMessage key={m.message_code} role={m.role} content={m.content} />)}
      {outgoing && <ChatMessage role="user" content={outgoing} />}
      <PlanTimeline plan={plan} />
      {!!history.tool_invocations.length && <section aria-label="工具调用轨迹">
        <strong>工具调用 · {history.tool_invocations.length}</strong>
        {history.tool_invocations.map(t => {
          const query = retryQuery(t, base);
          return <ToolTraceItem key={t.invocation_code} tool={t} disabled={disabled || !valid}
            reload={() => agent.refresh()} retry={query && !input && !preview ? () => void agent.send(query, base) : undefined} />;
        })}
      </section>}
      {busy && <div role="status">{running ? '正在调用工具…' : '正在处理…'}</div>}
      {preview && !editing && ready && valid && sameContext(base, context) && matchesCard(preview, context) && !busy && !stopped && <ConfirmationCard key={cardKey}
        card={preview} status={card?.status} disabled={disabled}
        onCancel={agent.dismiss}
        onConfirm={action => void agent.confirm(preview, action)} />}
    </div>
    <div className="agent-composer">
      {stopped ? <div role="status">已停止接收，后台任务可能仍在运行。</div> : <>
        {agent.notice && <div role="status">{redact(agent.notice)}</div>}
        {agent.error && <AgentErrorState error={agent.error} refresh={() => agent.refresh()} />}
      </>}
      {editing && valid && <span role="status">请先应用或取消上下文修改。</span>}
      {!valid && <span role="alert">{target ? '请填写业务编码和正整数版本号。' : '消息与当前对象不同，请先修改上下文。'}</span>}
      <Input.TextArea value={busy ? '' : input} disabled={disabled} autoSize={{ minRows: 2, maxRows: 5 }}
        aria-label="提问" placeholder="输入问题，Shift + Enter 换行"
        onChange={e => setInput(e.target.value)}
        onPressEnter={e => {
          if (!e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(); }
        }} />
      <div className="agent-actions">
        <span>{input.length > 8000 ? '消息过长，请缩短' : (busy ? 0 : input.length) + ' / 8000'}</span>
        <Button type="primary" disabled={!canSend} icon={<SendOutlined />} onClick={send}>发送</Button>
      </div>
    </div>
  </Drawer>;
}
