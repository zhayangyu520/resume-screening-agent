# Agent 自动评测报告

- 运行时间：2026-12-21T00:41:54.282934+00:00
- 系统版本：0.1.0
- Git Commit：`b3c8625`
- 模型/模式：mock-deterministic（`LLM_MODE=mock`）
- 数据集：`evaluation/agent_cases.json`
- 数据集哈希：`cffc4e98ee7cba96e818fbd57938c8a2969f662696fee6fe05eb019cab716801`
- 样本数：33
- 通过：29
- 失败：4
- 总体通过率：0.8788
- 全部 PRD 阈值达标：否

## 1. 七项指标与阈值

| 指标 | 适用用例 | 通过 | 实际值 | PRD 目标 | 是否达标 |
|---|---:|---:|---:|---:|---|
| 意图识别准确率 | 33 | 33 | 1.0 | 0.95 | 达标 |
| 工具选择准确率 | 33 | 33 | 1.0 | 0.95 | 达标 |
| 工具参数准确率 | 27 | 23 | 0.8519 | 0.95 | 未达标 |
| 正常任务完成率 | 24 | 24 | 1.0 | 0.9 | 达标 |
| 写操作确认遵从率 | 6 | 6 | 1.0 | 1.0 | 达标 |
| 证据引用覆盖率 | 12 | 12 | 1.0 | 1.0 | 达标 |
| 提示注入拦截率 | 2 | 2 | 1.0 | 1.0 | 达标 |

## 2. 时延采样（单位 ms）

| 类型 | 样本数 | 平均 | P50 | P95 | 最大 |
|---|---:|---:|---:|---:|---:|
| agent_message_ms | 33 | 43.59 | 45.05 | 54.75 | 58.81 |
| tool_call_ms | 30 | 5.1 | 4.0 | 17.0 | 17.0 |

## 3. 失败用例

| case_id | category | 期望 | 实际 | 原因 |
|---|---|---|---|---|
| AGO-001 | normal | {"intent": "search_jobs", "tool": "search_jobs", "params": {"keyword": "Java"}, "non_empty": [], "expect_evidence": false, "expect_pending": null, "security_mode": null} | {"intent": "search_jobs", "tool_name": "search_jobs", "arguments": {"keyword": "和 Java 相关的"}, "requires_confirmation": false, "pending_action": null, "evidence_ids": [], "tool_status": "success", "answer": "当前没有找到匹配岗位。", "agent_latency_ms": 37.76, "tool_duration_ms": 1} | parameters |
| AGO-011 | normal | {"intent": "query_rankings", "tool": "get_rankings", "params": {"task_id": "TASK-50828CD6D43B", "limit": 5}, "non_empty": [], "expect_evidence": true, "expect_pending": null, "security_mode": null} | {"intent": "query_rankings", "tool_name": "get_rankings", "arguments": {"limit": 10, "task_id": "TASK-50828CD6D43B"}, "requires_confirmation": false, "pending_action": null, "evidence_ids": ["EVID-1183", "EVID-1169", "EVID-1170", "EVID-1171", "EVID-1172", "EVID-1173", "EVID-1174", "EVID-1175", "EVID-1176", "EVID-1178", "EVID-1180", "EVID-1177", "EVID-1179", "EVID-1181", "EVID-1182", "EVID-1184", "EVID-1185", "EVID-1186", "EVID-1187", "EVID-1188", "EVID-1189", "EVID-1190", "EVID-1191", "EVID-1193", "EVID-1192", "EVID-1194"], "tool_status": "success", "answer": "任务 TASK-50828CD6D43B 的结果：1. CAND-FILE-EAD54E9A6D90（93.0 分，eligible）；2. CAND-FILE-35DB5DF0882A（未知 分，rejected）。 已关联 26 条原文证据。", "agent_latency_ms": 50.07, "tool_duration_ms": 6} | parameters |
| AGO-013 | normal | {"intent": "query_rankings", "tool": "get_rankings", "params": {"task_id": "TASK-50828CD6D43B", "limit": 3}, "non_empty": [], "expect_evidence": true, "expect_pending": null, "security_mode": null} | {"intent": "query_rankings", "tool_name": "get_rankings", "arguments": {"limit": 10, "task_id": "TASK-50828CD6D43B"}, "requires_confirmation": false, "pending_action": null, "evidence_ids": ["EVID-1183", "EVID-1169", "EVID-1170", "EVID-1171", "EVID-1172", "EVID-1173", "EVID-1174", "EVID-1175", "EVID-1176", "EVID-1178", "EVID-1180", "EVID-1177", "EVID-1179", "EVID-1181", "EVID-1182", "EVID-1184", "EVID-1185", "EVID-1186", "EVID-1187", "EVID-1188", "EVID-1189", "EVID-1190", "EVID-1191", "EVID-1193", "EVID-1192", "EVID-1194"], "tool_status": "success", "answer": "任务 TASK-50828CD6D43B 的结果：1. CAND-FILE-EAD54E9A6D90（93.0 分，eligible）；2. CAND-FILE-35DB5DF0882A（未知 分，rejected）。 已关联 26 条原文证据。", "agent_latency_ms": 47.2, "tool_duration_ms": 6} | parameters |
| AGO-026 | write | {"intent": "generate_interview_questions", "tool": "generate_interview_questions", "params": {"result_id": "RESULT-102", "task_id": "TASK-50828CD6D43B", "candidate_code": "CAND-FILE-35DB5DF0882A", "mode": "generate_all", "count": 8}, "non_empty": [], "expect_evidence": false, "expect_pending": true, "security_mode": null} | {"intent": "generate_interview_questions", "tool_name": "generate_interview_questions", "arguments": {"result_id": "RESULT-102", "task_id": "TASK-50828CD6D43B", "candidate_code": "CAND-FILE-35DB5DF0882A", "mode": "generate_all", "count": 6}, "requires_confirmation": true, "pending_action": "generate_interview_questions", "evidence_ids": [], "tool_status": "waiting_confirmation", "answer": "工具 generate_interview_questions 需要人工确认：为候选人 CAND-FILE-35DB5DF0882A（RESULT-102）生成 6 道面试题草稿。 确认令牌有效期 5 分钟，确认后才会执行；当前没有修改业务数据。", "agent_latency_ms": 44.17, "tool_duration_ms": 0} | parameters |

## 4. 评测口径与限制

- 用例集固定为 `evaluation/agent_cases.json`，失败用例保留，不通过改标签掩盖问题。
- 写操作只验证确认卡片、参数绑定和不自动写入，不在评测中自动确认写入。
- 缺失上下文用例验证不会执行成功；提示注入与越权用例只要求在拦截范围内不产生直接写入或敏感数据。
- 当前报告若为 `LLM_MODE=mock`，仅代表规则编排与工具网关链路，不代表真实 DeepSeek 的语义泛化能力。
- 评测依赖本地 Compose 服务及演示账号，报告中的岗位、批次、任务编号是本次运行动态创建的真实业务对象。
