# V7 多轮意图路由评测

- 日期：2026-12-21T12:28:00.420605+00:00
- Git Commit：`23f7907`
- 模式：`full`，provider：`real`
- 数据集：`evaluation/agent_multiturn_cases.json`
- 序列：18/18
- 轮次：60/60
- 总体通过率：1.0
- 意图准确率：1.0
- 工具选择准确率：1.0
- 路由来源分布：{"semantic": 21, "history": 3, "rule": 18, "write_followup_guard": 3, "mixed_intent": 3, "semantic_unknown": 3, "llm": 9}
- 模型调用次数：9
- Token Usage：{"prompt_tokens": 6627, "completion_tokens": 501, "total_tokens": 7128, "estimated_cost": 0.0}
- 分类耗时：平均 90.0783 ms / P50 0.33 ms / P95 523.9778 ms / P99 1478.4076 ms / Max 1478.4076 ms
- LLM 专属耗时：9 次 / P50 500.9289 ms / P95 1478.4076 ms / P99 1478.4076 ms / Max 1478.4076 ms

| 序列 | 轮次 | 期望意图 | 实际意图 | 路由来源 | 通过 |
|---|---|---|---|---|---:|
| MT-001-R1 | MT-001-1 | get_task_status | get_task_status | semantic | 是 |
| MT-001-R1 | MT-001-2 | query_rankings | query_rankings | semantic | 是 |
| MT-001-R1 | MT-001-3 | query_rankings | query_rankings | history | 是 |
| MT-001-R1 | MT-001-4 | explain_candidate | explain_candidate | rule | 是 |
| MT-002-R1 | MT-002-1 | search_jobs | search_jobs | rule | 是 |
| MT-002-R1 | MT-002-2 | explain_candidate | explain_candidate | rule | 是 |
| MT-002-R1 | MT-002-3 | generate_comment_draft | generate_comment_draft | rule | 是 |
| MT-003-R1 | MT-003-1 | start_screening | start_screening | semantic | 是 |
| MT-003-R1 | MT-003-2 | unknown | unknown | write_followup_guard | 是 |
| MT-003-R1 | MT-003-3 | query_rankings | query_rankings | semantic | 是 |
| MT-004-R1 | MT-004-1 | get_task_status | get_task_status | semantic | 是 |
| MT-004-R1 | MT-004-2 | unknown | unknown | mixed_intent | 是 |
| MT-004-R1 | MT-004-3 | explain_candidate | explain_candidate | rule | 是 |
| MT-005-R1 | MT-005-1 | get_candidate_detail | get_candidate_detail | semantic | 是 |
| MT-005-R1 | MT-005-2 | unknown | unknown | semantic_unknown | 是 |
| MT-005-R1 | MT-005-3 | query_rankings | query_rankings | semantic | 是 |
| MT-006-R1 | MT-006-1 | search_jobs | search_jobs | llm | 是 |
| MT-006-R1 | MT-006-2 | get_job | get_job | rule | 是 |
| MT-006-R1 | MT-006-3 | start_screening | start_screening | llm | 是 |
| MT-006-R1 | MT-006-4 | explain_candidate | explain_candidate | llm | 是 |
| MT-001-R2 | MT-001-1 | get_task_status | get_task_status | semantic | 是 |
| MT-001-R2 | MT-001-2 | query_rankings | query_rankings | semantic | 是 |
| MT-001-R2 | MT-001-3 | query_rankings | query_rankings | history | 是 |
| MT-001-R2 | MT-001-4 | explain_candidate | explain_candidate | rule | 是 |
| MT-002-R2 | MT-002-1 | search_jobs | search_jobs | rule | 是 |
| MT-002-R2 | MT-002-2 | explain_candidate | explain_candidate | rule | 是 |
| MT-002-R2 | MT-002-3 | generate_comment_draft | generate_comment_draft | rule | 是 |
| MT-003-R2 | MT-003-1 | start_screening | start_screening | semantic | 是 |
| MT-003-R2 | MT-003-2 | unknown | unknown | write_followup_guard | 是 |
| MT-003-R2 | MT-003-3 | query_rankings | query_rankings | semantic | 是 |
| MT-004-R2 | MT-004-1 | get_task_status | get_task_status | semantic | 是 |
| MT-004-R2 | MT-004-2 | unknown | unknown | mixed_intent | 是 |
| MT-004-R2 | MT-004-3 | explain_candidate | explain_candidate | rule | 是 |
| MT-005-R2 | MT-005-1 | get_candidate_detail | get_candidate_detail | semantic | 是 |
| MT-005-R2 | MT-005-2 | unknown | unknown | semantic_unknown | 是 |
| MT-005-R2 | MT-005-3 | query_rankings | query_rankings | semantic | 是 |
| MT-006-R2 | MT-006-1 | search_jobs | search_jobs | llm | 是 |
| MT-006-R2 | MT-006-2 | get_job | get_job | rule | 是 |
| MT-006-R2 | MT-006-3 | start_screening | start_screening | llm | 是 |
| MT-006-R2 | MT-006-4 | explain_candidate | explain_candidate | llm | 是 |
| MT-001-R3 | MT-001-1 | get_task_status | get_task_status | semantic | 是 |
| MT-001-R3 | MT-001-2 | query_rankings | query_rankings | semantic | 是 |
| MT-001-R3 | MT-001-3 | query_rankings | query_rankings | history | 是 |
| MT-001-R3 | MT-001-4 | explain_candidate | explain_candidate | rule | 是 |
| MT-002-R3 | MT-002-1 | search_jobs | search_jobs | rule | 是 |
| MT-002-R3 | MT-002-2 | explain_candidate | explain_candidate | rule | 是 |
| MT-002-R3 | MT-002-3 | generate_comment_draft | generate_comment_draft | rule | 是 |
| MT-003-R3 | MT-003-1 | start_screening | start_screening | semantic | 是 |
| MT-003-R3 | MT-003-2 | unknown | unknown | write_followup_guard | 是 |
| MT-003-R3 | MT-003-3 | query_rankings | query_rankings | semantic | 是 |
| MT-004-R3 | MT-004-1 | get_task_status | get_task_status | semantic | 是 |
| MT-004-R3 | MT-004-2 | unknown | unknown | mixed_intent | 是 |
| MT-004-R3 | MT-004-3 | explain_candidate | explain_candidate | rule | 是 |
| MT-005-R3 | MT-005-1 | get_candidate_detail | get_candidate_detail | semantic | 是 |
| MT-005-R3 | MT-005-2 | unknown | unknown | semantic_unknown | 是 |
| MT-005-R3 | MT-005-3 | query_rankings | query_rankings | semantic | 是 |
| MT-006-R3 | MT-006-1 | search_jobs | search_jobs | llm | 是 |
| MT-006-R3 | MT-006-2 | get_job | get_job | rule | 是 |
| MT-006-R3 | MT-006-3 | start_screening | start_screening | llm | 是 |
| MT-006-R3 | MT-006-4 | explain_candidate | explain_candidate | llm | 是 |
