/**
 * SSE（Server-Sent Events）客户端封装。
 *
 * 说明：当前后端尚未提供 text/event-stream 路由，本模块只封装「客户端连接能力」，
 * 事件路径集中在这里定义为常量，待后端联调确认后只需改本文件，不影响调用方。
 *
 * 鉴权：原生 EventSource 无法设置 Authorization 头，因此采用 fetch + ReadableStream；
 * Token 从 session 模块读取，不在这里复制一套读取逻辑，也不输出到日志。
 *
 * 取消：返回 disconnect 函数，内部通过 AbortController 中断连接。
 */

import { getAccessToken } from './session';
import { notifyUnauthorized } from './client';

/** 任务状态流事件，对应 WP-06 第 8 节。 */
export type TaskEventType =
  | 'task_status'
  | 'parse_progress'
  | 'tool_started'
  | 'tool_completed'
  | 'tool_failed';

/** Agent 对话流事件（含多意图计划与有限 ReAct 的计划事件）。 */
export type AgentEventType =
  | 'agent_message'
  | 'confirmation_required'
  | 'tool_started'
  | 'tool_completed'
  | 'tool_failed'
  | 'plan_created'
  | 'plan_step_started'
  | 'plan_step_completed'
  | 'plan_step_failed'
  | 'plan_step_waiting_confirmation'
  | 'plan_waiting_confirmation'
  | 'plan_completed'
  | 'plan_partial'
  | 'plan_failed';

export type SseEventType = TaskEventType | AgentEventType;

/** 事件载荷：后端字段在契约中尚未固定，用未知字典避免前端臆造字段。 */
export type SsePayload = Record<string, unknown>;

/** 连接回调：按事件类型分发，错误与关闭由调用方决定如何呈现。 */
export interface SseCallbacks {
  onEvent?: (event: SseEventType, payload: SsePayload) => void;
  onError?: (error: Error) => void;
  onClose?: () => void;
}

/** 连接控制句柄。 */
export interface SseConnection {
  /** 主动断开连接（幂等）。 */
  disconnect: () => void;
}

/** 建议路径常量：后端实现 SSE 后按实际路径调整，调用方无需改动。 */
export const SSE_PATHS = {
  taskEvents: (taskId: string) => `/tasks/${encodeURIComponent(taskId)}/events`,
  agentEvents: (threadId: string) => `/agent/threads/${encodeURIComponent(threadId)}/events`,
} as const;

const baseURL = import.meta.env.VITE_API_BASE_URL ?? '/api/v1';

/** 解析单个 SSE 数据块，按空行分割事件帧。 */
function parseFrames(buffer: string): { frames: string[]; rest: string } {
  const normalized = buffer.replace(/\r\n/g, '\n');
  const parts = normalized.split('\n\n');
  return { frames: parts.slice(0, -1), rest: parts[parts.length - 1] ?? '' };
}

/** 把一帧 SSE 文本解析为事件名与数据；忽略心跳注释行。 */
function parseFrame(frame: string): { event: string; data: string } | null {
  let event = 'message';
  const dataLines: string[] = [];
  for (const line of frame.split('\n')) {
    if (!line || line.startsWith(':')) continue;
    if (line.startsWith('event:')) {
      event = line.slice(6).trim();
    } else if (line.startsWith('data:')) {
      dataLines.push(line.slice(5).trim());
    }
  }
  if (dataLines.length === 0) return null;
  return { event, data: dataLines.join('\n') };
}

const KNOWN_EVENTS = new Set<SseEventType>([
  'task_status',
  'parse_progress',
  'tool_started',
  'tool_completed',
  'tool_failed',
  'agent_message',
  'confirmation_required',
  'plan_created',
  'plan_step_started',
  'plan_step_completed',
  'plan_step_failed',
  'plan_step_waiting_confirmation',
  'plan_waiting_confirmation',
  'plan_completed',
  'plan_partial',
  'plan_failed',
]);

/**
 * 建立一条带 Bearer 的 SSE 连接。
 * @param path 以 / 开头的接口路径（不含 baseURL）
 */
function connect(path: string, callbacks: SseCallbacks): SseConnection {
  const controller = new AbortController();
  let closed = false;

  const close = () => {
    if (closed) return;
    closed = true;
    controller.abort();
    callbacks.onClose?.();
  };

  void (async () => {
    try {
      const token = getAccessToken();
      const headers: Record<string, string> = { Accept: 'text/event-stream' };
      if (token) headers.Authorization = `Bearer ${token}`;

      const response = await fetch(`${baseURL}${path}`, {
        headers,
        signal: controller.signal,
        credentials: 'omit',
      });

      if (response.status === 401) {
        // 未授权复用 Axios 拦截器的同一跳转逻辑，不在这里复制一套处理。
        notifyUnauthorized();
        throw new Error('SSE 连接未授权');
      }
      if (!response.ok || !response.body) {
        throw new Error(`SSE 连接失败（HTTP ${response.status}）`);
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder('utf-8');
      let buffer = '';

      while (!closed) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const { frames, rest } = parseFrames(buffer);
        buffer = rest;
        for (const frame of frames) {
          const parsed = parseFrame(frame);
          if (!parsed || !KNOWN_EVENTS.has(parsed.event as SseEventType)) continue;
          let payload: SsePayload = {};
          try {
            const decoded = JSON.parse(parsed.data) as unknown;
            if (decoded && typeof decoded === 'object' && !Array.isArray(decoded)) {
              payload = decoded as SsePayload;
            } else {
              payload = { value: decoded };
            }
          } catch {
            payload = { text: parsed.data };
          }
          callbacks.onEvent?.(parsed.event as SseEventType, payload);
        }
      }
      close();
    } catch (error) {
      if (closed) return; // 主动断开不算错误。
      const message = error instanceof Error ? error.message : 'SSE 连接异常';
      callbacks.onError?.(new Error(message));
      close();
    }
  })();

  return { disconnect: close };
}

/** 订阅筛选任务事件（task_status / parse_progress / tool_*）。 */
export function connectTaskEvents(taskId: string, callbacks: SseCallbacks): SseConnection {
  return connect(SSE_PATHS.taskEvents(taskId), callbacks);
}

/** 订阅 Agent 事件（agent_message / confirmation_required / tool_*）。 */
export function connectAgentEvents(threadId: string, callbacks: SseCallbacks, afterId?: number): SseConnection {
  const query = afterId === undefined ? '' : '?after_id=' + afterId;
  return connect(SSE_PATHS.agentEvents(threadId) + query, callbacks);
}
