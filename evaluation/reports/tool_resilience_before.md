# Agent 工具可靠性故障注入评测

- 日期：2026-12-21T04:39:47.978117+00:00
- Git Commit：`619e0d8`
- 数据集：`evaluation/tool_resilience_cases.json`
- 样本数：10
- 通过：1
- 失败：9
- 总体通过率：0.1
- 瞬态恢复率：0.0
- 重试耗尽/预算处理通过率：0.0
- 不重试契约通过率：0.25
- 重试策略准确率：0.5
- 轨迹完整性：0.2

| 用例 | 场景 | 通过 | 尝试次数 | 重试次数 | 错误码 | 失败原因 |
|---|---|---:|---:|---:|---|---|
| TR-001 | 只读工具超时一次后自动恢复 | 否 | 1 | 0 | - | success, attempts, retry_count, answer, starts, completes, uncaught_exception |
| TR-002 | 只读工具返回瞬态失败后自动恢复 | 否 | 1 | 0 | - | success, attempts, retry_count, answer, starts, completes |
| TR-003 | 只读工具连续超时后安全失败 | 否 | 1 | 0 | - | attempts, retry_count, error_code, answer, starts, completes, uncaught_exception |
| TR-004 | 参数语法错误不自动重试 | 否 | 1 | 0 | - | error_code, answer, completes, uncaught_exception |
| TR-005 | 写工具保持人工确认且不自动重试 | 是 | 0 | 0 | - | - |
| TR-006 | 权限校验失败不自动重试 | 否 | 0 | 0 | - | error_code |
| TR-007 | 工具调用预算耗尽时不继续重试 | 否 | 1 | 0 | - | error_code, answer, completes, uncaught_exception |
| TR-008 | 数据库连接类瞬态异常自动恢复 | 否 | 1 | 0 | - | success, attempts, retry_count, answer, starts, completes, uncaught_exception |
| TR-009 | 未知内部异常安全失败且不自动重试 | 否 | 1 | 0 | - | error_code, answer, completes, uncaught_exception |
| TR-010 | 只读工具连续瞬态失败后安全失败 | 否 | 1 | 0 | - | attempts, retry_count, error_code, answer, starts, completes |
