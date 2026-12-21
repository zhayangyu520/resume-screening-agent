# V7 多轮意图路由评测

- 日期：2026-12-21T12:37:13.518422+00:00
- Git Commit：`9028f00`
- 模式：`full`，provider：`real`
- 数据集：`evaluation/agent_multiturn_cases.json`
- 序列：6/6
- 轮次：20/20
- 总体通过率：1.0
- 意图准确率：1.0
- 工具选择准确率：1.0
- 路由来源分布：{"semantic": 7, "history": 1, "rule": 6, "write_followup_guard": 1, "mixed_intent": 1, "semantic_unknown": 1, "llm": 3}
- 模型调用次数：3
- Token Usage：{"prompt_tokens": 2209, "completion_tokens": 163, "total_tokens": 2372, "estimated_cost": 0.0}
- 分类耗时：平均 120.1771 ms / P50 0.3623 ms / P95 560.667 ms / P99 1300.4066 ms / Max 1300.4066 ms
- LLM 专属耗时：3 次 / P50 560.667 ms / P95 1300.4066 ms / P99 1300.4066 ms / Max 1300.4066 ms

| 序列 | 轮次 | 期望意图 | 实际意图 | 路由来源 | 通过 |
|---|---|---|---|---|---:|
| MT-001 | MT-001-1 | get_task_status | get_task_status | semantic | 是 |
| MT-001 | MT-001-2 | query_rankings | query_rankings | semantic | 是 |
| MT-001 | MT-001-3 | query_rankings | query_rankings | history | 是 |
| MT-001 | MT-001-4 | explain_candidate | explain_candidate | rule | 是 |
| MT-002 | MT-002-1 | search_jobs | search_jobs | rule | 是 |
| MT-002 | MT-002-2 | explain_candidate | explain_candidate | rule | 是 |
| MT-002 | MT-002-3 | generate_comment_draft | generate_comment_draft | rule | 是 |
| MT-003 | MT-003-1 | start_screening | start_screening | semantic | 是 |
| MT-003 | MT-003-2 | unknown | unknown | write_followup_guard | 是 |
| MT-003 | MT-003-3 | query_rankings | query_rankings | semantic | 是 |
| MT-004 | MT-004-1 | get_task_status | get_task_status | semantic | 是 |
| MT-004 | MT-004-2 | unknown | unknown | mixed_intent | 是 |
| MT-004 | MT-004-3 | explain_candidate | explain_candidate | rule | 是 |
| MT-005 | MT-005-1 | get_candidate_detail | get_candidate_detail | semantic | 是 |
| MT-005 | MT-005-2 | unknown | unknown | semantic_unknown | 是 |
| MT-005 | MT-005-3 | query_rankings | query_rankings | semantic | 是 |
| MT-006 | MT-006-1 | search_jobs | search_jobs | llm | 是 |
| MT-006 | MT-006-2 | get_job | get_job | rule | 是 |
| MT-006 | MT-006-3 | start_screening | start_screening | llm | 是 |
| MT-006 | MT-006-4 | explain_candidate | explain_candidate | llm | 是 |
