// 在 frontend 下执行：node --test src/features/agent/plan.test.mjs（Node 24 原生 TS）
import test from 'node:test';
import assert from 'node:assert/strict';
import { empty, mergeEvent } from './events.ts';
import { mergePlan } from './plan.ts';

const created = {
  plan_id: 'PLAN-ABC123',
  mode: 'plan',
  steps: [
    { step_id: 's1', tool_name: 'get_rankings', depends_on: [], requires_confirmation: false },
    { step_id: 's2', tool_name: 'generate_interview_questions', depends_on: ['s1'], requires_confirmation: true },
  ],
};

test('1. 没有 mode/plan 的旧响应仍可正常渲染，保持原行为', () => {
  const one = mergeEvent(empty, 'agent_message', { message_id: 1, content: '已查询到岗位。' });
  assert.equal(one.latest_plan, null);
  assert.equal(one.mode, undefined);
  assert.equal(one.messages.length, 1);
  assert.equal(mergePlan(null, 'agent_message', { message_id: 1, content: '旧响应' }), null);
  assert.equal(mergePlan(null, 'tool_completed', { invocation_id: 1 }), null);
});

test('2. plan_created 后能显示步骤', () => {
  const state = mergeEvent(empty, 'plan_created', created);
  assert.equal(state.latest_plan.plan_id, 'PLAN-ABC123');
  assert.equal(state.latest_plan.mode, 'plan');
  assert.equal(state.mode, 'plan');
  assert.equal(state.latest_plan.steps.length, 2);
  assert.equal(state.latest_plan.steps[0].step_id, 's1');
  assert.equal(state.latest_plan.steps[0].status, 'pending');
  assert.equal(state.latest_plan.steps[1].tool_name, 'generate_interview_questions');
});

test('3. 步骤 started -> completed 更新状态、耗时、重试与证据', () => {
  let state = mergeEvent(empty, 'plan_created', created);
  state = mergeEvent(state, 'plan_step_started', { plan_id: 'PLAN-ABC123', step_id: 's1', tool_name: 'get_rankings', status: 'running' });
  assert.equal(state.latest_plan.steps[0].status, 'running');
  state = mergeEvent(state, 'plan_step_completed', {
    plan_id: 'PLAN-ABC123', step_id: 's1', tool_name: 'get_rankings', status: 'success',
    duration_ms: 35, retry_count: 0, evidence_ids: ['EVID-1'], message: '已读取任务排名。',
  });
  const step = state.latest_plan.steps[0];
  assert.equal(step.status, 'success');
  assert.equal(step.duration_ms, 35);
  assert.equal(step.retry_count, 0);
  assert.deepEqual(step.evidence_ids, ['EVID-1']);
  assert.equal(step.result_summary, '已读取任务排名。');
});

test('4. 步骤 failed 展示安全错误摘要，不展示堆栈、SQL 或敏感参数', () => {
  let state = mergeEvent(empty, 'plan_created', created);
  state = mergeEvent(state, 'plan_step_failed', {
    plan_id: 'PLAN-ABC123', step_id: 's1', tool_name: 'get_rankings', status: 'failed',
    error_code: 'invalid_arguments', retry_count: 1,
    message: 'Traceback (most recent call last): SELECT * FROM users WHERE api_key=sk-abc123',
    arguments: { password: 'Recruiter@123' },
  });
  const step = state.latest_plan.steps[0];
  assert.equal(step.status, 'failed');
  assert.equal(step.error_code, 'invalid_arguments');
  assert.equal(step.retry_count, 1);
  assert.deepEqual(step.arguments, {});
  assert.equal(step.result_summary, '内容包含内部信息，已隐藏');
  assert.equal(JSON.stringify(state.latest_plan).includes('Recruiter@123'), false);
  assert.equal(JSON.stringify(state.latest_plan).includes('SELECT *'), false);
});

test('5. waiting_confirmation 显示确认卡片并携带 plan_id/step_id', () => {
  let state = mergeEvent(empty, 'plan_created', created);
  state = mergeEvent(state, 'plan_step_waiting_confirmation', {
    plan_id: 'PLAN-ABC123', step_id: 's2', tool_name: 'generate_interview_questions', status: 'waiting_confirmation',
  });
  assert.equal(state.latest_plan.status, 'waiting_confirmation');
  assert.equal(state.latest_plan.steps[1].status, 'waiting_confirmation');
  state = mergeEvent(state, 'confirmation_required', {
    confirmation_id: 'CONF-10', action: 'generate_interview_questions', arguments: { result_id: 'RESULT-1' },
    plan_id: 'PLAN-ABC123', step_id: 's2', summary: '生成面试题草稿', impact: '写入草稿', reversible: true,
  });
  assert.equal(state.latest_confirmation.plan_id, 'PLAN-ABC123');
  assert.equal(state.latest_confirmation.step_id, 's2');
  assert.equal(state.latest_confirmation.status, 'pending');
});

test('6. 确认后步骤状态更新为 success', () => {
  let state = mergeEvent(empty, 'plan_created', created);
  state = mergeEvent(state, 'plan_step_waiting_confirmation', {
    plan_id: 'PLAN-ABC123', step_id: 's2', tool_name: 'generate_interview_questions', status: 'waiting_confirmation',
  });
  state = mergeEvent(state, 'plan_step_completed', {
    plan_id: 'PLAN-ABC123', step_id: 's2', tool_name: 'generate_interview_questions', status: 'success',
    duration_ms: 20, retry_count: 0, evidence_ids: ['EVID-2'], message: '已生成 6 道面试题草稿。',
  });
  state = mergeEvent(state, 'plan_completed', {
    plan_id: 'PLAN-ABC123', plan_status: 'completed', stop_reason: null,
    steps: [
      { step_id: 's1', tool_name: 'get_rankings', status: 'success' },
      { step_id: 's2', tool_name: 'generate_interview_questions', status: 'success' },
    ],
  });
  assert.equal(state.latest_plan.status, 'completed');
  assert.equal(state.latest_plan.steps[1].status, 'success');
});

test('7. 重复事件不重复渲染步骤，且状态不回退', () => {
  let state = mergeEvent(empty, 'plan_created', created);
  state = mergeEvent(state, 'plan_created', created);
  state = mergeEvent(state, 'plan_step_completed', {
    plan_id: 'PLAN-ABC123', step_id: 's1', tool_name: 'get_rankings', status: 'success', duration_ms: 35, message: '完成',
  });
  const before = state.latest_plan;
  assert.equal(mergeEvent(state, 'plan_created', created), state);
  assert.equal(mergeEvent(state, 'plan_step_completed', {
    plan_id: 'PLAN-ABC123', step_id: 's1', tool_name: 'get_rankings', status: 'success', duration_ms: 35, message: '完成',
  }), state);
  assert.equal(state.latest_plan.steps.length, 2);
  const regressed = mergeEvent(state, 'plan_step_started', {
    plan_id: 'PLAN-ABC123', step_id: 's1', tool_name: 'get_rankings', status: 'running',
  });
  assert.equal(regressed.latest_plan.steps[0].status, 'success');
  assert.equal(regressed.latest_plan.steps.length, before.steps.length);
});

test('agent_message 携带完整计划快照可恢复，且不回退已完成的步骤', () => {
  let state = mergeEvent(empty, 'plan_created', created);
  state = mergeEvent(state, 'plan_step_completed', {
    plan_id: 'PLAN-ABC123', step_id: 's1', tool_name: 'get_rankings', status: 'success', message: '完成',
  });
  state = mergeEvent(state, 'agent_message', {
    message_id: 5, content: '已执行计划', mode: 'react', plan_status: 'completed',
    plan: {
      plan_id: 'PLAN-ABC123', mode: 'react', original_message: '查看排名并分析', status: 'completed', evidence_ids: ['EVID-1'],
      steps: [
        { step_id: 's1', tool_name: 'get_rankings', status: 'success', result_summary: '完成' },
        { step_id: 's2', tool_name: 'generate_interview_questions', status: 'skipped', error_code: 'insufficient_data', result_summary: '上游结果不足' },
      ],
    },
  });
  assert.equal(state.latest_plan.steps.length, 2);
  assert.equal(state.latest_plan.steps[0].status, 'success');
  assert.equal(state.latest_plan.steps[1].status, 'skipped');
  assert.equal(state.mode, 'react');
});

test('agent_message 携带不同 plan_id 时替换旧计划并进入新模式', () => {
  let state = mergeEvent(empty, 'plan_created', created);
  state = mergeEvent(state, 'agent_message', {
    message_id: 6,
    content: '开始新的分析计划',
    mode: 'react',
    plan_status: 'running',
    plan: {
      plan_id: 'REACT-NEWPLAN',
      mode: 'react',
      original_message: '分析任务风险',
      status: 'running',
      evidence_ids: [],
      steps: [
        { step_id: 'r1', tool_name: 'get_rankings', status: 'running', arguments: {} },
      ],
    },
  });
  assert.equal(state.latest_plan.plan_id, 'REACT-NEWPLAN');
  assert.equal(state.latest_plan.mode, 'react');
  assert.equal(state.latest_plan.steps.length, 1);
  assert.equal(state.latest_plan.steps[0].step_id, 'r1');
  assert.equal(state.mode, 'react');
});