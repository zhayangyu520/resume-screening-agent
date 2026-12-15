import { useEffect, useRef, useState } from 'react';
import { isAxiosError } from 'axios';
import { apiClient } from '../../api/client';
import { connectAgentEvents, type SseConnection } from '../../api/sse';
import type {
  AgentContext, AgentResponse, AgentThreadDetail, ConfirmationCreated, ConfirmationExecuted, PendingConfirmation,
} from '../../api/types';
import { empty, mergeEvent, type History } from './events';

function failure(error: unknown) {
  if (!isAxiosError(error)) return '服务暂不可用，请刷新会话。';
  switch (error.response?.status) {
    case 401: return '登录已过期，请重新登录。';
    case 403: return '当前账号无权执行此操作。';
    case 404: return '未找到会话、确认或业务对象，请核对编号。';
    case 409: {
      const detail = String(error.response.data?.detail);
      if (detail.includes('过期')) return '确认已过期，请重新确认。';
      if (detail.includes('已使用')) return '确认已使用，请核对任务结果。';
      if (detail.includes('不一致')) return '确认参数不一致，请重新发起确认。';
      return '此操作暂时无法执行，请检查确认状态。';
    }
    case 422: return '请检查业务编号、版本和消息长度。';
    default: return '请求异常，请刷新历史核对结果，避免重复提交。';
  }
}

type Request = { message: string; context: AgentContext } | { action: 'renew' | 'execute'; card: PendingConfirmation };

export function useAgentStream(open: boolean, userId?: number) {
  const key = 'agent.thread.' + userId;
  const [history, setHistory] = useState<History>(empty);
  const [pending, setPending] = useState<(PendingConfirmation & { confirmationId?: string })>();
  const [outgoing, setOutgoing] = useState('');
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState(false);
  const [stopped, setStopped] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [revision, setRevision] = useState(0);
  const submit = useRef<(request: Request) => Promise<boolean>>(async () => false);

  useEffect(() => {
    if (!open || stopped || !userId) return;
    let live = true;
    let locked = false;
    let stream: SseConnection | undefined;
    let retry: number | undefined;
    let attempt = 0;
    let thread = sessionStorage.getItem(key);
    // 归档前一轮卡片后，延迟到达的 SSE 不能重新激活原操作。
    const hiddenKey = key + '.hidden';
    function visible(detail: AgentThreadDetail): History {
      const id = detail.latest_confirmation?.confirmation_id;
      return id && sessionStorage.getItem(hiddenKey) === id ? { ...detail, latest_confirmation: null } : detail;
    }
    const path = () => '/agent/threads/' + encodeURIComponent(thread!);
    const read = async () => (await apiClient.get<AgentThreadDetail>(path(), {
      params: { message_limit: 50, tool_limit: 50 },
    })).data;

    function reconnect() {
      if (!live || retry !== undefined) return;
      setReady(false);
      setNotice('实时连接中断，正在恢复历史…');
      retry = window.setTimeout(() => {
        retry = undefined;
        if (locked) reconnect();
        else void restore();
      }, Math.min(1000 * 2 ** attempt++, 15000));
    }

    async function restore() {
      try {
        let detail: AgentThreadDetail | undefined;
        if (thread) {
          try {
            detail = await read();
          } catch (e) {
            if (!live) return;
            if (!isAxiosError(e) || e.response?.status !== 404) throw e;
            sessionStorage.removeItem(key);
            thread = null;
          }
        }
        if (!live) return;
        if (!thread) {
          const result = await apiClient.post<{ thread_id: string }>('/agent/threads');
          if (!live) return;
          thread = result.data.thread_id;
          sessionStorage.setItem(key, thread);
        }
        setHistory(detail ? visible(detail) : empty);
        setPending(undefined);
        setOutgoing('');
        setReady(true);
        setNotice('');
        stream = connectAgentEvents(thread, {
          onEvent(event, data) {
            if (!live) return;
            attempt = 0;
            if (event === 'confirmation_required' && data.confirmation_id === sessionStorage.getItem(hiddenKey)) return;
            setHistory(h => mergeEvent(h, event, data));
          },
          onClose: reconnect,
        }, detail?.latest_event_id ?? 0);
      } catch (e) {
        if (!live) return;
        if (attempt && isAxiosError(e) && (!e.response || e.response.status >= 500)) reconnect();
        else {
          setNotice('');
          setError(failure(e));
        }
      }
    }

    submit.current = async request => {
      if (locked || !live || !thread || retry !== undefined) return false;
      locked = true;
      setBusy(true);
      setPending(undefined);
      setError('');
      let ok = false;
      let preview: PendingConfirmation | undefined;
      let answer = '';
      let hideCard = false;
      try {
        if ('message' in request) {
          setOutgoing(request.message);
          const { data } = await apiClient.post<AgentResponse>(path() + '/messages', request);
          answer = data.answer;
          preview = data.requires_confirmation ? data.pending_confirmation ?? undefined : undefined;
          hideCard = !preview;
        } else if (request.action === 'renew') {
          const { data } = await apiClient.post<ConfirmationCreated>('/agent/confirmations', {
            thread_id: thread, action: request.card.action, arguments: request.card.arguments,
          });
          preview = data;
        } else {
          const token = request.card.confirmation_token;
          if (!token) return false;
          const { data } = await apiClient.post<ConfirmationExecuted>(
            '/agent/confirmations/' + encodeURIComponent(token) + '/execute',
            { arguments: request.card.arguments },
          );
          answer = data.message;
          if (!data.success && live) setError('执行失败，请核对最新状态。');
        }
        ok = true;
      } catch (e) {
        if (live) setError(failure(e));
      } finally {
        // 消息 POST 没有 message_id。重新读取持久化记录，避免 HTTP 和 SSE 各追加一次。
        if (live) {
          try {
            const snapshot = await read();
            if (live) {
              if (hideCard && snapshot.latest_confirmation) {
                sessionStorage.setItem(hiddenKey, snapshot.latest_confirmation.confirmation_id);
              }
              setHistory(visible(snapshot));
              setOutgoing('');
              setPending(preview && { ...preview, confirmationId: snapshot.latest_confirmation?.confirmation_id });
            }
          } catch {
            if (live) {
              setError(old => old || '历史同步失败，请刷新会话核对结果。');
              setNotice(answer);
              setReady(false);
            }
          }
        }
        locked = false;
        if (live) setBusy(false);
      }
      return ok && live;
    };

    setReady(false);
    setBusy(false);
    setError('');
    setNotice('');
    setPending(undefined);
    // 推迟到挂载稳定后再创建线程，避免 StrictMode 重复创建。
    const start = window.setTimeout(restore, 0);
    return () => {
      live = false;
      window.clearTimeout(start);
      window.clearTimeout(retry);
      stream?.disconnect();
    };
  }, [open, stopped, key, revision, userId]);

  function refresh(reset = false) {
    if (reset) {
      sessionStorage.removeItem(key);
      sessionStorage.removeItem(key + '.hidden');
      setHistory(empty);
      setOutgoing('');
    }
    setReady(false);
    setStopped(false);
    setRevision(n => n + 1);
  }

  return {
    history, outgoing, pending, ready, busy, stopped, error, notice, refresh,
    dismiss: () => {
      const id = history.latest_confirmation?.confirmation_id;
      if (id) sessionStorage.setItem(key + '.hidden', id);
      setPending(undefined);
      setHistory(h => ({ ...h, latest_confirmation: null }));
    },
    stop: () => { setStopped(true); setReady(false); setBusy(false); setPending(undefined); },
    send: (message: string, context: AgentContext) => submit.current({ message, context }),
    confirm: (card: PendingConfirmation, action: 'renew' | 'execute') => submit.current({ card, action }),
  };
}
