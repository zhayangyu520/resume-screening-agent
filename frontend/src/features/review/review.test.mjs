import test from 'node:test';
import assert from 'node:assert/strict';
import {
  confirmationGate,
  anomalies,
  validRow,
  checkDetail,
  checkPage,
  groupQuestions,
  readQuestions,
  readComment,
  readStoredQuestions,
  readStoredComment,
  safeText,
  safeEvidence,
  mayResolve,
  validCode,
  failure,
  pending,
  normaliseCorrectionField,
  correctionOptions,
  resumeVersionNo,
  correctionCurrentValue,
} from './reviewValidation.ts';
import {
  unknownPayload,
  dispositionPayload,
  generation,
  commentPayload,
  correctionPayload,
  noteActionPayload,
  requestReviewActionPayload,
} from './reviewPayload.ts';

test('取消立即撤销确认，双击只允许一次提交，新对象不会继承确认', () => {
  const gate = confirmationGate();
  assert.equal(gate.consume(), false);
  gate.arm();
  gate.cancel();
  assert.equal(gate.consume(), false);
  gate.arm();
  assert.equal(confirmationGate().consume(), false);
  assert.equal(gate.consume(), true);
  assert.equal(gate.consume(), false);
});
const t = { task_code: 'T-1', candidate_code: 'C-1', result_id: 'R-1' };
const rule = { rule_id: 'RULE', result: 'unknown', evidence_ids: ['E1'] };
const result = {
  ...t,
  task_id: t.task_code,
  hard_conditions: [rule],
  evidence: [{ evidence_id: 'E1' }],
  eligibility: 'eligible',
  human_disposition: 'unreviewed',
};
const detail = { result, resume: { missing_fields: [] } };
const q = {
  question_id: 'Q1',
  question_type: 'project',
  result_id: 'R-1',
  question: '说明你的职责',
  assessment_points: ['分工'],
  jd_requirement_ids: ['RULE'],
  evidence_ids: ['E1'],
  answer_guidance: null,
  draft_status: 'draft',
};
const comment = {
  comment_id: 'M1',
  result_id: 'R-1',
  draft_text: '已核实',
  evidence_ids: ['E1'],
  status: 'draft',
};

test('队列只接受约定的七类异常、状态及优先级', () => {
  const item = {
    ...t,
    job_code: 'J1',
    review_item_id: 'A1',
    anomaly_type: 'parse_failed',
    priority: 'high',
    status: 'open',
  };
  assert.equal(Object.keys(anomalies).length, 7);
  for (const anomaly_type of Object.keys(anomalies))
    for (const priority of ['high', 'medium', 'low'])
      for (const status of ['open', 'in_review', 'resolved'])
        assert.ok(validRow({ ...item, anomaly_type, priority, status }));
  for (const change of [{ priority: 'urgent' }, { status: 'closed' }, { anomaly_type: 'toString' }])
    assert.ok(!validRow({ ...item, ...change }));
});
test('当前页与总数分别保留，空页合法，错误页码拒绝', () => {
  const page = { items: [], total: 30, page: 2, page_size: 20 };
  assert.equal(checkPage(page, 2, validRow).total, 30);
  assert.throws(() => checkPage(page, 1, validRow));
});
test('任务、候选人、结果任一不符均禁止核验', () => {
  assert.equal(checkDetail(t, detail), detail);
  for (const key of Object.keys(t)) assert.throws(() => checkDetail({ ...t, [key]: 'other' }, detail));
  for (const value of ['', ' ', '..', 'T/1', 'A?b', 'A#b']) assert.ok(!validCode(value));
});
test('只有真实且唯一的未决规则可以确认，无法判断不提交', () => {
  for (const choice of ['pass', 'fail']) assert.ok(mayResolve(result, 'RULE', choice));
  assert.ok(!mayResolve(result, 'RULE', 'unknown'));
  assert.ok(!mayResolve(result, 'other', 'fail'));
  assert.ok(!mayResolve({ ...result, hard_conditions: [{ ...rule, result: 'pass' }] }, 'RULE', 'fail'));
  assert.throws(() => checkDetail(t, { ...detail, result: { ...result, hard_conditions: [rule, rule] } }));
});
test('拒绝空白原因、敏感文字及敏感来源字段', () => {
  for (const text of [
    '',
    '   ',
    '\n',
    '年龄是多少',
    '性别',
    '婚育计划',
    '联系方式',
    'a@example.invalid',
    '姓名',
    '出生年月',
  ])
    assert.ok(!safeText(text));
  assert.ok(!safeEvidence({ field_path: 'resume.phone', quote: '不可公开' }));
  assert.ok(safeEvidence({ field_path: 'skills', quote: '接口设计' }));
});
test('条件与处置请求独立，保留去空白后的原因', () => {
  assert.deepEqual(unknownPayload('RULE', 'pass', ' 已核实 '), {
    rule_id: 'RULE',
    decision: 'pass',
    reason: '已核实',
  });
  for (const disposition of ['unreviewed', 'shortlisted', 'on_hold', 'rejected_by_human'])
    assert.deepEqual(dispositionPayload(disposition, ' 依据 '), { disposition, reason: '依据' });
});
test('面试请求只提交约定字段', () => {
  assert.deepEqual(generation('R-1'), { result_id: 'R-1', mode: 'generate_all', count: 6 });
  assert.deepEqual(generation('R-1', 'Q1'), {
    result_id: 'R-1',
    mode: 'regenerate_one',
    replace_question_id: 'Q1',
  });
  assert.deepEqual(commentPayload('R-1', ' 已核实 ', ['E1', 'E1']), {
    result_id: 'R-1',
    draft_text: '已核实',
    evidence_ids: ['E1'],
  });
});
test('六题按真实题型分组，不补写缺题或接受重复题号', () => {
  const kinds = ['project', 'skill', 'scenario'];
  const items = Array.from({ length: 6 }, (_, i) => ({
    ...q,
    question_id: 'Q' + i,
    question_type: kinds[i % 3],
  }));
  for (const type of kinds)
    assert.equal(groupQuestions(readQuestions({ items }, 'R-1', ['E1'], 6), type).length, 2);
  for (const data of [items.slice(1), Array(6).fill(q), null, {}])
    assert.throws(() => readQuestions(data, 'R-1', ['E1'], 6));
});
test('拒绝错绑、无证据、敏感内容、未知题型或非法草稿状态', () => {
  for (const change of [
    { result_id: 'R-2' },
    { question_type: 'other' },
    { evidence_ids: [] },
    { evidence_ids: ['bad'] },
    { question: '年龄' },
    { draft_status: 'sent' },
  ])
    assert.throws(() => readQuestions({ ...q, ...change }, 'R-1', ['E1'], 1));
  for (const draft_status of ['draft', 'returned', 'approved'])
    assert.equal(readQuestions({ ...q, draft_status }, 'R-1', ['E1'], 1)[0].draft_status, draft_status);
});
test('审核响应必须与评语编号、证据、目标结果和请求状态一致', () => {
  for (const status of ['approved', 'returned'])
    assert.equal(readComment({ ...comment, status }, 'R-1', ['E1'], status, 'M1').status, status);
  for (const change of [
    { comment_id: 'other' },
    { result_id: 'R-2' },
    { status: 'approved' },
    { evidence_ids: ['E2'] },
  ])
    assert.throws(() => readComment({ ...comment, ...change }, 'R-1', ['E1'], 'draft', 'M1'));
});
test('404 区分业务对象、审计空状态和专用接口未接入', () => {
  const e = { response: { status: 404, data: { detail: 'Not Found' } } };
  assert.equal(failure(e), pending);
  assert.equal(failure(e, 'audit'), '暂无审计记录');
  assert.match(failure(e, 'detail'), /不存在/);
  assert.match(failure({ response: { status: 404, data: { detail: 'Result not found' } } }), /不存在/);
});
test('错误提示不泄露服务端详情', () => {
  for (const [status, pattern] of [
    [401, /登录/],
    [403, /当前账号无权执行此操作/],
    [409, /冲突/],
    [422, /字段/],
    [500, /请求失败/],
  ]) {
    const msg = failure({ response: { status, data: { detail: 'private' } } });
    assert.match(msg, pattern);
    assert.doesNotMatch(msg, /private/);
  }
});


test('已保存草稿恢复：空列表合法，错绑、非法证据和非法状态拒绝', () => {
  assert.deepEqual(readStoredQuestions([], 'R-1', ['E1']), []);
  assert.equal(readStoredQuestions([q], 'R-1', ['E1']).length, 1);
  for (const change of [
    { result_id: 'R-2' },
    { question_type: 'other' },
    { evidence_ids: ['bad'] },
    { question: '年龄' },
    { draft_status: 'sent' },
  ])
    assert.throws(() => readStoredQuestions([{ ...q, ...change }], 'R-1', ['E1']));

  assert.equal(readStoredComment(null, 'R-1', ['E1']), undefined);
  assert.equal(readStoredComment(comment, 'R-1', ['E1'])?.comment_id, 'M1');
  for (const change of [
    { result_id: 'R-2' },
    { evidence_ids: ['E2'] },
    { status: 'sent' },
  ])
    assert.throws(() => readStoredComment({ ...comment, ...change }, 'R-1', ['E1']));
});

test('字段补录：白名单规范化、版本读取、当前值与列表拆分', () => {
  assert.equal(normaliseCorrectionField('employment.start_date'), 'experiences.start_date');
  assert.equal(normaliseCorrectionField('resume.education.degree'), 'education.degree');
  assert.equal(normaliseCorrectionField('name'), null);
  assert.equal(normaliseCorrectionField('phone'), null);

  const options = correctionOptions(['education.degree', 'employment.start_date', 'unknown.field']);
  assert.ok(options.some((item) => item.value === 'education.degree'));
  assert.ok(options.some((item) => item.value === 'experiences.start_date'));
  assert.ok(options.some((item) => item.value === 'skills'));
  assert.ok(!options.some((item) => item.value === 'unknown.field'));

  const resume = {
    resume_version_id: 'CAND-FILE-1:v2',
    preferred_city: '上海',
    job_intent: 'Java 后端开发',
    education: [{ school: '测试大学', degree: '本科', major: '计算机' }],
    experiences: [{ start_date: '2021-07' }],
    projects: [],
    skills: [{ name: 'Java', context: '课程项目' }, { name: 'MySQL' }],
    certificates: [{ name: 'PMP' }],
    parse_status: 'partial',
    missing_fields: ['education.degree'],
  };
  assert.equal(resumeVersionNo(resume), 2);
  assert.equal(resumeVersionNo({ ...resume, resume_version_id: 'bad' }), null);
  assert.equal(correctionCurrentValue(resume, 'preferred_city'), '上海');
  assert.equal(correctionCurrentValue(resume, 'education.degree'), '本科');
  assert.equal(correctionCurrentValue(resume, 'experiences.start_date'), '2021-07');
  assert.equal(correctionCurrentValue(resume, 'skills'), 'Java、MySQL');
  assert.equal(correctionCurrentValue(resume, 'skills.name'), 'Java');
  assert.equal(correctionCurrentValue(resume, 'certificates.name'), 'PMP');

  const certificatePayload = correctionPayload(
    'certificates',
    'PMP、系统架构设计师，PMP',
    '补录证书',
    2,
  );
  assert.deepEqual(certificatePayload, {
    field_path: 'certificates',
    new_value: ['PMP', '系统架构设计师'],
    reason: '补录证书',
    expected_version_no: 2,
  });
  assert.deepEqual(correctionPayload('preferred_city', ' 上海 ', '核验城市', 1), {
    field_path: 'preferred_city',
    new_value: '上海',
    reason: '核验城市',
    expected_version_no: 1,
  });
  assert.deepEqual(noteActionPayload('RESULT-1', ' 已核对原件 ', ' 补充依据 '), {
    result_id: 'RESULT-1',
    action_type: 'note',
    old_value: {},
    new_value: { note: '已核对原件' },
    reason: '补充依据',
  });
  assert.deepEqual(requestReviewActionPayload('RESULT-1', 'education.degree', '请协助核实'), {
    result_id: 'RESULT-1',
    action_type: 'request_review',
    old_value: {},
    new_value: { field_path: 'education.degree' },
    reason: '请协助核实',
  });
});
