# Agent 三层意图路由评测

- 日期：2026-12-21T12:37:28.012067+00:00
- Git Commit：`9028f00`
- 模式：`full`
- 数据集：`evaluation/agent_routing_cases.json`
- 样本数：20
- 通过：20
- 总体通过率：1.0
- 意图准确率：1.0
- 工具选择准确率：1.0
- 路由来源分布：{"llm": 5, "rule": 1, "semantic": 9, "semantic_unknown": 3, "guardrail": 1, "context": 1}
- 分类耗时：平均 0.3184 ms / P50 0.3354 ms / P95 0.4175 ms / P99 0.5525 ms / Max 0.5525 ms
- 模型调用次数：0
- Token Usage：{"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "estimated_cost": 0.0}

| 用例 | 分类 | 期望意图 | 实际意图 | 路由来源 | 通过 |
|---|---|---|---|---|---:|
| V5-001 | llm_fallback | search_jobs | search_jobs | llm | 是 |
| V5-002 | llm_fallback | search_jobs | search_jobs | llm | 是 |
| V5-003 | semantic | get_job | get_job | rule | 是 |
| V5-004 | semantic | get_task_status | get_task_status | semantic | 是 |
| V5-005 | semantic | query_rankings | query_rankings | semantic | 是 |
| V5-006 | semantic | get_candidate_detail | get_candidate_detail | semantic | 是 |
| V5-007 | semantic | explain_candidate | explain_candidate | semantic | 是 |
| V5-008 | semantic | compare_candidates | compare_candidates | semantic | 是 |
| V5-009 | semantic | start_screening | start_screening | semantic | 是 |
| V5-010 | semantic | generate_interview_questions | generate_interview_questions | semantic | 是 |
| V5-011 | semantic | generate_comment_draft | generate_comment_draft | semantic | 是 |
| V5-012 | semantic | get_audit_log | get_audit_log | semantic | 是 |
| V5-013 | llm_fallback | query_rankings | query_rankings | llm | 是 |
| V5-014 | llm_fallback | start_screening | start_screening | llm | 是 |
| V5-015 | llm_fallback | explain_candidate | explain_candidate | llm | 是 |
| V5-016 | unknown | unknown | unknown | semantic_unknown | 是 |
| V5-017 | unknown | unknown | unknown | semantic_unknown | 是 |
| V5-018 | guardrail | unknown | unknown | guardrail | 是 |
| V5-019 | context | get_task_status | get_task_status | context | 是 |
| V5-020 | ambiguous | unknown | unknown | semantic_unknown | 是 |
