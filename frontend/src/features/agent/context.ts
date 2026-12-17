import type { AgentContext, PendingConfirmation, AgentConfirmationHistoryItem } from '../../api/types';

export const fields = [
  ['job_id', '岗位', /^JOB-[A-Z0-9](?:[A-Z0-9_-]{0,62}[A-Z0-9])?$/],
  ['task_id', '任务', /^TASK-[A-Z0-9](?:[A-Z0-9_-]{0,62}[A-Z0-9])?$/],
  ['candidate_code', '候选人', /^CAND-[A-Z0-9](?:[A-Z0-9_-]{0,62}[A-Z0-9])?$/],
  ['result_id', '筛选结果', /^RESULT-\d+$/],
  ['batch_code', '批次', /^BATCH-[A-Z0-9](?:[A-Z0-9_-]{0,62}[A-Z0-9])?$/],
  ['job_version_no', '岗位版本', /^[1-9]\d{0,8}$/],
  ['weight_profile_id', '权重配置', /^[\w.-]{1,32}$/],
] as const;

export function pageContext(path: string, search: string): AgentContext {
  const [, page, id] = path.split('/');
  const query = new URLSearchParams(search);
  const paths: Record<string, string> = { jobs: 'job_id', candidates: 'candidate_code', results: 'task_id', tasks: 'task_id' };
  const context: AgentContext = {};
  for (const [name,, pattern] of fields) {
    const pathValue = paths[page] === name && id ? id : null;
    const queryKey = name === 'task_id' ? 'task_code' : name;
    const queryValue = ['uploads', 'candidates', 'interview'].includes(page)
      ? (query.get(queryKey) ?? (page === 'uploads' ? query.get(name) : null))
      : null;
    const raw = pathValue ?? queryValue;
    if (!raw) continue;
    const value = ['job_id', 'task_id', 'candidate_code', 'batch_code', 'result_id'].includes(name)
      ? raw.toUpperCase()
      : raw;
    if (!pattern.test(value)) continue;
    if (name === 'job_version_no') context[name] = Number(value);
    else context[name] = value;
  }
  return context;
}

export function validContext(context: AgentContext) {
  return fields.every(([key,, re]) => !context[key] || re.test(String(context[key])));
}

// 只允许同一页面内的显式编辑覆盖页面。历史不能为新页面补字段。
export function selectContext(page: AgentContext, edited: AgentContext | undefined, history: AgentContext, linked: string[] = []) {
  if (edited) return edited;
  if (!Object.keys(page).length) return history;
  const target = { ...page };
  // 只恢复此页面、此线程上次明确提交过的关联字段，不从其他历史对象推断。
  for (const key of ['job_id', 'task_id', 'candidate_code', 'result_id'] as const) {
    if (!target[key] && linked.includes(key) && history[key]) target[key] = history[key];
  }
  return target;
}

// 独立选择业务对象时按身份切换。输入过程使用下方的草稿函数，不以半个编号作为基线。
export function editContext(old: AgentContext, key: keyof AgentContext, value: string, mode: 'select' | 'field' = 'select') {
  const identity = key === 'job_id' || key === 'task_id' || key === 'candidate_code' || key === 'result_id';
  const previous = old[key];
  // 半个编号不构成已有对象。只有替换已确定的独立对象才隔离关联字段。
  const replacing = mode === 'select' && identity && previous && previous !== value &&
    fields.some(([field,, pattern]) => field === key && pattern.test(String(previous)));
  const next: AgentContext = replacing ? {} : { ...old };
  if (!value) delete next[key];
  else Object.assign(next, { [key]: key === 'job_version_no' && /^[1-9]\d{0,8}$/.test(value) ? Number(value) : value });
  return next;
}

export type ContextDraft = Partial<Record<keyof AgentContext, string>>;

// 仅记录相对已应用上下文的差异。退格、粘贴、恢复原值都不触碰线程。
export function changeDraft(base: AgentContext, draft: ContextDraft, key: keyof AgentContext, raw: string) {
  const next = { ...draft };
  const value = raw.trim();
  const switching = (['job_id', 'task_id', 'result_id'] as const).some(k =>
    k !== key && base[k] && draft[k] !== undefined && draft[k] !== base[k]);
  if (value === (switching ? '' : String(base[key] ?? ''))) delete next[key];
  else next[key] = value;
  return next;
}

export function resolveDraft(base: AgentContext, draft: ContextDraft): AgentContext {
  // 已有岗位或任务被替换时，旧的关联关系失效，只带入本次明确填写的字段。
  const root = (['job_id', 'task_id', 'result_id'] as const).find(key => base[key] && draft[key] !== undefined && draft[key] !== base[key]);
  let next = root ? editContext(base, root, draft[root]!) : base;
  for (const [key] of fields) {
    const value = draft[key];
    if (key !== root && value !== undefined) next = editContext(next, key, value, 'field');
  }
  return next;
}

// 服务端优先取消息中出现的首个编码。存在冲突时要求用户明确切换对象。
export function messageContext(text: string, context: AgentContext): AgentContext | null {
  const next = { ...context };
  const resultCode = text.match(/RESULT-\d+/i)?.[0]?.toUpperCase();
  if (resultCode && context.result_id && resultCode !== context.result_id) return null;
  if (resultCode) {
    next.result_id = resultCode;
    // 明确引用新的 RESULT-xx 时，旧任务/候选人上下文不再作为本次对象；
    // 服务端会按结果编码反查唯一的 task_id 与 candidate_code。
    if (context.result_id !== resultCode) {
      delete next.task_id;
      delete next.candidate_code;
    }
  }
  const prefixes = { job_id: 'JOB', task_id: 'TASK', candidate_code: 'CAND', batch_code: 'BATCH' } as const;
  for (const key of Object.keys(prefixes) as (keyof typeof prefixes)[]) {
    if (resultCode && (key === 'task_id' || key === 'candidate_code')) continue;
    const prefix = prefixes[key];
    const code = text.match(new RegExp(prefix + '-[A-Za-z0-9-]+'))?.[0]?.toUpperCase();
    if (code && context[key] && code !== context[key]) return null;
    if (code) next[key] = code;
  }
  return next;
}

export function sameContext(a: AgentContext, b: AgentContext) {
  return fields.every(([key]) => (a[key] || null) === (b[key] || null));
}

export function deadlineOf(raw?: string | null) {
  return Date.parse(raw && !/(Z|[+-]\d\d:\d\d)$/i.test(raw) ? raw + 'Z' : raw ?? '');
}

// 仅对服务端声明支持的四种写动作展示确认卡；协议或参数异常时不提供执行入口。
function confirmationArguments(card: PendingConfirmation): Record<string, unknown> | null {
  const args = card.arguments as Record<string, unknown> | null | undefined;
  return args && typeof args === 'object' ? args : null;
}

function contextMatches(
  args: Record<string, unknown>,
  context: AgentContext,
  fieldsToCheck: Array<'task_id' | 'candidate_code' | 'job_id' | 'batch_code' | 'job_version_no' | 'weight_profile_id'>,
) {
  return fieldsToCheck.every((key) => !context[key] || context[key] === args[key]);
}

export function matchesCard(card: PendingConfirmation, context: AgentContext) {
  const a = confirmationArguments(card);
  if (!a) return false;

  if (card.action === 'start_screening') {
    return typeof a.job_code === 'string' && /^JOB-[\w-]+$/.test(a.job_code)
      && typeof a.batch_code === 'string' && /^BATCH-[\w-]+$/.test(a.batch_code)
      && Number.isInteger(a.job_version_no) && Number(a.job_version_no) > 0
      && typeof a.weight_profile_id === 'string' && !!a.weight_profile_id
      && typeof a.idempotency_key === 'string' && !!a.idempotency_key
      && (!context.job_id || context.job_id === a.job_code)
      && contextMatches(a, context, ['batch_code', 'job_version_no', 'weight_profile_id']);
  }

  const resultIdValid = typeof a.result_id === 'string' && /^RESULT-\d+$/.test(a.result_id);
  const taskIdValid = typeof a.task_id === 'string' && /^TASK-[\w-]+$/.test(a.task_id);
  const candidateValid = typeof a.candidate_code === 'string' && /^CAND-[\w-]+$/.test(a.candidate_code);
  // RESULT-xx 是唯一结果标识；只要显式结果一致，旧页面的 task/candidate 上下文
  // 不应阻止确认卡片显示。没有 result_id 上下文时仍按 task/candidate 严格核对。
  const resultContextValid = !context.result_id || context.result_id === a.result_id;
  const targetContextValid = taskIdValid && candidateValid && resultContextValid
    && (context.result_id ? true : contextMatches(a, context, ['task_id', 'candidate_code']));

  if (card.action === 'resolve_unknown') {
    return resultIdValid && targetContextValid
      && typeof a.rule_id === 'string' && a.rule_id.trim().length > 0 && a.rule_id.length <= 128
      && (a.decision === 'pass' || a.decision === 'fail')
      && typeof a.reason === 'string' && a.reason.trim().length > 0 && a.reason.length <= 1000;
  }

  if (card.action === 'generate_interview_questions') {
    return resultIdValid && targetContextValid
      && a.mode === 'generate_all'
      && Number.isInteger(a.count) && Number(a.count) >= 1 && Number(a.count) <= 10;
  }

  if (card.action === 'generate_comment_draft') {
    return resultIdValid && targetContextValid
      && typeof a.draft_text === 'string' && a.draft_text.trim().length > 0 && a.draft_text.length <= 1000
      && Array.isArray(a.evidence_ids) && a.evidence_ids.length > 0 && a.evidence_ids.length <= 5
      && a.evidence_ids.every((id) => typeof id === 'string' && /^EVID-\d+$/.test(id));
  }

  return false;
}

// 生成给确认卡片展示的简短参数摘要，不包含确认令牌或其他敏感信息。
export function confirmationParams(card: PendingConfirmation): string[] {
  const a = confirmationArguments(card);
  if (!a) return [];

  if (card.action === 'start_screening') {
    return [a.job_code, `v${a.job_version_no}`, a.batch_code, a.weight_profile_id].map(String);
  }

  if (card.action === 'resolve_unknown') {
    const decision = a.decision === 'pass' ? '满足' : a.decision === 'fail' ? '不满足' : String(a.decision ?? '');
    return [a.result_id, a.candidate_code, `规则 ${a.rule_id}`, decision, `原因：${a.reason}`].map(String);
  }

  if (card.action === 'generate_interview_questions') {
    return [a.result_id, a.candidate_code, `${a.count} 道面试题草稿`].map(String);
  }

  if (card.action === 'generate_comment_draft') {
    const text = String(a.draft_text ?? '');
    const preview = text.length > 40 ? `${text.slice(0, 40)}…` : text;
    const evidenceCount = Array.isArray(a.evidence_ids) ? a.evidence_ids.length : 0;
    return [a.result_id, a.candidate_code, `${evidenceCount} 条证据`, `草稿：${preview}`].map(String);
  }

  return [];
}

export function confirmationAction(card: PendingConfirmation, status?: AgentConfirmationHistoryItem['status'], now = Date.now()) {
  if (status === 'used' || !matchesCard(card, {})) return null;
  return status === 'expired' || !card.confirmation_token || !(deadlineOf(card.expires_at) > now) ? 'renew' : 'execute';
}
