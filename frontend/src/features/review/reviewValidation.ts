import type {
  AnomalyType,
  ReviewQueueItem,
  ReviewTarget,
  ReviewDetail,
  ReviewComment,
  InterviewQuestion,
  HumanDisposition,
  ReviewPageData,
  ResumeItem,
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
// 只规范化检测副本。题目、评语、操作原因和证据摘录共用同一条个人信息边界。
const personalPatterns = [
  // 姓名和性别。项目名称、技能名称允许出现在正常讨论中。
  /姓名|姓氏|贵姓|全名|真名|真实名字|(?:^|[,;])本名|姓什么|个人称谓|(?:怎么|如何)称呼|(?:你|您|本人|候选人|应聘者)(?:的)?(?:名字|本名|称谓|称呼|叫什么|叫啥)|(?:^|[,;])名字(?:[:?]|$)|先生|女士/,
  /性别|性取向|[男女](?:生|性|还是[男女]|是[男女]|或[男女])|(?:^|[\s,;、:])[男女](?:$|[\s,;、:])|(?:你|您)是[男女](?:的|吗)/,
  // 只在个人语境匹配“多大”和“来自哪”，避免拦截项目规模、数据来源等问题。
  /年龄|岁数|几岁|多大年[龄纪]|(?:你|您|今年|本人|候选人)(?:今年|现在|已经)?多大(?:了|啊|呢|[?。!]|$)|\d+岁|出生|生日|(?:哪|几|\d{2})年(?:生(?:的|人|于|[?。!]|$)|出世)/,
  /籍贯|祖籍|户籍|户口|家乡|故乡|老家|民族|政治面貌|居住地|现居地|来自哪[个座]?(?:省|市|城市|国家|地区)|(?:哪[里儿]|哪[个座]?(?:省|市|城市|地方))人|(?:你|您|本人|候选人)(?:是)?(?:家在|住在|住|家住)哪|(?:你|您)是哪[个座]?(?:省|市|城市|地方)(?:的|人|[?。!]|$)/,
  // 只排除紧随来源询问的组织名词，继续检查同句中的其他个人信息。
  /(?:(?:你|您|本人|候选人)(?:是)?(?:来自|从)|(?:^|[,;?。!])来自)哪(?!\s*[个家支所]?(?:研发|技术|业务|开发|产品)?(?:团队|部门|组织|公司|企业|项目组|小组|单位))/,
  /婚|(?:已|未)育|生育|怀孕|怀胎|备孕|生子|孩子|小孩|家庭(?:情况|计划|成员)|个人信息|简历原文/,
  /证件照|个人照|近照|(?:个人|本人|你|您|候选人)(?:的)?(?:照片|相片|肖像|头像)|(?:提供|上传|发来|提交|发送)(?:一张|一份)?(?:照片|相片|个人图像|本人图像)/,
  /照片(?!去噪|处理|识别|分类|分割|压缩|增强|进行图像处理)/,
  // 保留模块间联系、网络地址和进程间通讯。
  /联系(?:方式|人|信息|号码|电话|地址|邮箱|你|您|本人)|(?:如何|怎么|怎样)联系(?:到|上|[?。!]|$)|住址|(?:本人|家庭|居住|通讯|通信|收件|邮寄|详细|个人|现居|常住)(?:的)?地址/,
  /手机号|电话号码|邮箱|微信号|身份证|(?:你的?|您的?|留(?:个|下)?|提供|填写)(?:手机|电话|微信|地址(?!\s*空间))|(?:手机|电话|微信)(?::|是多少)|(?:^|[,;])地址:|地址是多少|^(?:手机|电话|微信|地址|联系)$/,
  /\b(?:gender|age|marital|sex|photo|hometown|birth(?:day|place)?|pregnan(?:t|cy)|surname|married|phone|email|token|bearer|password)\b/i,
  /how\s+old\s+are\s+you|(?:your|full|real|first|last)\s+name|(?:home|residential|your)\s+address(?!\s+space\b)|where\s+are\s+you\s+from/i,
];

export function safeText(s: unknown): s is string {
  if (typeof s !== 'string') return false;
  const text = s.normalize('NFKC').replace(/\p{Cf}/gu, '').trim();
  if (!text || /[\w.+-]@[\w-]|@\s*[\w-]+\s*\./.test(text)) return false;
  // 保留分词用于英文匹配。数字另行合并，覆盖点、空格、括号和短横线分隔的号码。
  const compact = text.replace(/\s/g, '');
  // IPv4 的四段数字不能拼成手机号；仍检查常见的 3-4-4 号码和带区号的电话。
  const digits = text
    .replace(/(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])/g, (ip) =>
      ip.split('.').every((part) => Number(part) <= 255 && String(Number(part)) === part) ? ' ' : ip,
    )
    .replace(/[\s.。·()‐‑–—_-]/g, '');
  // 斜杠也用于日期和版本，仅对含斜杠的检测副本额外检查完整手机号。
  const mobile = digits.replace(/[\/\\]/g, '');
  if (mobile !== digits && /(?:^|\D)(?:86)?1[3-9]\d{9}(?!\d)/.test(mobile)) return false;
  if (/1[3-9]\d{9}|\d{15}|0\d{9,11}/.test(digits) || /\d{7,}/.test(compact)) return false;
  return !personalPatterns.some((pattern) => pattern.test(text) || pattern.test(compact));
}

const unsafeContent = '返回内容可能包含敏感信息，已拦截。';
function safeReturnedText(value: unknown) {
  if (typeof value !== 'string' || !value.trim()) return false;
  if (!safeText(value)) throw Error(unsafeContent);
  return true;
}

export const matches = (t: ReviewTarget, r: ReviewDetail['result']) =>
  [t.task_code, t.candidate_code, t.result_id].every(validCode) &&
  r?.task_id === t.task_code &&
  r.candidate_code === t.candidate_code &&
  r.result_id === t.result_id;
// WP-03 的证据通常指向集合项（如 skills[0]），筛选结果也可能细化到业务字段。
// 按 ResumeParsed 的字段归属放行，未知层级不回显。name 只属于以下三类业务项。
const evidenceFields = new Map([
  ['education', ['school', 'degree', 'major', 'start_date', 'end_date', 'graduation_year']],
  ['experiences', ['company', 'title', 'employment_type', 'start_date', 'end_date', 'responsibilities', 'achievements']],
  ['projects', ['name', 'role', 'start_date', 'end_date', 'tech_stack', 'responsibilities', 'achievements']],
  ['skills', ['name', 'context']],
  ['certificates', ['name', 'issuer', 'issued_at']],
]);
export function safeEvidence(e: ReviewDetail['result']['evidence'][number]) {
  if (typeof e.field_path !== 'string') return false;
  const path = e.field_path.trim().replace(/^resume\./, '');
  if (path === 'job_intent' || path === 'preferred_city') return safeText(e.quote);
  const match = /^([a-z_]+)(?:\[\d+\])?(?:\.([a-z_]+)(?:\[\d+\])?)?$/.exec(path);
  if (!match) return false;
  const fields = evidenceFields.get(match[1]);
  return !!fields && (!match[2] || fields.includes(match[2])) && safeText(e.quote);
}
const correctionLabels: Record<string, string> = {
  preferred_city: '意向城市',
  job_intent: '求职意向',
  'education.school': '教育学校',
  'education.degree': '学历',
  'education.major': '专业',
  'education.start_date': '教育开始时间',
  'education.end_date': '教育结束时间',
  'experiences.company': '公司',
  'experiences.title': '职位',
  'experiences.employment_type': '工作类型',
  'experiences.start_date': '工作开始时间',
  'experiences.end_date': '工作结束时间',
  'projects.name': '项目名称',
  'projects.role': '项目角色',
  'projects.start_date': '项目开始时间',
  'projects.end_date': '项目结束时间',
  'skills.name': '技能名称',
  'skills.context': '技能场景',
  'certificates.name': '证书名称',
  'certificates.issuer': '发证机构',
  'certificates.issued_at': '发证时间',
  skills: '补充技能（多个用顿号或逗号分隔）',
  certificates: '补充证书（多个用顿号或逗号分隔）',
};
const commonCorrectionFields = [
  'education.degree',
  'experiences.start_date',
  'projects.name',
  'skills',
  'certificates',
  'preferred_city',
  'job_intent',
];

export function normaliseCorrectionField(value: string): string | null {
  const path = value
    .trim()
    .replace(/^resume\./, '')
    .replace(/^employment\./, 'experiences.');
  return Object.prototype.hasOwnProperty.call(correctionLabels, path) ? path : null;
}

export function correctionOptions(missingFields: string[]) {
  const values = [
    ...missingFields.map(normaliseCorrectionField).filter((v): v is string => Boolean(v)),
    ...commonCorrectionFields,
  ];
  return [...new Set(values)].map((value) => ({ value, label: correctionLabels[value] }));
}

export function resumeVersionNo(resume: ReviewDetail['resume']): number | null {
  const match = /:v(\d+)$/.exec(resume.resume_version_id ?? '');
  if (!match) return null;
  const value = Number(match[1]);
  return Number.isInteger(value) && value > 0 ? value : null;
}

export function correctionCurrentValue(resume: ReviewDetail['resume'], path: string): string {
  if (path === 'skills' || path === 'certificates') {
    const items = resume[path] ?? [];
    return items
      .map((item) => (typeof item?.name === 'string' ? item.name : ''))
      .filter(Boolean)
      .join('、');
  }
  const scalar = resume[path as 'preferred_city' | 'job_intent'];
  if (typeof scalar === 'string') return scalar;
  const match = /^(education|experiences|projects|skills|certificates)\.([a-z_]+)$/.exec(path);
  if (!match) return '';
  const collections: Record<string, ResumeItem[] | undefined> = {
    education: resume.education,
    experiences: resume.experiences,
    projects: resume.projects,
    skills: resume.skills,
    certificates: resume.certificates,
  };
  const value = collections[match[1]]?.[0]?.[match[2]];
  if (Array.isArray(value)) return value.join('、');
  return value == null ? '' : String(value);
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
        safeReturnedText(q.question) &&
        Array.isArray(q.assessment_points) &&
        q.assessment_points.every(safeReturnedText) &&
        Array.isArray(q.jd_requirement_ids) &&
        q.jd_requirement_ids.every(validCode) &&
        Array.isArray(q.evidence_ids) &&
        q.evidence_ids.length > 0 &&
        q.evidence_ids.every((id) => ids.includes(id)) &&
        (q.answer_guidance == null || safeReturnedText(q.answer_guidance)),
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
    !safeReturnedText(c.draft_text) ||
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
      return error instanceof Error && [invalid, mismatch, unsafeContent].includes(error.message)
        ? error.message
        : '请求失败，请检查网络并核对最新数据。';
  }
}

/** 校验服务端已保存的面试题草稿；允许 0 条或任意条数，但每条都必须属于当前结果且证据来自当前结果。 */
export function readStoredQuestions(
  data: unknown,
  result: string,
  ids: string[],
): InterviewQuestion[] {
  if (!Array.isArray(data)) throw Error(invalid);
  if (data.length === 0) return [];
  const rows = data as InterviewQuestion[];
  if (
    !rows.every(
      (q) =>
        validCode(q?.question_id) &&
        q.result_id === result &&
        typeof q.question_type === 'string' &&
        Object.hasOwn(kinds, q.question_type) &&
        typeof q.draft_status === 'string' &&
        Object.hasOwn(drafts, q.draft_status) &&
        safeReturnedText(q.question) &&
        Array.isArray(q.assessment_points) &&
        q.assessment_points.every(safeReturnedText) &&
        Array.isArray(q.jd_requirement_ids) &&
        q.jd_requirement_ids.every(validCode) &&
        Array.isArray(q.evidence_ids) &&
        q.evidence_ids.every((id) => ids.includes(id)) &&
        (q.answer_guidance == null || safeReturnedText(q.answer_guidance)),
    ) ||
    new Set(rows.map((q) => q.question_id)).size !== rows.length
  )
    throw Error(invalid);
  return rows;
}

/** 校验服务端已保存的评语草稿；null 表示该结果尚无评语。 */
export function readStoredComment(
  data: unknown,
  result: string,
  ids: string[],
): ReviewComment | undefined {
  if (data == null) return undefined;
  const c = data as ReviewComment;
  if (
    !validCode(c?.comment_id) ||
    c.result_id !== result ||
    !safeReturnedText(c.draft_text) ||
    !Array.isArray(c.evidence_ids) ||
    !c.evidence_ids.every((id) => ids.includes(id)) ||
    !['draft', 'approved', 'returned'].includes(c.status)
  )
    throw Error(invalid);
  return c;
}
