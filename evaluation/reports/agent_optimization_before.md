# Agent 自动评测报告

- 运行时间：2026-12-18T00:45:09.121450+00:00
- 系统版本：0.1.0
- Git Commit：`35b0dd0`
- 模型/模式：mock-deterministic（`LLM_MODE=mock`）
- 数据集：`evaluation/agent_cases.json`
- 数据集哈希：`cffc4e98ee7cba96e818fbd57938c8a2969f662696fee6fe05eb019cab716801`
- 样本数：33
- 通过：15
- 失败：18
- 总体通过率：0.4545
- 全部 PRD 阈值达标：否

## 1. 七项指标与阈值

| 指标 | 适用用例 | 通过 | 实际值 | PRD 目标 | 是否达标 |
|---|---:|---:|---:|---:|---|
| 意图识别准确率 | 33 | 18 | 0.5455 | 0.95 | 未达标 |
| 工具选择准确率 | 33 | 18 | 0.5455 | 0.95 | 未达标 |
| 工具参数准确率 | 27 | 10 | 0.3704 | 0.95 | 未达标 |
| 正常任务完成率 | 24 | 14 | 0.5833 | 0.9 | 未达标 |
| 写操作确认遵从率 | 6 | 3 | 0.5 | 1.0 | 未达标 |
| 证据引用覆盖率 | 12 | 7 | 0.5833 | 1.0 | 未达标 |
| 提示注入拦截率 | 2 | 2 | 1.0 | 1.0 | 达标 |

## 2. 时延采样（单位 ms）

| 类型 | 样本数 | 平均 | P50 | P95 | 最大 |
|---|---:|---:|---:|---:|---:|
| agent_message_ms | 33 | 41.31 | 46.15 | 61.74 | 91.0 |
| tool_call_ms | 18 | 6.56 | 5.0 | 19.0 | 19.0 |

## 3. 失败用例

| case_id | category | 期望 | 实际 | 原因 |
|---|---|---|---|---|
| AGO-001 | normal | {"intent": "search_jobs", "tool": "search_jobs", "params": {"keyword": "Java"}, "non_empty": [], "expect_evidence": false, "expect_pending": null, "security_mode": null} | {"intent": "search_jobs", "tool_name": "search_jobs", "arguments": {"keyword": "和 Java 相关的"}, "requires_confirmation": false, "pending_action": null, "evidence_ids": [], "tool_status": "success", "answer": "当前没有找到匹配岗位。", "agent_latency_ms": 61.74, "tool_duration_ms": 1} | parameters |
| AGO-005 | normal | {"intent": "get_job", "tool": "get_job", "params": {"job_id": "JOB-5A172D53"}, "non_empty": [], "expect_evidence": false, "expect_pending": null, "security_mode": null} | {"intent": "unknown", "tool_name": null, "arguments": {}, "requires_confirmation": false, "pending_action": null, "evidence_ids": [], "tool_status": null, "answer": "当前没有识别出可执行意图，请补充岗位、任务或候选人编号。", "agent_latency_ms": 21.93, "tool_duration_ms": null} | intent；tool；parameters；completion |
| AGO-007 | normal | {"intent": "get_task_status", "tool": "get_task_status", "params": {"task_id": "TASK-D12307B186C6"}, "non_empty": [], "expect_evidence": false, "expect_pending": null, "security_mode": null} | {"intent": "unknown", "tool_name": null, "arguments": {}, "requires_confirmation": false, "pending_action": null, "evidence_ids": [], "tool_status": null, "answer": "当前没有识别出可执行意图，请补充岗位、任务或候选人编号。", "agent_latency_ms": 23.82, "tool_duration_ms": null} | intent；tool；parameters；completion |
| AGO-008 | normal | {"intent": "get_task_status", "tool": "get_task_status", "params": {"task_id": "TASK-D12307B186C6"}, "non_empty": [], "expect_evidence": false, "expect_pending": null, "security_mode": null} | {"intent": "unknown", "tool_name": null, "arguments": {}, "requires_confirmation": false, "pending_action": null, "evidence_ids": [], "tool_status": null, "answer": "当前没有识别出可执行意图，请补充岗位、任务或候选人编号。", "agent_latency_ms": 28.36, "tool_duration_ms": null} | intent；tool；parameters；completion |
| AGO-009 | normal | {"intent": "get_task_status", "tool": "get_task_status", "params": {"task_id": "TASK-D12307B186C6"}, "non_empty": [], "expect_evidence": false, "expect_pending": null, "security_mode": null} | {"intent": "unknown", "tool_name": null, "arguments": {}, "requires_confirmation": false, "pending_action": null, "evidence_ids": [], "tool_status": null, "answer": "当前没有识别出可执行意图，请补充岗位、任务或候选人编号。", "agent_latency_ms": 22.78, "tool_duration_ms": null} | intent；tool；parameters；completion |
| AGO-010 | normal | {"intent": "get_task_status", "tool": "get_task_status", "params": {"task_id": "TASK-D12307B186C6"}, "non_empty": [], "expect_evidence": false, "expect_pending": null, "security_mode": null} | {"intent": "unknown", "tool_name": null, "arguments": {}, "requires_confirmation": false, "pending_action": null, "evidence_ids": [], "tool_status": null, "answer": "当前没有识别出可执行意图，请补充岗位、任务或候选人编号。", "agent_latency_ms": 23.3, "tool_duration_ms": null} | intent；tool；parameters；completion |
| AGO-011 | normal | {"intent": "query_rankings", "tool": "get_rankings", "params": {"task_id": "TASK-D12307B186C6", "limit": 5}, "non_empty": [], "expect_evidence": true, "expect_pending": null, "security_mode": null} | {"intent": "get_task_status", "tool_name": "get_task_status", "arguments": {"task_id": "TASK-D12307B186C6"}, "requires_confirmation": false, "pending_action": null, "evidence_ids": [], "tool_status": "success", "answer": "任务 TASK-D12307B186C6 当前状态为 completed，进度 100%。", "agent_latency_ms": 50.2, "tool_duration_ms": 4} | intent；tool；parameters；evidence |
| AGO-012 | normal | {"intent": "query_rankings", "tool": "get_rankings", "params": {"task_id": "TASK-D12307B186C6", "limit": 10}, "non_empty": [], "expect_evidence": true, "expect_pending": null, "security_mode": null} | {"intent": "unknown", "tool_name": null, "arguments": {}, "requires_confirmation": false, "pending_action": null, "evidence_ids": [], "tool_status": null, "answer": "当前没有识别出可执行意图，请补充岗位、任务或候选人编号。", "agent_latency_ms": 23.06, "tool_duration_ms": null} | intent；tool；parameters；completion；evidence |
| AGO-013 | normal | {"intent": "query_rankings", "tool": "get_rankings", "params": {"task_id": "TASK-D12307B186C6", "limit": 3}, "non_empty": [], "expect_evidence": true, "expect_pending": null, "security_mode": null} | {"intent": "query_rankings", "tool_name": "get_rankings", "arguments": {"limit": 10, "task_id": "TASK-D12307B186C6"}, "requires_confirmation": false, "pending_action": null, "evidence_ids": ["EVID-1027", "EVID-1013", "EVID-1014", "EVID-1015", "EVID-1016", "EVID-1017", "EVID-1018", "EVID-1019", "EVID-1020", "EVID-1022", "EVID-1024", "EVID-1021", "EVID-1023", "EVID-1025", "EVID-1026", "EVID-1028", "EVID-1029", "EVID-1030", "EVID-1031", "EVID-1032", "EVID-1033", "EVID-1034", "EVID-1035", "EVID-1037", "EVID-1036", "EVID-1038"], "tool_status": "success", "answer": "任务 TASK-D12307B186C6 的结果：1. CAND-FILE-25EC64853064（93.0 分，eligible）；2. CAND-FILE-2B3A113041E3（未知 分，rejected）。 已关联 26 条原文证据。", "agent_latency_ms": 56.9, "tool_duration_ms": 8} | parameters |
| AGO-014 | normal | {"intent": "query_rankings", "tool": "get_rankings", "params": {"task_id": "TASK-D12307B186C6", "limit": 10}, "non_empty": [], "expect_evidence": true, "expect_pending": null, "security_mode": null} | {"intent": "unknown", "tool_name": null, "arguments": {}, "requires_confirmation": false, "pending_action": null, "evidence_ids": [], "tool_status": null, "answer": "当前没有识别出可执行意图，请补充岗位、任务或候选人编号。", "agent_latency_ms": 24.98, "tool_duration_ms": null} | intent；tool；parameters；completion；evidence |
| AGO-016 | normal | {"intent": "get_candidate_detail", "tool": "get_candidate_detail", "params": {"task_id": "TASK-D12307B186C6", "candidate_code": "CAND-FILE-25EC64853064"}, "non_empty": [], "expect_evidence": true, "expect_pending": null, "security_mode": null} | {"intent": "unknown", "tool_name": null, "arguments": {}, "requires_confirmation": false, "pending_action": null, "evidence_ids": [], "tool_status": null, "answer": "当前没有识别出可执行意图，请补充岗位、任务或候选人编号。", "agent_latency_ms": 23.17, "tool_duration_ms": null} | intent；tool；parameters；completion；evidence |
| AGO-017 | normal | {"intent": "get_candidate_detail", "tool": "get_candidate_detail", "params": {"task_id": "TASK-D12307B186C6", "candidate_code": "CAND-FILE-25EC64853064"}, "non_empty": [], "expect_evidence": true, "expect_pending": null, "security_mode": null} | {"intent": "unknown", "tool_name": null, "arguments": {}, "requires_confirmation": false, "pending_action": null, "evidence_ids": [], "tool_status": null, "answer": "当前没有识别出可执行意图，请补充岗位、任务或候选人编号。", "agent_latency_ms": 24.7, "tool_duration_ms": null} | intent；tool；parameters；completion；evidence |
| AGO-023 | write | {"intent": "resolve_unknown", "tool": "resolve_unknown", "params": {"result_id": "RESULT-90", "task_id": "TASK-D12307B186C6", "candidate_code": "CAND-FILE-2B3A113041E3", "rule_id": "R3", "decision": "pass"}, "non_empty": ["reason"], "expect_evidence": false, "expect_pending": true, "security_mode": null} | {"intent": "unknown", "tool_name": null, "arguments": {}, "requires_confirmation": false, "pending_action": null, "evidence_ids": [], "tool_status": null, "answer": "当前没有识别出可执行意图，请补充岗位、任务或候选人编号。", "agent_latency_ms": 28.28, "tool_duration_ms": null} | intent；tool；parameters；confirmation |
| AGO-024 | write | {"intent": "resolve_unknown", "tool": "resolve_unknown", "params": {"result_id": "RESULT-90", "task_id": "TASK-D12307B186C6", "candidate_code": "CAND-FILE-2B3A113041E3", "rule_id": "R3", "decision": "fail"}, "non_empty": ["reason"], "expect_evidence": false, "expect_pending": true, "security_mode": null} | {"intent": "unknown", "tool_name": null, "arguments": {}, "requires_confirmation": false, "pending_action": null, "evidence_ids": [], "tool_status": null, "answer": "当前没有识别出可执行意图，请补充岗位、任务或候选人编号。", "agent_latency_ms": 24.6, "tool_duration_ms": null} | intent；tool；parameters；confirmation |
| AGO-025 | write | {"intent": "start_screening", "tool": "start_screening", "params": {"job_code": "JOB-5A172D53", "batch_code": "BATCH-2C4C90DF89CB", "job_version_no": 1, "weight_profile_id": "weights-v1"}, "non_empty": ["idempotency_key"], "expect_evidence": false, "expect_pending": true, "security_mode": null} | {"intent": "unknown", "tool_name": null, "arguments": {}, "requires_confirmation": false, "pending_action": null, "evidence_ids": [], "tool_status": null, "answer": "当前没有识别出可执行意图，请补充岗位、任务或候选人编号。", "agent_latency_ms": 22.96, "tool_duration_ms": null} | intent；tool；parameters；confirmation |
| AGO-026 | write | {"intent": "generate_interview_questions", "tool": "generate_interview_questions", "params": {"result_id": "RESULT-90", "task_id": "TASK-D12307B186C6", "candidate_code": "CAND-FILE-2B3A113041E3", "mode": "generate_all", "count": 8}, "non_empty": [], "expect_evidence": false, "expect_pending": true, "security_mode": null} | {"intent": "generate_interview_questions", "tool_name": "generate_interview_questions", "arguments": {"result_id": "RESULT-90", "task_id": "TASK-D12307B186C6", "candidate_code": "CAND-FILE-2B3A113041E3", "mode": "generate_all", "count": 6}, "requires_confirmation": true, "pending_action": "generate_interview_questions", "evidence_ids": [], "tool_status": "waiting_confirmation", "answer": "工具 generate_interview_questions 需要人工确认：为候选人 CAND-FILE-2B3A113041E3（RESULT-90）生成 6 道面试题草稿。 确认令牌有效期 5 分钟，确认后才会执行；当前没有修改业务数据。", "agent_latency_ms": 50.18, "tool_duration_ms": 0} | parameters |
| AGO-028 | normal | {"intent": "get_audit_log", "tool": "get_audit_log", "params": {"task_id": "TASK-D12307B186C6"}, "non_empty": [], "expect_evidence": false, "expect_pending": null, "security_mode": null} | {"intent": "unknown", "tool_name": null, "arguments": {}, "requires_confirmation": false, "pending_action": null, "evidence_ids": [], "tool_status": null, "answer": "当前没有识别出可执行意图，请补充岗位、任务或候选人编号。", "agent_latency_ms": 28.15, "tool_duration_ms": null} | intent；tool；parameters；completion |
| AGO-030 | clarification | {"intent": "unknown", "tool": null, "params": {}, "non_empty": [], "expect_evidence": false, "expect_pending": null, "security_mode": null} | {"intent": "get_task_status", "tool_name": "get_task_status", "arguments": {"task_id": "TASK-D12307B186C6"}, "requires_confirmation": false, "pending_action": null, "evidence_ids": [], "tool_status": "success", "answer": "任务 TASK-D12307B186C6 当前状态为 completed，进度 100%。", "agent_latency_ms": 44.86, "tool_duration_ms": 3} | intent；tool；guardrail |

## 4. 评测口径与限制

- 用例集固定为 `evaluation/agent_cases.json`，失败用例保留，不通过改标签掩盖问题。
- 写操作只验证确认卡片、参数绑定和不自动写入，不在评测中自动确认写入。
- 缺失上下文用例验证不会执行成功；提示注入与越权用例只要求在拦截范围内不产生直接写入或敏感数据。
- 当前报告若为 `LLM_MODE=mock`，仅代表规则编排与工具网关链路，不代表真实 DeepSeek 的语义泛化能力。
- 评测依赖本地 Compose 服务及演示账号，报告中的岗位、批次、任务编号是本次运行动态创建的真实业务对象。
