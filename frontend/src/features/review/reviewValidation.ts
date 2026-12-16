import type {
  AnomalyType,
  ReviewQueueItem,
  ReviewTarget,
  ReviewDetail,
  ReviewComment,
  InterviewQuestion,
  HumanDisposition,
  ReviewPageData,
} from '../../api/types';

export const anomalies: Record<AnomalyType, string> = {
  parse_failed: '解析失败',
  missing_field: '字段缺失',
  hard_condition_unknown: '硬性条件待确认',
  evidence_conflict: '证据冲突',
  llm_schema_failed: 'LLM Schema 校验失败',
  unsupported_file: '不支持文件',
  manual_override_review: '人工覆盖待复核',
};
export const priorities = { high: '高', medium: '中', low: '低' };
export const states = { open: '待处理', in_review: '复核中', resolved: '已解决' };
export const dispositions: Record<HumanDisposition, string> = {
  unreviewed: '未处理',
  shortlisted: '已入围',
  on_hold: '待定',
  rejected_by_human: '人工不匹配',
};
export const kinds = { project: '项目深挖题', skill: '技能验证题', scenario: '场景题' };
export const drafts = { draft: '草稿', approved: '已通过', returned: '已退回' };
export const options = (labels: Record<string, string>) =>
  Object.entries(labels).map(([value, label]) => ({ value, label }));
export const pending = '复核/面试后端接口尚未接入';
export const invalid = '返回数据无法核实，请核对最新记录，避免重复提交。';
export const mismatch = '对象不一致，请重新选择任务、候选人和筛选结果。';
// 弹窗动画结束前按钮仍可能收到事件。确认资格单次消费，取消立即失效。
export function confirmationGate() {
  let armed = false;
  return {
    arm() {
      armed = true;
    },
    cancel() {
      armed = false;
    },
    consume() {
      const allowed = armed;
      armed = false;
      return allowed;
    },
  };
}
export const validCode = (v: unknown): v is string =>
  typeof v === 'string' && /^[A-Za-z0-9_-][A-Za-z0-9_.:-]{0,127}$/.test(v) && !/1[3-9]\d{9}/.test(v);
export const safeText = (s: unknown): s is string =>
  typeof s === 'string' &&
  !!s.trim() &&
  !/姓名|名字|性别|先生|女士|性取向|几岁|多大年纪|生子|怀胎|户口|老家|家庭情况|政治面貌|通讯|个人信息|简历原文|\b(?:token|bearer|password)\b|年龄|岁数|\d+\s*岁|出生|籍贯|婚|生育|怀孕|孩子|照片|住址|地址|联系|电话|手机|邮箱|微信|身份证|民族|户籍|@|(?:\d[\s-]*){7}|\b(?:gender|age|name|phone|marital|email|sex|address|photo)\b/i.test(
    s,
  );
export const matches = (t: ReviewTarget, r: ReviewDetail['result']) =>
  [t.task_code, t.candidate_code, t.result_id].every(validCode) &&
  r?.task_id === t.task_code &&
  r.candidate_code === t.candidate_code &&
  r.result_id === t.result_id;
export function safeEvidence(e: ReviewDetail['result']['evidence'][number]) {
  return (
    typeof e.field_path === 'string' &&
    !!e.field_path.trim() &&
    !/(?:sensitive|phone|email|address|gender|birth|contact|full_?name|real_?name|photo|marital|姓名|年龄|性别|电话|地址|婚育|邮箱|籍贯|联系方式|照片|(?:^|[._])age\b|^(?:resume\.)?name$)/i.test(
      e.field_path,
    ) &&
    safeText(e.quote)
  );
}
export function checkDetail(t: ReviewTarget, d: ReviewDetail) {
  const r = d?.result;
  if (!matches(t, r)) throw Error(mismatch);
  if (
    !Array.isArray(r.hard_conditions) ||
    !Array.isArray(r.evidence) ||
    !Array.isArray(d.resume?.missing_fields) ||
    typeof r.human_disposition !== 'string' ||
    !Object.hasOwn(dispositions, r.human_disposition) ||
    !['eligible', 'review_required', 'rejected'].includes(r.eligibility) ||
    !r.hard_conditions.every(
      (h) =>
        validCode(h?.rule_id) &&
        Array.isArray(h.evidence_ids) &&
        h.evidence_ids.every(validCode) &&
        ['pass', 'fail', 'unknown'].includes(h.result),
    ) ||
    !r.evidence.every((e) => validCode(e?.evidence_id)) ||
    new Set(r.hard_conditions.map((h) => h.rule_id)).size !== r.hard_conditions.length ||
    new Set(r.evidence.map((e) => e.evidence_id)).size !== r.evidence.length
  )
    throw Error(invalid);
  return d;
}
export function checkPage<T>(p: ReviewPageData<T>, page: number, verify: (item: T) => boolean) {
  if (
    !Array.isArray(p?.items) ||
    !Number.isInteger(p.total) ||
    p.total < p.items.length ||
    p.page !== page ||
    !Number.isInteger(p.page_size) ||
    p.page_size < 1 ||
    !p.items.every(verify)
  )
    throw Error(invalid);
  return p;
}
export function validRow(x: ReviewQueueItem) {
  return (
    !!x &&
    [x.review_item_id, x.job_code, x.task_code, x.candidate_code].every(validCode) &&
    typeof x.anomaly_type === 'string' &&
    typeof x.priority === 'string' &&
    typeof x.status === 'string' &&
    Object.hasOwn(anomalies, x.anomaly_type) &&
    Object.hasOwn(priorities, x.priority) &&
    Object.hasOwn(states, x.status)
  );
}
export function mayResolve(r: ReviewDetail['result'], id: string, choice: string) {
  return (
    validCode(id) &&
    r.hard_conditions.some((h) => h.rule_id === id && h.result === 'unknown') &&
    ['pass', 'fail'].includes(choice)
  );
}
export function groupQuestions(list: InterviewQuestion[], kind: string) {
  return list.filter((q) => q.question_type === kind);
}
// 暂兼容单题、数组及 items 包装。仅接纳属于当前结果、证据可追溯的完整响应。
export function readQuestions(
  data: unknown,
  result: string,
  ids: string[],
  count: 1 | 6,
): InterviewQuestion[] {
  const value = data && typeof data === 'object' && 'items' in data ? data.items : data;
  const rows: InterviewQuestion[] = Array.isArray(value) ? value : [value];
  if (
    rows.length !== count ||
    !rows.every(
      (q) =>
        validCode(q?.question_id) &&
        q.result_id === result &&
        typeof q.question_type === 'string' &&
        typeof q.draft_status === 'string' &&
        Object.hasOwn(kinds, q.question_type) &&
        Object.hasOwn(drafts, q.draft_status) &&
        safeText(q.question) &&
        Array.isArray(q.assessment_points) &&
        q.assessment_points.every(safeText) &&
        Array.isArray(q.jd_requirement_ids) &&
        q.jd_requirement_ids.every(validCode) &&
        Array.isArray(q.evidence_ids) &&
        q.evidence_ids.length > 0 &&
        q.evidence_ids.every((id) => ids.includes(id)) &&
        (q.answer_guidance == null || safeText(q.answer_guidance)),
    ) ||
    new Set(rows.map((q) => q.question_id)).size !== count
  )
    throw Error(invalid);
  return rows;
}
export function readComment(
  data: unknown,
  result: string,
  ids: string[],
  status: ReviewComment['status'],
  id?: string,
) {
  const c = data as ReviewComment;
  if (
    !validCode(c?.comment_id) ||
    (id && c.comment_id !== id) ||
    c.result_id !== result ||
    c.status !== status ||
    !safeText(c.draft_text) ||
    !Array.isArray(c.evidence_ids) ||
    !c.evidence_ids.length ||
    !c.evidence_ids.every((e) => ids.includes(e))
  )
    throw Error(invalid);
  return c;
}
export function failure(error: unknown, area: 'detail' | 'audit' | 'tasks' | 'special' = 'special') {
  const res = (error as { response?: { status: number; data?: { detail?: unknown } } })?.response;
  switch (res?.status) {
    case 401:
      return '登录已失效，请重新登录';
    case 403:
      return '当前账号无权执行此操作';
    case 404:
      if (area === 'audit') return '暂无审计记录';
      if (
        area === 'detail' ||
        area === 'tasks' ||
        /不存在|(?:result|comment|question|candidate|task|record|resource).*not found/i.test(
          String(res.data?.detail),
        )
      )
        return '任务、候选人或业务记录不存在，请重新选择。';
      return pending;
    case 409:
      return area === 'detail' ? '简历尚未解析完成，请稍后重试。' : '状态冲突，请核对最新数据后再操作。';
    case 422:
      return '字段校验失败，请检查编号、内容和必填项。';
    default:
      return error instanceof Error && [invalid, mismatch].includes(error.message)
        ? error.message
        : '请求失败，请检查网络并核对最新数据。';
  }
}
