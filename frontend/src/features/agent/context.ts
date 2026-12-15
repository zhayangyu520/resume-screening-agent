import type { AgentContext, PendingConfirmation, AgentConfirmationHistoryItem } from '../../api/types';

export const fields = [
  ['job_id', '岗位', /^JOB-[A-Z0-9](?:[A-Z0-9_-]{0,62}[A-Z0-9])?$/],
  ['task_id', '任务', /^TASK-[A-Z0-9](?:[A-Z0-9_-]{0,62}[A-Z0-9])?$/],
  ['candidate_code', '候选人', /^CAND-[A-Z0-9](?:[A-Z0-9_-]{0,62}[A-Z0-9])?$/],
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
    const value = paths[page] === name && id ? id.toUpperCase() : (page === 'uploads' ? query.get(name) : null);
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

// 只允许同一页面内的显式编辑覆盖页面。历史不能为新页面补字段。
export function selectContext(page: AgentContext, edited: AgentContext | undefined, history: AgentContext, linked: string[] = []) {
  if (edited) return edited;
  if (!Object.keys(page).length) return history;
  const target = { ...page };
  // 只恢复此页面、此线程上次明确提交过的关联字段，不从其他历史对象推断。
  for (const key of ['job_id', 'task_id', 'candidate_code'] as const) {
    if (!target[key] && linked.includes(key) && history[key]) target[key] = history[key];
  }
  return target;
}

// 独立选择业务对象时按身份切换。输入过程使用下方的草稿函数，不以半个编号作为基线。
export function editContext(old: AgentContext, key: keyof AgentContext, value: string, mode: 'select' | 'field' = 'select') {
  const identity = key === 'job_id' || key === 'task_id' || key === 'candidate_code';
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
  const switching = (['job_id', 'task_id'] as const).some(k =>
    k !== key && base[k] && draft[k] !== undefined && draft[k] !== base[k]);
  if (value === (switching ? '' : String(base[key] ?? ''))) delete next[key];
  else next[key] = value;
  return next;
}

export function resolveDraft(base: AgentContext, draft: ContextDraft): AgentContext {
  // 已有岗位或任务被替换时，旧的关联关系失效，只带入本次明确填写的字段。
  const root = (['job_id', 'task_id'] as const).find(key => base[key] && draft[key] !== undefined && draft[key] !== base[key]);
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
  const prefixes = { job_id: 'JOB', task_id: 'TASK', candidate_code: 'CAND', batch_code: 'BATCH' } as const;
  for (const key of Object.keys(prefixes) as (keyof typeof prefixes)[]) {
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

export function matchesCard(card: PendingConfirmation, context: AgentContext) {
  const a = card.arguments;
  return card.action === 'start_screening' && !!a && typeof a.job_code === 'string' && /^JOB-[\w-]+$/.test(a.job_code)
    && typeof a.batch_code === 'string' && /^BATCH-[\w-]+$/.test(a.batch_code)
    && Number.isInteger(a.job_version_no) && Number(a.job_version_no) > 0
    && typeof a.weight_profile_id === 'string' && !!a.weight_profile_id
    && typeof a.idempotency_key === 'string' && !!a.idempotency_key
    && (!context.job_id || context.job_id === a.job_code)
    && (!context.batch_code || context.batch_code === a.batch_code)
    && (!context.job_version_no || context.job_version_no === a.job_version_no)
    && (!context.weight_profile_id || context.weight_profile_id === a.weight_profile_id);
}

export function confirmationAction(card: PendingConfirmation, status?: AgentConfirmationHistoryItem['status'], now = Date.now()) {
  if (status === 'used' || !matchesCard(card, {})) return null;
  return status === 'expired' || !card.confirmation_token || !(deadlineOf(card.expires_at) > now) ? 'renew' : 'execute';
}
