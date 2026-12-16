import test from 'node:test';
import assert from 'node:assert/strict';
import { redact } from './privacy.ts';

test('虚构联系方式、证件和分隔手机号', () => {
  for (const sample of ['+86 138.0000.0000','1 3 8_0000—0000','１３８·００００·００００',
    '138/0000/0000','138（0000）0000','fiction@example.invalid','00000019000101000X']) {
    assert.ok(redact(sample).includes('[已隐藏]'));
    assert.doesNotMatch(redact(sample), /0000|fiction/);
  }
});

test('不回显模拟密钥、JWT、确认令牌及内部字段', () => {
  for (const sample of ['API Key = fictitious','sk-proj-fictitious','CONF-fictitious','Bearer fictitious',
    'eyJfiction.fictitious.test','<think>fictitious</think>','思维链：fictitious','Traceback fictitious']) {
    assert.ok(!redact(sample).includes('fictitious'));
  }
  assert.equal(redact({ debug: 'never' }), '');
});

test('模拟姓名、年龄、性别、籍贯多种写法', () => {
  for (const line of ['张小测，男，29岁，示例市人','王小测 女 29','候选人李小测今年29岁，来自示例市',
    '姓名：林小测，性别：女，年龄：29，籍贯：示例市']) {
    assert.doesNotMatch(redact(line), /小测|男|女|29|示例市/);
  }
});

test('正常业务编码、岗位要求和工具名称保留', () => {
  const line = 'JOB-123456789012345678 TASK-A CAND-7F3A BATCH-Q EVID-1 岗位要求：高并发，Java，3 年经验，SQL，学历本科 get_task_status';
  assert.equal(redact(line), line);
});
