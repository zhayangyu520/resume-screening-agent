# V10 LLM 路由并发压力评测

- 日期：2026-12-21T12:50:16.046226+00:00
- Git Commit：`88d1e3f`
- Provider：`scripted`
- 并发任务数：6
- 被观察的最大并发任务：6
- 被观察的最大 LLM 并发：2
- 正确意图：2/6
- 完成通过：2/6
- 路由来源分布：{"llm": 2, "llm_concurrency_limited": 4}
- 模型调用次数：0
- Token Usage：{"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "estimated_cost": 0.0}
- 延迟：P50 50.904 ms / P95 158.1752 ms / P99 158.1752 ms / Max 158.1752 ms

| 用例 | 期望意图 | 实际意图 | 路由来源 | 耗时 ms | 模型调用 | 通过 |
|---|---|---|---|---:|---:|---:|
| RC-001 | search_jobs | search_jobs | llm | 158.1752 | 0 | 是 |
| RC-002 | search_jobs | search_jobs | llm | 150.6833 | 0 | 是 |
| RC-003 | query_rankings | unknown | llm_concurrency_limited | 50.9579 | 0 | 否 |
| RC-004 | start_screening | unknown | llm_concurrency_limited | 50.904 | 0 | 否 |
| RC-005 | explain_candidate | unknown | llm_concurrency_limited | 50.7749 | 0 | 否 |
| RC-006 | search_jobs | unknown | llm_concurrency_limited | 50.8933 | 0 | 否 |
