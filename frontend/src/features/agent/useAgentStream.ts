import { useLayoutEffect, useRef, useState } from 'react';
import { isAxiosError } from 'axios';
import { getCurrentUser, subscribe } from '../../api/session';
import { visibleConfirmation, activatePage, archiveThread, archivedThreads, clearThreads } from './thread';
import { confirmationAction } from './context';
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

type Request = { message: string; context: AgentContext } | { action: 'renew' | 'execute'; card: PendingConfirmation; confirmationId: string };

export function useAgentStream(open: boolean, userId: number, scope: string) {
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

  useLayoutEffect(() => subscribe(() => {
    if (getCurrentUser()?.id !== userId) clearThreads(sessionStorage, key);
  }), [key, userId]);

  useLayoutEffect(() => {
    if (!open || stopped || !userId) return;
    let live = true;
    let locked = false;
    let stream: SseConnection | undefined;
    let retry: number | undefined;
    let attempt = 0;
    let thread = activatePage(sessionStorage, key, scope);
    const controller = new AbortController();
    const config = { signal: controller.signal };
    // 确认创建及执行遇到 401 也不能由公共拦截器自动重放。
    const writeConfig = { ...config, _retry: true };
    // 归档前一轮卡片后，延迟到达的 SSE 不能重新激活原操作。
    const hiddenKey = key + '.hidden';
    const usedKey = key + '.used';
    function visible(detail: AgentThreadDetail): History {
      const plan = detail.latest_plan ?? null;
      return {
        ...detail,
        latest_confirmation: visibleConfirmation(sessionStorage, key, detail.latest_confirmation),
        latest_plan: plan,
        mode: plan && plan.mode !== 'single' ? plan.mode : undefined,
      };
    }
    const path = () => '/agent/threads/' + encodeURIComponent(thread!);
    const read = async () => (await apiClient.get<AgentThreadDetail>(path(), {
      ...config, params: { message_limit: 50, tool_limit: 50 },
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
            sessionStorage.removeItem(key + '.linked');
            thread = null;
          }
        }
        if (!live) return;
        if (!thread) {
          const result = await apiClient.post<{ thread_id: string }>('/agent/threads', undefined, config);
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
      if (locked || !live || !thread || retry !== undefined || getCurrentUser()?.id !== userId) return false;
      if ('action' in request && (request.confirmationId === sessionStorage.getItem(usedKey) ||
          request.confirmationId === sessionStorage.getItem(hiddenKey) ||
          (request.action === 'execute' && confirmationAction(request.card) !== 'execute'))) return false;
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
          // 存字段名而非消息或用户输入，供同页恢复时核对服务端上下文。
          const linked = Object.keys(request.context).filter(k => ['job_id', 'task_id', 'candidate_code', 'result_id'].includes(k));
          sessionStorage.setItem(key + '.linked', linked.join(','));
          const { data } = await apiClient.post<AgentResponse>(path() + '/messages', request, config);
          answer = data.answer;
          preview = data.requires_confirmation ? data.pending_confirmation ?? undefined : undefined;
          hideCard = !preview;
        } else if (request.action === 'renew') {
          const { data } = await apiClient.post<ConfirmationCreated>('/agent/confirmations', {
            thread_id: thread, action: request.card.action, arguments: request.card.arguments,
          }, writeConfig);
          preview = data;
        } else {
          const token = request.card.confirmation_token;
          if (!token) return false;
          const { data } = await apiClient.post<ConfirmationExecuted>(
            '/agent/confirmations/' + encodeURIComponent(token) + '/execute',
            { arguments: request.card.arguments }, writeConfig,
          );
          answer = data.message;
          if (live && data.success) sessionStorage.setItem(usedKey, request.confirmationId);
          if (!data.success && live) setError('执行失败，请核对最新状态。');
        }
        ok = true;
      } catch (e) {
        // 409 已使用优先于可能滞后的历史快照，绝不为同一张卡再次签发。
        if (live && 'action' in request && isAxiosError(e) && e.response?.status === 409 &&
            String(e.response.data?.detail).includes('已使用')) {
          sessionStorage.setItem(usedKey, request.confirmationId);
        }
        if (live) setError(failure(e));
      } finally {
        // 消息 POST 没有 message_id。重新读取持久化记录，避免 HTTP 和 SSE 各追加一次。
        if (live) {
          try {
            const snapshot = await read();
            if (live) {
              if (hideCard && snapshot.latest_confirmation && /^CONF-\d+$/.test(snapshot.latest_confirmation.confirmation_id)) {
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
      controller.abort();
      window.clearTimeout(start);
      window.clearTimeout(retry);
      stream?.disconnect();
    };
  }, [open, stopped, key, revision, userId, scope]);

  function refresh(reset = false, keepHistory = false) {
    if (reset) {
      if (keepHistory) archiveThread(sessionStorage, key);
      else clearThreads(sessionStorage, key);
      sessionStorage.setItem(key + '.page', scope);
      sessionStorage.setItem(key + '.manual', '1');
      setPending(undefined);
      setHistory(empty);
      setOutgoing('');
    }
    setReady(false);
    setStopped(false);
    setRevision(n => n + 1);
  }

  return {
    history, outgoing, pending, ready, busy, stopped, error, notice, refresh,
    archives: archivedThreads(sessionStorage, key),
    linked: sessionStorage.getItem(key + '.page') === scope ? (sessionStorage.getItem(key + '.linked') ?? '').split(',') : [],
    manual: sessionStorage.getItem(key + '.page') === scope && !!sessionStorage.getItem(key + '.manual'),
    edit: () => {
      if (history.messages.length || history.latest_confirmation || history.tool_invocations.length ||
          Object.values(history.context).some(Boolean)) refresh(true, true);
      else sessionStorage.setItem(key + '.manual', '1');
    },
    dismiss: () => {
      const id = history.latest_confirmation?.confirmation_id;
      if (id && /^CONF-\d+$/.test(id)) sessionStorage.setItem(key + '.hidden', id);
      setPending(undefined);
      setHistory(h => ({ ...h, latest_confirmation: null }));
    },
    stop: () => { setStopped(true); setReady(false); setBusy(false); setPending(undefined); },
    send: (message: string, context: AgentContext) => submit.current({ message, context }),
    confirm: (card: PendingConfirmation, action: 'renew' | 'execute') => {
      const current = history.latest_confirmation;
      if (!current || !/^CONF-\d+$/.test(current.confirmation_id) || current.status === 'used') return;
      return submit.current({ card, action, confirmationId: current.confirmation_id });
    },
  };
}
