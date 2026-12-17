import test from 'node:test';
import assert from 'node:assert/strict';
import { matchesCard, confirmationAction, confirmationParams } from './context.ts';
import { visibleConfirmation } from './thread.ts';
import { redact } from './privacy.ts';

test('已用标记优先于过时历史，隐藏后即使刷新也不恢复原卡', () => {
  const keys = new Map([['u.used', 'CONF-1']]);
  const store = { getItem: k => keys.get(k) };
  const stale = { confirmation_id: 'CONF-1', status: 'pending' };
  assert.equal(visibleConfirmation(store, 'u', stale).status, 'used');
  keys.set('u.hidden', 'CONF-1');
  assert.equal(visibleConfirmation(store, 'u', stale), null);
  assert.equal(visibleConfirmation(store, 'u', { ...stale, confirmation_id: 'CONF-2' }).status, 'pending');
});

const card = {
  action: 'start_screening', confirmation_token: 'CONF-fiction',
  arguments: { job_code: 'JOB-A', batch_code: 'BATCH-A', job_version_no: 1, weight_profile_id: 'weights-v1', idempotency_key: 'fictional' },
  expires_at: '2030-01-01T00:00:00Z',
};

test('过期、已使用、刷新无令牌和失效时间均不直接执行', () => {
  const deadline = Date.parse(card.expires_at);
  assert.equal(confirmationAction(card, 'pending', deadline - 1), 'execute');
  assert.equal(confirmationAction(card, 'pending', deadline), 'renew');
  assert.equal(confirmationAction(card, 'expired', 0), 'renew');
  assert.equal(confirmationAction(card, 'used', 0), null);
  assert.equal(confirmationAction({ ...card, confirmation_token: null }, 'pending', 0), 'renew');
  assert.equal(confirmationAction({ ...card, expires_at: null }, 'pending', 0), 'renew');
});

test('动作、岗位、批次、版本、权重和规范参数必须匹配', () => {
  assert.ok(matchesCard(card, { job_id: 'JOB-A' }));
  for (const other of [{ job_id: 'JOB-B' }, { batch_code: 'BATCH-B' }, { job_version_no: 2 }, { weight_profile_id: 'v2' }]) {
    assert.equal(matchesCard(card, other), false);
  }
  assert.equal(confirmationAction({ ...card, arguments: {} }, 'pending', 0), null);
  assert.equal(confirmationAction({ ...card, action: 'manual_reorder' }, 'pending', 0), null);
});

test('展示层处理不修改原始确认令牌或规范参数', () => {
  const copy = structuredClone(card);
  for (const item of Object.values(card.arguments)) redact(item);
  assert.equal(redact(card.confirmation_token), '[已隐藏]');
  assert.deepEqual(card, copy);
});

const resolveCard = {
  action: 'resolve_unknown', confirmation_token: 'CONF-resolve',
  arguments: {
    result_id: 'RESULT-12', task_id: 'TASK-A', candidate_code: 'CAND-A',
    rule_id: 'edu-001', decision: 'pass', reason: '已人工核验学历证书',
  },
  expires_at: '2030-01-01T00:00:00Z',
};
const interviewCard = {
  action: 'generate_interview_questions', confirmation_token: 'CONF-questions',
  arguments: {
    result_id: 'RESULT-12', task_id: 'TASK-A', candidate_code: 'CAND-A',
    mode: 'generate_all', count: 6,
  },
  expires_at: '2030-01-01T00:00:00Z',
};
const commentCard = {
  action: 'generate_comment_draft', confirmation_token: 'CONF-comment',
  arguments: {
    result_id: 'RESULT-12', task_id: 'TASK-A', candidate_code: 'CAND-A',
    draft_text: '项目经历与岗位要求匹配', evidence_ids: ['EVID-1', 'EVID-2'],
  },
  expires_at: '2030-01-01T00:00:00Z',
};

test('四种已接入的写动作卡片均可确认，未接入动作仍不可执行', () => {
  assert.ok(matchesCard(card, {}));
  assert.ok(matchesCard(resolveCard, { task_id: 'TASK-A', candidate_code: 'CAND-A' }));
  assert.ok(matchesCard(interviewCard, { task_id: 'TASK-A', candidate_code: 'CAND-A' }));
  assert.ok(matchesCard(commentCard, { task_id: 'TASK-A', candidate_code: 'CAND-A' }));
  assert.equal(confirmationAction(resolveCard, 'pending', 0), 'execute');
  assert.equal(confirmationAction(interviewCard, 'pending', 0), 'execute');
  assert.equal(confirmationAction(commentCard, 'pending', 0), 'execute');
  assert.equal(confirmationAction({ ...commentCard, action: 'manual_reorder' }, 'pending', 0), null);
});

test('新动作缺少必要参数、证据非法或与上下文冲突时拒绝执行', () => {
  assert.equal(matchesCard({ ...resolveCard, arguments: { ...resolveCard.arguments, decision: 'maybe' } }, {}), false);
  assert.equal(matchesCard({ ...resolveCard, arguments: { ...resolveCard.arguments, rule_id: '' } }, {}), false);
  assert.equal(matchesCard({ ...resolveCard, arguments: { ...resolveCard.arguments, reason: 'x'.repeat(1001) } }, {}), false);
  assert.equal(matchesCard(interviewCard, { task_id: 'TASK-B' }), false);
  assert.equal(matchesCard({ ...interviewCard, arguments: { ...interviewCard.arguments, count: 11 } }, {}), false);
  assert.equal(matchesCard({ ...interviewCard, arguments: { ...interviewCard.arguments, mode: 'generate_one' } }, {}), false);
  assert.equal(matchesCard({ ...commentCard, arguments: { ...commentCard.arguments, evidence_ids: [] } }, {}), false);
  assert.equal(matchesCard({ ...commentCard, arguments: { ...commentCard.arguments, evidence_ids: ['BAD-1'] } }, {}), false);
  assert.equal(matchesCard(commentCard, { candidate_code: 'CAND-B' }), false);
});

test('确认卡片参数摘要只展示业务参数，不泄露确认令牌', () => {
  assert.deepEqual(confirmationParams(card), ['JOB-A', 'v1', 'BATCH-A', 'weights-v1']);
  assert.deepEqual(confirmationParams(resolveCard), ['RESULT-12', 'CAND-A', '规则 edu-001', '满足', '原因：已人工核验学历证书']);
  assert.deepEqual(confirmationParams(interviewCard), ['RESULT-12', 'CAND-A', '6 道面试题草稿']);
  assert.deepEqual(confirmationParams(commentCard), ['RESULT-12', 'CAND-A', '2 条证据', '草稿：项目经历与岗位要求匹配']);
  assert.equal(confirmationParams(commentCard).join(' ').includes('CONF-'), false);
});

test('显式 RESULT 上下文优先于旧候选人和旧任务，不隐藏正确确认卡', () => {
  assert.ok(matchesCard(resolveCard, { result_id: 'RESULT-12', candidate_code: 'CAND-STALE' }));
  assert.ok(matchesCard(interviewCard, { result_id: 'RESULT-12', task_id: 'TASK-STALE' }));
  assert.equal(matchesCard(resolveCard, { result_id: 'RESULT-99', candidate_code: 'CAND-A' }), false);
  assert.equal(matchesCard(resolveCard, { candidate_code: 'CAND-B' }), false);
});
