import test from 'node:test';
import assert from 'node:assert/strict';
import { redact } from './privacy.ts';

test('招聘动词、括号、标点及所有关系附近的虚构姓名', () => {
  for (const text of ['请联系张小测，女，28岁', '张小测（男，29岁）', '李小测 (女，28岁)',
    '候选人张小测的简历', '请联系（陈小测）参加面试', '王小测的面试记录', '候选人 “任小测” 的筛选结果',
    '请查看刘小测的面试记录', '王小测，联系方式：无', '林小测', '邀请欧阳小测参加面试', '请联系 赵小测。', '候选人(吴小测)的资料']) {
    assert.doesNotMatch(redact(text), /小测|男|女|28岁|29岁/);
  }
});

test('明确姓名标签含内部空格，保留后续信息', () => {
  for (const text of ['姓名：张 小 测，JOB-A', '姓名: 王 小 测 JOB-A', '姓名：李　小　测；JOB-A']) {
    assert.doesNotMatch(redact(text), /张|王|李|小|测/);
    assert.match(redact(text), /JOB-A/);
  }
});

test('保留 graph.py、executors.py 的任务、详情和排名模板', () => {
  for (const text of ['任务 TASK-A 当前状态为 queued，已处理 0 份。', '任务 TASK-A 当前状态为 queued。',
    '任务 TASK-A 当前状态为 completed，进度 100%。', '任务 TASK-B 暂无筛选结果。', '任务 TASK-A 的结果。',
    '任务 TASK-A 的结果：1. CAND-B（91.5 分，eligible）。', '任务 TASK-A 共 1 条结果，本次返回 1 条。',
    '岗位 JOB-A《Java 后端工程师》当前最新版本为 v1。', '候选人 CAND-B 的系统状态为 eligible，总分 91.5。']) {
    assert.equal(redact(text), text);
  }
});

test('招聘及技术词汇、常规业务编号可正常展示', () => {
  for (const term of ['任务', '高并发', '高可用', '高性能', '程序员']) assert.equal(redact(term), term);
  const text = '岗位详情、任务状态、候选人排名。人工复核、面试安排、筛选结果。高并发、高可用、高性能。Java 后端工程师。工作经验、学历要求、项目经历。JOB-A TASK-A CAND-B BATCH-1 EVID-2';
  assert.equal(redact(text), text);
});

test('混合语句保留任务和操作内容，仅遮盖姓名', () => {
  assert.equal(redact('任务 TASK-A 中候选人张小测的筛选结果。'), '任务 TASK-A 中候选人[已隐藏]的筛选结果。');
});

test('接近消息上限的长文本中保留业务句式', () => {
  const text = '任务 TASK-A 暂无筛选结果。'.repeat(440);
  assert.equal(redact(text + '李小测的面试记录'), text + '[已隐藏]的面试记录');
});
