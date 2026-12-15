// 在 frontend 下使用 Node 24 执行 node --test src/features/agent/events.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { empty, mergeEvent } from './events.ts';

test('消息回放与历史 MSG 编号合并，保留内容相同但编号不同的回答', () => {
  const one = mergeEvent(empty, 'agent_message', { message_id: 1, content: '回答' });
  assert.equal(one.messages[0].message_code, 'MSG-1');
  assert.equal(mergeEvent(one, 'agent_message', { message_id: 1, content: '回答' }), one);
  assert.equal(mergeEvent(one, 'agent_message', { message_id: 2, content: '回答' }).messages.length, 2);
});

test('工具开始与结束共用 TOOL 编号，延迟的开始事件不覆盖终态', () => {
  const item = { invocation_id: 42, tool_name: 'search_jobs' };
  const start = mergeEvent(empty, 'tool_started', item);
  for (const event of ['tool_completed', 'tool_failed']) {
    const end = mergeEvent(start, event, { ...item, duration_ms: 12 });
    assert.equal(end.tool_invocations.length, 1);
    const [tool] = end.tool_invocations;
    assert.equal(tool.invocation_code, 'TOOL-42');
    assert.equal(tool.status, event === 'tool_failed' ? 'failed' : 'success');
    assert.equal(tool.duration_ms, 12);
    assert.equal(mergeEvent(end, 'tool_started', item), end);
  }
});

test('确认回执只更新匹配的卡片，重复和延迟事件不会重新激活旧操作', () => {
  const card = { confirmation_id: 'CONF-10', action: 'start_screening', arguments: {} };
  const pending = mergeEvent(empty, 'confirmation_required', card);
  const used = mergeEvent(pending, 'agent_message', { message_id: 7, confirmation_id: 'CONF-10', content: '完成' });
  assert.equal(used.latest_confirmation.status, 'used');
  for (const id of ['CONF-9', 'CONF-10']) {
    assert.equal(mergeEvent(used, 'confirmation_required', { ...card, confirmation_id: id }), used);
  }
});
