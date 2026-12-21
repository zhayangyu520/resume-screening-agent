# V10 LLM 路由并发压力评测

- 日期：2026-12-21T12:50:38.453290+00:00
- Git Commit：`88d1e3f`
- Provider：`real`
- 并发任务数：2
- 被观察的最大并发任务：2
- 被观察的最大 LLM 并发：2
- 正确意图：6/6
- 完成通过：6/6
- 路由来源分布：{"llm": 6}
- 模型调用次数：6
- Token Usage：{"prompt_tokens": 3719, "completion_tokens": 317, "total_tokens": 4036, "estimated_cost": 0.0}
- 延迟：P50 786.5724 ms / P95 1465.7302 ms / P99 1465.7302 ms / Max 1465.7302 ms

| 用例 | 期望意图 | 实际意图 | 路由来源 | 耗时 ms | 模型调用 | 通过 |
|---|---|---|---|---:|---:|---:|
| RC-001 | search_jobs | search_jobs | llm | 1227.2324 | 1 | 是 |
| RC-002 | search_jobs | search_jobs | llm | 1465.7302 | 1 | 是 |
| RC-003 | query_rankings | query_rankings | llm | 786.5724 | 1 | 是 |
| RC-004 | start_screening | start_screening | llm | 536.1772 | 1 | 是 |
| RC-005 | explain_candidate | explain_candidate | llm | 930.1437 | 1 | 是 |
| RC-006 | search_jobs | search_jobs | llm | 536.4733 | 1 | 是 |
