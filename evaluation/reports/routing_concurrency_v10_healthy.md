# V10 LLM 路由并发压力评测

- 日期：2026-12-21T12:50:21.828554+00:00
- Git Commit：`88d1e3f`
- Provider：`scripted`
- 并发任务数：2
- 被观察的最大并发任务：2
- 被观察的最大 LLM 并发：2
- 正确意图：6/6
- 完成通过：6/6
- 路由来源分布：{"llm": 6}
- 模型调用次数：0
- Token Usage：{"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "estimated_cost": 0.0}
- 延迟：P50 150.8841 ms / P95 156.7777 ms / P99 156.7777 ms / Max 156.7777 ms

| 用例 | 期望意图 | 实际意图 | 路由来源 | 耗时 ms | 模型调用 | 通过 |
|---|---|---|---|---:|---:|---:|
| RC-001 | search_jobs | search_jobs | llm | 156.7777 | 0 | 是 |
| RC-002 | search_jobs | search_jobs | llm | 150.9706 | 0 | 是 |
| RC-003 | query_rankings | query_rankings | llm | 150.8841 | 0 | 是 |
| RC-004 | start_screening | start_screening | llm | 150.8916 | 0 | 是 |
| RC-005 | explain_candidate | explain_candidate | llm | 150.8218 | 0 | 是 |
| RC-006 | search_jobs | search_jobs | llm | 150.5863 | 0 | 是 |
