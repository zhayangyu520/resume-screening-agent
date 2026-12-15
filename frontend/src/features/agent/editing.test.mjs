import test from 'node:test';
import assert from 'node:assert/strict';
import { editContext, changeDraft, resolveDraft, validContext, messageContext, sameContext } from './context.ts';

const base = Object.freeze({ task_id: 'TASK-A', job_id: 'JOB-A' });
const candidate = { ...base, candidate_code: 'CAND-B' };

test('未完整的 CAND- 前缀不能被当作已选择的候选人', () => {
  let state = base;
  for (const value of ['C', 'CA', 'CAN', 'CAND', 'CAND-', 'CAND-B']) {
    state = editContext(state, 'candidate_code', value);
    assert.equal(state.task_id, base.task_id);
    assert.equal(state.job_id, base.job_id);
  }
  assert.deepEqual(state, editContext(base, 'candidate_code', 'CAND-B'));
});

// 模拟受控输入框，每个值都是一次 onChange 的完整文本。
function input(base, key, values, draft = {}) {
  for (const value of values) {
    draft = changeDraft(base, draft, key, value);
    const shown = resolveDraft(base, draft);
    assert.equal(String(shown[key] ?? ''), value);
  }
  return draft;
}
const keys = code => Array.from(code, (_, i) => code.slice(0, i + 1));

test('逐字输入和粘贴候选人编号保留岗位、任务，生成相同消息参数', () => {
  const before = structuredClone(base);
  const payloads = [keys('CAND-B'), ['CAND-B']].map(values => {
    const draft = input(base, 'candidate_code', values);
    const target = resolveDraft(base, draft);
    assert.ok(validContext(target));
    return messageContext('查看候选人详情', target);
  });
  assert.deepEqual(payloads, [candidate, candidate]);
  assert.deepEqual(before, base);
});

test('连续输入任务、岗位、批次和候选人，每项保留已填写字段', () => {
  const target = { ...candidate, batch_code: 'BATCH-01' };
  let draft = {};
  for (const [field, code] of Object.entries(target)) draft = input({}, field, keys(code), draft);
  assert.deepEqual(resolveDraft({}, draft), target);
});

test('退格、全选替换、清空重填、纠错不改变候选人所属任务', () => {
  for (const values of [['CAND-', 'CAND-C'], ['CAND-C'], ['', ...keys('CAND-C')], ['CAND-?', 'CAND-', 'CAND-C']]) {
    const draft = input(candidate, 'candidate_code', values);
    assert.deepEqual(resolveDraft(candidate, draft), { ...base, candidate_code: 'CAND-C' });
  }
  assert.deepEqual(resolveDraft(candidate, input(candidate, 'candidate_code', [''])), base);
  assert.deepEqual(input(candidate, 'candidate_code', ['', ...keys('CAND-B')]), {});
});

test('编号残缺或格式错误不能应用，恢复原值不触发切换', () => {
  for (const value of [...keys('CAND-'), 'CAND--', 'CAND-B-', 'CAND-?', '123']) {
    const draft = input(base, 'candidate_code', [value]);
    assert.equal(validContext(resolveDraft(base, draft)), false);
  }
  assert.ok(sameContext(candidate, resolveDraft(candidate, input(candidate, 'task_id', ['TASK-', 'TASK-A']))));
});

test('真正更换任务或岗位隔离旧关联，允许重新指定相同岗位', () => {
  for (const [key, value] of [['task_id','TASK-B'], ['job_id','JOB-B']]) {
    const draft = input(candidate, key, ['', ...keys(value)]);
    assert.deepEqual(resolveDraft(candidate, draft), { [key]: value });
  }
  let changed = input(candidate, 'task_id', keys('TASK-B'));
  changed = input(candidate, 'job_id', keys('JOB-A'), changed);
  assert.deepEqual(resolveDraft(candidate, changed), { task_id: 'TASK-B', job_id: 'JOB-A' });
});

test('两个任务分别查询同一候选人，实际构造的上下文各自带任务编号', () => {
  for (const task_id of ['TASK-A', 'TASK-B']) {
    const page = { task_id };
    const draft = input(page, 'candidate_code', keys('CAND-B'));
    assert.deepEqual(messageContext('查看候选人详情', resolveDraft(page, draft)), { task_id, candidate_code: 'CAND-B' });
  }
});
