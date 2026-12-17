import test from 'node:test';
import assert from 'node:assert/strict';
import { selectContext, editContext, pageContext, messageContext, sameContext, validContext } from './context.ts';
import { activatePage, archivedThreads, clearThreads } from './thread.ts';
import { mergeEvent, empty } from './events.ts';
import { retryQuery, evidenceTarget } from './trace.ts';

const old = { job_id: 'JOB-A', task_id: 'TASK-A', candidate_code: 'CAND-A', batch_code: 'BATCH-A', job_version_no: 1 };
function storage() {
  const data = new Map();
  return {
    getItem: k => data.get(k) ?? null, setItem: (k,v) => data.set(k,v), removeItem: k => data.delete(k),
  };
}

for (const [path, field, value] of [
  ['/results/', 'task_id', 'TASK-B'], ['/jobs/', 'job_id', 'JOB-B'], ['/candidates/', 'candidate_code', 'CAND-B'],
]) {
  test('从 A 切换到 ' + value + ' 后仅发送目标编码，旧线程只读', () => {
    const store = storage();
    activatePage(store, 'u', path + old[field]);
    store.setItem('u', 'THREAD-A');
    store.setItem('u.manual', '1');
    assert.equal(activatePage(store, 'u', path + value), null);
    assert.equal(store.getItem('u.manual'), null);
    assert.deepEqual(archivedThreads(store, 'u'), ['THREAD-A']);
    const page = pageContext(path + value, '');
    assert.deepEqual(selectContext(page, undefined, old), { [field]: value });
    assert.deepEqual(editContext(old, field, value), page);
    assert.equal(messageContext('查询 ' + old[field], page), null);
  });
}

test('同页刷新只恢复明确提交的关联字段', () => {
  const page = { task_id: 'TASK-A' };
  assert.deepEqual(selectContext(page, undefined, old, ['candidate_code']), { ...page, candidate_code: 'CAND-A' });
  assert.deepEqual(selectContext(page, undefined, old), page);
});

test('手动编辑、清空和消息内显式编码优先级', () => {
  assert.deepEqual(selectContext(old, {}, old), {});
  assert.deepEqual(selectContext({}, undefined, old), old);
  assert.deepEqual(editContext(old, 'job_id', ''), {});
  assert.deepEqual(messageContext('查看 CAND-X', { task_id: 'TASK-A' }), { task_id: 'TASK-A', candidate_code: 'CAND-X' });
  assert.equal(sameContext(old, { ...old, task_id: 'TASK-B' }), false);
  assert.equal(validContext({ task_id: '123' }), false);
});

test('刷新同页恢复，切页清除确认标记，退出及清空不再恢复', () => {
  const s = storage();
  activatePage(s, 'u', 'a');
  s.setItem('u', 'THREAD-A');
  s.setItem('u.hidden', 'CONF-1');
  assert.equal(activatePage(s, 'u', 'a'), 'THREAD-A');
  assert.equal(s.getItem('u.hidden'), 'CONF-1');
  assert.equal(activatePage(s, 'u', 'b'), null);
  assert.equal(s.getItem('u.hidden'), null);
  assert.deepEqual(archivedThreads(s, 'v'), []);
  clearThreads(s, 'u');
  assert.deepEqual(archivedThreads(s, 'u'), []);
  assert.equal(activatePage(s, 'u', 'a'), null);
});

test('不能确认归属的旧版本线程只读，不能污染新线程', () => {
  const s = storage();
  s.setItem('u', 'THREAD-OLD');
  assert.equal(activatePage(s, 'u', 'a'), null);
  assert.deepEqual(archivedThreads(s, 'u'), ['THREAD-OLD']);
});

test('失败后只重试参数匹配的白名单读操作，写入只可刷新状态', () => {
  const tool = { status: 'failed', tool_name: 'get_task_status', arguments_masked: old };
  assert.equal(retryQuery(tool, old), '任务状态');
  assert.equal(retryQuery(tool, { task_id: 'TASK-B' }), undefined);
  for (const tool_name of ['start_screening','resolve_unknown','manual_reorder','generate_interview_questions','generate_comment_draft','unknown']) {
    assert.equal(retryQuery({ ...tool, tool_name }, old), undefined);
  }
});

test('轨迹保留证据关联参数和真实重试数，缺少候选人时不能跳转', () => {
  const start = mergeEvent(empty, 'tool_started', { invocation_id: 3, arguments: old });
  const end = mergeEvent(start, 'tool_completed', { invocation_id: 3, evidence_ids: ['EVID-X'], retry_count: 2 });
  const tool = end.tool_invocations[0];
  assert.deepEqual(evidenceTarget(tool), { candidate: 'CAND-A', task: 'TASK-A' });
  assert.equal(tool.result_masked.retry_count, 2);
  assert.equal(evidenceTarget({ arguments_masked: { task_id: 'TASK-A' } }), undefined);
});

test('候选人详情与面试入口从 URL 恢复任务和结果关联', () => {
  assert.deepEqual(
    pageContext('/candidates/CAND-FILE-ABC', '?task_code=TASK-ABC&result_id=RESULT-82'),
    { task_id: 'TASK-ABC', candidate_code: 'CAND-FILE-ABC', result_id: 'RESULT-82' },
  );
  assert.deepEqual(
    pageContext('/interview', '?task_code=TASK-ABC&candidate_code=CAND-FILE-ABC&result_id=RESULT-82'),
    { task_id: 'TASK-ABC', candidate_code: 'CAND-FILE-ABC', result_id: 'RESULT-82' },
  );
});

test('消息中明确 RESULT-xx 时清除旧任务和旧候选人上下文', () => {
  const context = { job_id: 'JOB-A', task_id: 'TASK-A', candidate_code: 'CAND-A' };
  assert.deepEqual(messageContext('确认 RESULT-82', context), { job_id: 'JOB-A', result_id: 'RESULT-82' });
  assert.equal(messageContext('确认 RESULT-99', { ...context, result_id: 'RESULT-82' }), null);
});
