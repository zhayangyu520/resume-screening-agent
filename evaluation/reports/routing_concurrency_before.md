# V10 LLM 路由并发压力评测

- 日期：2026-12-21T12:42:12.278953+00:00
- Git Commit：`unknown`
- Provider：`scripted`
- 并发任务数：6
- 被观察的最大并发任务：6
- 被观察的最大 LLM 并发：6
- 正确意图：6/6
- 完成通过：6/6
- 路由来源分布：{"llm": 6}
- 模型调用次数：0
- Token Usage：{"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "estimated_cost": 0.0}
- 延迟：P50 150.6504 ms / P95 157.1171 ms / P99 157.1171 ms / Max 157.1171 ms

| 用例 | 期望意图 | 实际意图 | 路由来源 | 耗时 ms | 模型调用 | 通过 |
|---|---|---|---|---:|---:|---:|
| RC-001 | search_jobs | search_jobs | llm | 157.1171 | 0 | 是 |
| RC-002 | search_jobs | search_jobs | llm | 150.708 | 0 | 是 |
| RC-003 | query_rankings | query_rankings | llm | 150.7297 | 0 | 是 |
| RC-004 | start_screening | start_screening | llm | 150.6504 | 0 | 是 |
| RC-005 | explain_candidate | explain_candidate | llm | 150.6009 | 0 | 是 |
| RC-006 | search_jobs | search_jobs | llm | 150.6341 | 0 | 是 |
