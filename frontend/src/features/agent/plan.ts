/**
 * Agent 多意图计划 / 有限 ReAct 的纯函数状态合并与展示文案。
 * 不依赖 React 或 DOM，便于用 node --test 直接验证。
 * 所有面向用户的字段都经过 redact 脱敏，且不消费 arguments 中的敏感参数。
 */
import type { AgentMode, AgentPlan, AgentPlanStep, PlanStatus, PlanStepStatus } from '../../api/types';
import type { SseEventType, SsePayload } from '../../api/sse';
import { redact } from './privacy.ts';

/** 步骤状态优先级：仅允许前进或同态补充，杜绝状态回退。 */
const STEP_RANK: Record<PlanStepStatus, number> = {
  pending: 0,
  running: 1,
  waiting_confirmation: 2,
  success: 3,
  failed: 3,
  skipped: 3,
};

/** 计划状态优先级。 */
const PLAN_RANK: Record<PlanStatus, number> = {
  pending: 0,
  running: 1,
  waiting_confirmation: 2,
  completed: 3,
  partial: 3,
  failed: 3,
  cancelled: 3,
};

const STEP_STATUSES = new Set<string>(Object.keys(STEP_RANK));
const PLAN_STATUSES = new Set<string>(Object.keys(PLAN_RANK));
const MODES = new Set<string>(['single', 'plan', 'react']);

export const MODE_LABEL: Record<AgentMode, string> = {
  single: '单意图',
  plan: '多步计划',
  react: '有限 ReAct',
};

export const STEP_STATUS_LABEL: Record<PlanStepStatus, string> = {
  pending: '等待',
  running: '执行中',
  success: '成功',
  failed: '失败',
  skipped: '跳过',
  waiting_confirmation: '等待确认',
};

/** 状态颜色与任务书 4.2 建议一致。 */
export const STEP_STATUS_COLOR: Record<PlanStepStatus, string> = {
  pending: 'default',
  running: 'processing',
  success: 'success',
  failed: 'error',
  skipped: 'default',
  waiting_confirmation: 'warning',
};

function text(value: unknown): string | null {
  return typeof value === 'string' && value.trim() ? value : null;
}

function safeCode(value: unknown): string | null {
  const s = text(value);
  return s && /^[A-Za-z0-9_-]{1,64}$/.test(s) ? s : null;
}

function safeMode(value: unknown): AgentMode | null {
  const s = text(value);
  return s && MODES.has(s) ? s as AgentMode : null;
}

function safeStepStatus(value: unknown): PlanStepStatus | null {
  const s = text(value);
  return s && STEP_STATUSES.has(s) ? s as PlanStepStatus : null;
}

function safePlanStatus(value: unknown): PlanStatus | null {
  const s = text(value);
  return s && PLAN_STATUSES.has(s) ? s as PlanStatus : null;
}

function safeNumber(value: unknown): number | null {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0 ? value : null;
}

function safeEvidence(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value.filter((id): id is string =>
    typeof id === 'string' && /^EVID-[\w-]+$/.test(id) && redact(id) === id).slice(0, 20);
}

/** 只保留安全展示字段，丢弃 arguments、bindings 等可能含敏感内容的载荷。 */
function sanitizeStep(raw: Record<string, unknown>): AgentPlanStep | null {
  const step_id = safeCode(raw.step_id);
  const status = safeStepStatus(raw.status) ?? 'pending';
  if (!step_id) return null;
  return {
    step_id: redact(step_id),
    intent: redact(text(raw.intent) ?? ''),
    tool_name: redact(text(raw.tool_name) ?? ''),
    arguments: {},
    depends_on: Array.isArray(raw.depends_on) ? raw.depends_on.filter((d): d is string => !!safeCode(d)).slice(0, 20) : [],
    bindings: {},
    requires_confirmation: raw.requires_confirmation === true,
    status,
    error_code: safeCode(raw.error_code) ? redact(raw.error_code as string) : null,
    result_summary: text(raw.message) ?? text(raw.result_summary) ? redact((text(raw.message) ?? text(raw.result_summary)) as string).slice(0, 500) : null,
    evidence_ids: safeEvidence(raw.evidence_ids),
    duration_ms: safeNumber(raw.duration_ms),
    retry_count: safeNumber(raw.retry_count) ?? 0,
  };
}

function sanitizePlan(raw: Record<string, unknown>): AgentPlan | null {
  const plan_id = safeCode(raw.plan_id);
  if (!plan_id) return null;
  const steps = Array.isArray(raw.steps) ? raw.steps : [];
  const merged: AgentPlanStep[] = [];
  for (const item of steps) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) continue;
    const step = sanitizeStep(item as Record<string, unknown>);
    if (step && !merged.some(s => s.step_id === step.step_id)) merged.push(step);
  }
  return {
    plan_id: redact(plan_id),
    mode: safeMode(raw.mode) ?? 'plan',
    original_message: redact(text(raw.original_message) ?? ''),
    steps: merged,
    status: safePlanStatus(raw.status) ?? safePlanStatus(raw.plan_status) ?? 'pending',
    stop_reason: safeCode(raw.stop_reason) ? redact(raw.stop_reason as string) : null,
    evidence_ids: safeEvidence(raw.evidence_ids),
  };
}

function sameList(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((v, i) => v === b[i]);
}

/** 合并单个步骤；状态只允许前进，同态只补充缺失的元信息，终态之间不互相覆盖。无变化时返回原引用。 */
function mergeStep(current: AgentPlanStep | undefined, incoming: AgentPlanStep): AgentPlanStep {
  if (!current) return incoming;
  const currentRank = STEP_RANK[current.status];
  const incomingRank = STEP_RANK[incoming.status];
  const status = incomingRank > currentRank ? incoming.status : current.status;
  const sameState = status === current.status;
  const tool_name = incoming.tool_name || current.tool_name;
  const intent = incoming.intent || current.intent;
  const depends_on = incoming.depends_on.length ? incoming.depends_on : current.depends_on;
  const requires_confirmation = current.requires_confirmation || incoming.requires_confirmation;
  const duration_ms = incoming.duration_ms ?? current.duration_ms;
  const retry_count = Math.max(current.retry_count, incoming.retry_count);
  const evidence_ids = incoming.evidence_ids.length ? incoming.evidence_ids : current.evidence_ids;
  const error_code = sameState
    ? current.error_code ?? incoming.error_code
    : status === 'failed' || status === 'skipped' ? incoming.error_code : current.error_code;
  const result_summary = sameState
    ? current.result_summary ?? incoming.result_summary
    : incoming.result_summary ?? current.result_summary;
  if (
    status === current.status &&
    tool_name === current.tool_name &&
    intent === current.intent &&
    sameList(depends_on, current.depends_on) &&
    requires_confirmation === current.requires_confirmation &&
    duration_ms === current.duration_ms &&
    retry_count === current.retry_count &&
    sameList(evidence_ids, current.evidence_ids) &&
    error_code === current.error_code &&
    result_summary === current.result_summary
  ) return current;
  return {
    ...current, status, tool_name, intent, depends_on, requires_confirmation,
    duration_ms, retry_count, evidence_ids, error_code, result_summary,
  };
}

function mergeSteps(current: AgentPlanStep[], incoming: AgentPlanStep[]): AgentPlanStep[] {
  let result = current;
  const added: AgentPlanStep[] = [];
  for (const step of incoming) {
    const index = result.findIndex(s => s.step_id === step.step_id);
    if (index < 0) added.push(step);
    else {
      const merged = mergeStep(result[index], step);
      if (merged !== result[index]) {
        if (result === current) result = current.slice();
        result[index] = merged;
      }
    }
  }
  if (added.length) {
    if (result === current) result = current.slice();
    result.push(...added);
  }
  return result;
}

function withStatus(plan: AgentPlan, status: PlanStatus | null, stopReason: unknown): AgentPlan {
  const nextStatus = status && PLAN_RANK[status] >= PLAN_RANK[plan.status] ? status : plan.status;
  const reason = safeCode(stopReason) ? redact(stopReason as string) : null;
  const finalReason = reason ?? plan.stop_reason;
  if (nextStatus === plan.status && finalReason === plan.stop_reason) return plan;
  return { ...plan, status: nextStatus, stop_reason: finalReason };
}

const PLAN_STEP_EVENTS: Record<string, PlanStepStatus> = {
  plan_step_started: 'running',
  plan_step_completed: 'success',
  plan_step_failed: 'failed',
  plan_step_waiting_confirmation: 'waiting_confirmation',
};

const PLAN_FINAL_EVENTS: Record<string, PlanStatus> = {
  plan_completed: 'completed',
  plan_partial: 'partial',
  plan_failed: 'failed',
};

/**
 * 把一个 Agent SSE 事件合并进当前计划。
 * - plan_created 初始化步骤，同 plan_id 重复到达只补齐不覆盖；
 * - plan_step_* 按 plan_id + step_id 幂等更新，状态不回退；
 * - plan_completed/partial/failed 更新计划终态并同步终态步骤快照；
 * - agent_message 携带 plan 时作为完整快照合并；
 * - 旧响应没有计划字段时返回 null（保持原行为）。
 */
function samePlan(a: AgentPlan, b: AgentPlan): boolean {
  return a.plan_id === b.plan_id && a.mode === b.mode && a.status === b.status &&
    a.stop_reason === b.stop_reason && a.original_message === b.original_message &&
    sameList(a.evidence_ids, b.evidence_ids) && a.steps.length === b.steps.length &&
    a.steps.every((s, i) => s === b.steps[i]);
}

/** 内容未变化时返回原引用，保证重复事件幂等且不触发多余渲染。 */
function stable(current: AgentPlan | null, next: AgentPlan): AgentPlan {
  return current && samePlan(current, next) ? current : next;
}

export function mergePlan(current: AgentPlan | null, event: SseEventType, data: SsePayload): AgentPlan | null {
  if (event === 'agent_message') {
    const raw = data.plan;
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return current;
    const snap = sanitizePlan(raw as Record<string, unknown>);
    if (!snap) return current;
    if (current && current.plan_id !== snap.plan_id) {
      return stable(current, withStatus({
        ...snap,
        mode: safeMode(data.mode) ?? snap.mode,
      }, safePlanStatus(data.plan_status) ?? snap.status, data.stop_reason));
    }
    const mode = safeMode(data.mode) ?? snap.mode;
    const next = withStatus({
      ...snap,
      mode: current ? current.mode : mode,
      steps: current ? mergeSteps(current.steps, snap.steps) : snap.steps,
      stop_reason: snap.stop_reason ?? (safeCode(data.stop_reason) ? redact(data.stop_reason as string) : null),
    }, safePlanStatus(data.plan_status) ?? snap.status, data.stop_reason);
    return stable(current, next);
  }

  if (event === 'plan_created') {
    const created = sanitizePlan(data);
    if (!created) return current;
    if (current && current.plan_id !== created.plan_id) return created;
    if (!current) return withStatus(created, 'pending', null);
    return stable(current, {
      ...current,
      mode: safeMode(data.mode) ?? current.mode,
      steps: mergeSteps(current.steps, created.steps),
    });
  }

  const stepStatus = PLAN_STEP_EVENTS[event];
  if (stepStatus) {
    const planId = safeCode(data.plan_id);
    if (!current || (planId && current.plan_id !== planId)) return current;
    const stepId = safeCode(data.step_id);
    if (!stepId) return current;
    const step = sanitizeStep({ ...data, step_id: stepId, status: stepStatus });
    if (!step) return current;
    const steps = mergeSteps(current.steps, [step]);
    const planStatus = event === 'plan_step_waiting_confirmation' ? 'waiting_confirmation' : null;
    return stable(current, withStatus({ ...current, steps }, planStatus, data.stop_reason));
  }

  if (event === 'plan_waiting_confirmation') {
    const planId = safeCode(data.plan_id);
    if (!current || (planId && current.plan_id !== planId)) return current;
    return withStatus(current, 'waiting_confirmation', data.stop_reason);
  }

  const finalStatus = PLAN_FINAL_EVENTS[event];
  if (finalStatus) {
    const planId = safeCode(data.plan_id);
    if (!current || (planId && current.plan_id !== planId)) return current;
    const steps = Array.isArray(data.steps)
      ? mergeSteps(current.steps, data.steps.filter((s): s is Record<string, unknown> => !!s && typeof s === 'object' && !Array.isArray(s))
          .map(s => sanitizeStep(s)).filter((s): s is AgentPlanStep => !!s))
      : current.steps;
    const status = safePlanStatus(data.plan_status) ?? finalStatus;
    const evidence = safeEvidence(data.evidence_ids);
    return stable(current, withStatus(
      { ...current, steps, evidence_ids: evidence.length ? evidence : current.evidence_ids },
      status, data.stop_reason,
    ));
  }

  return current;
}
