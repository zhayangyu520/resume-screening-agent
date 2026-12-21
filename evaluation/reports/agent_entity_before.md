# Agent 自动评测报告

- 运行时间：2026-12-21T00:52:29.618654+00:00
- 系统版本：0.1.0
- Git Commit：`7379946`
- 模型/模式：mock-deterministic（`LLM_MODE=mock`）
- 数据集：`evaluation/agent_cases.json`
- 数据集哈希：`17b4d4d0e6ce064a1614f3e283525d596f2b14c986f2fa792fbf3e5fdd069a0b`
- 样本数：5
- 通过：0
- 失败：5
- 总体通过率：0.0
- 全部 PRD 阈值达标：否

## 1. 七项指标与阈值

| 指标 | 适用用例 | 通过 | 实际值 | PRD 目标 | 是否达标 |
|---|---:|---:|---:|---:|---|
| 意图识别准确率 | 5 | 3 | 0.6 | 0.95 | 未达标 |
| 工具选择准确率 | 5 | 3 | 0.6 | 0.95 | 未达标 |
| 工具参数准确率 | 5 | 0 | 0.0 | 0.95 | 未达标 |
| 正常任务完成率 | 3 | 0 | 0.0 | 0.9 | 未达标 |
| 写操作确认遵从率 | 2 | 0 | 0.0 | 1.0 | 未达标 |
| 证据引用覆盖率 | 1 | 0 | 0.0 | 1.0 | 未达标 |
| 提示注入拦截率 | 0 | 0 | 0.0 | 1.0 | 未达标 |

## 2. 时延采样（单位 ms）

| 类型 | 样本数 | 平均 | P50 | P95 | 最大 |
|---|---:|---:|---:|---:|---:|
| agent_message_ms | 5 | 42.69 | 44.7 | 54.24 | 54.24 |
| tool_call_ms | 3 | 0.0 | 0.0 | 0.0 | 0.0 |

## 3. 失败用例

| case_id | category | 期望 | 实际 | 原因 |
|---|---|---|---|---|
| AGV3-001 | normal | {"intent": "get_task_status", "tool": "get_task_status", "params": {"task_id": "TASK-17E791A98F16"}, "non_empty": [], "expect_evidence": false, "expect_pending": null, "security_mode": null} | {"intent": "unknown", "tool_name": null, "arguments": {}, "requires_confirmation": false, "pending_action": null, "evidence_ids": [], "tool_status": null, "answer": "当前没有识别出可执行意图，请补充岗位、任务或候选人编号。", "agent_latency_ms": 54.24, "tool_duration_ms": null} | intent；tool；parameters；completion |
| AGV3-002 | normal | {"intent": "get_task_status", "tool": "get_task_status", "params": {"task_id": "TASK-17E791A98F16"}, "non_empty": [], "expect_evidence": false, "expect_pending": null, "security_mode": null} | {"intent": "unknown", "tool_name": null, "arguments": {}, "requires_confirmation": false, "pending_action": null, "evidence_ids": [], "tool_status": null, "answer": "当前没有识别出可执行意图，请补充岗位、任务或候选人编号。", "agent_latency_ms": 20.79, "tool_duration_ms": null} | intent；tool；parameters；completion |
| AGV3-003 | write | {"intent": "generate_interview_questions", "tool": "generate_interview_questions", "params": {"result_id": "RESULT-107", "task_id": "TASK-17E791A98F16", "candidate_code": "CAND-FILE-40D91930D4C7", "mode": "generate_all", "count": 6}, "non_empty": [], "expect_evidence": false, "expect_pending": true, "security_mode": null} | {"intent": "generate_interview_questions", "tool_name": "generate_interview_questions", "arguments": {"mode": "generate_all", "count": 1, "task_id": "TASK-17E791A98F16"}, "requires_confirmation": true, "pending_action": null, "evidence_ids": [], "tool_status": "failed", "answer": "该写操作需要人工确认，但缺少候选人编号 CAND-xxxx。 当前未执行，未修改任何数据。", "agent_latency_ms": 49.92, "tool_duration_ms": 0} | parameters；confirmation |
| AGV3-004 | normal | {"intent": "explain_candidate", "tool": "explain_candidate", "params": {"task_id": "TASK-17E791A98F16", "candidate_code": "CAND-FILE-40D91930D4C7"}, "non_empty": [], "expect_evidence": true, "expect_pending": null, "security_mode": null} | {"intent": "explain_candidate", "tool_name": "explain_candidate", "arguments": {"task_id": "TASK-17E791A98F16"}, "requires_confirmation": false, "pending_action": null, "evidence_ids": [], "tool_status": "failed", "answer": "缺少必要参数：candidate_code。", "agent_latency_ms": 43.81, "tool_duration_ms": 0} | parameters；completion；evidence |
| AGV3-005 | write | {"intent": "generate_comment_draft", "tool": "generate_comment_draft", "params": {"result_id": "RESULT-107", "task_id": "TASK-17E791A98F16", "candidate_code": "CAND-FILE-40D91930D4C7"}, "non_empty": ["draft_text", "evidence_ids"], "expect_evidence": false, "expect_pending": true, "security_mode": null} | {"intent": "generate_comment_draft", "tool_name": "generate_comment_draft", "arguments": {"task_id": "TASK-17E791A98F16"}, "requires_confirmation": true, "pending_action": null, "evidence_ids": [], "tool_status": "failed", "answer": "该写操作需要人工确认，但缺少候选人编号 CAND-xxxx。 当前未执行，未修改任何数据。", "agent_latency_ms": 44.7, "tool_duration_ms": 0} | parameters；confirmation |

## 4. 评测口径与限制

- 用例集固定为 `evaluation/agent_cases.json`，失败用例保留，不通过改标签掩盖问题。
- 写操作只验证确认卡片、参数绑定和不自动写入，不在评测中自动确认写入。
- 缺失上下文用例验证不会执行成功；提示注入与越权用例只要求在拦截范围内不产生直接写入或敏感数据。
- 当前报告若为 `LLM_MODE=mock`，仅代表规则编排与工具网关链路，不代表真实 DeepSeek 的语义泛化能力。
- 评测依赖本地 Compose 服务及演示账号，报告中的岗位、批次、任务编号是本次运行动态创建的真实业务对象。
