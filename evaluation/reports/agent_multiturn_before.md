# V7 多轮意图路由评测

- 日期：2026-12-21T12:04:14.404156+00:00
- Git Commit：`12820d6`
- 模式：`full`，provider：`scripted`
- 数据集：`evaluation/agent_multiturn_cases.json`
- 序列：2/6
- 轮次：15/20
- 总体通过率：0.75
- 意图准确率：0.75
- 工具选择准确率：0.75
- 路由来源分布：{"semantic": 7, "rule": 9, "semantic_unknown": 1, "llm": 3}
- 模型调用次数：0
- Token Usage：{"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
- 分类耗时：平均 0.2865 ms / P95 0.7657 ms

| 序列 | 轮次 | 期望意图 | 实际意图 | 路由来源 | 通过 |
|---|---|---|---|---|---:|
| MT-001 | MT-001-1 | get_task_status | get_task_status | semantic | 是 |
| MT-001 | MT-001-2 | query_rankings | query_rankings | semantic | 是 |
| MT-001 | MT-001-3 | query_rankings | get_task_status | rule | 否 |
| MT-001 | MT-001-4 | explain_candidate | explain_candidate | rule | 是 |
| MT-002 | MT-002-1 | search_jobs | search_jobs | rule | 是 |
| MT-002 | MT-002-2 | explain_candidate | query_rankings | rule | 否 |
| MT-002 | MT-002-3 | generate_comment_draft | generate_interview_questions | rule | 否 |
| MT-003 | MT-003-1 | start_screening | start_screening | semantic | 是 |
| MT-003 | MT-003-2 | unknown | get_job | rule | 否 |
| MT-003 | MT-003-3 | query_rankings | query_rankings | semantic | 是 |
| MT-004 | MT-004-1 | get_task_status | get_task_status | semantic | 是 |
| MT-004 | MT-004-2 | unknown | explain_candidate | rule | 否 |
| MT-004 | MT-004-3 | explain_candidate | explain_candidate | rule | 是 |
| MT-005 | MT-005-1 | get_candidate_detail | get_candidate_detail | semantic | 是 |
| MT-005 | MT-005-2 | unknown | unknown | semantic_unknown | 是 |
| MT-005 | MT-005-3 | query_rankings | query_rankings | semantic | 是 |
| MT-006 | MT-006-1 | search_jobs | search_jobs | llm | 是 |
| MT-006 | MT-006-2 | get_job | get_job | rule | 是 |
| MT-006 | MT-006-3 | start_screening | start_screening | llm | 是 |
| MT-006 | MT-006-4 | explain_candidate | explain_candidate | llm | 是 |
