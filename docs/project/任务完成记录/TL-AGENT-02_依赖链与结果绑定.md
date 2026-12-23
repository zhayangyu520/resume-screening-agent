# 任务完成记录：TL-AGENT-02 计划依赖链与结构化结果绑定

> 负责人：杨英杰（自动开发窗口）
> 完成日期：2026-12-23
> 分支：feat/agent-plan-foundation
> 状态：Step 2 只读依赖链基础完成

## 1. 任务目标

在只读多意图计划基础上，支持步骤之间的结构化依赖和结果绑定：

1. 将 `get_rankings` 的候选人结果绑定给 `compare_candidates`；
2. 将指定名次候选人绑定给 `explain_candidate`；
3. 在计划步骤中记录 `depends_on` 与 `bindings`；
4. 依赖步骤失败时跳过后续步骤，并保留已成功步骤的结果；
5. 增加循环依赖、写工具、执行失败和绑定路径测试。

## 2. 完成内容

- `planner.py` 为比较步骤写入：
  - `candidate_codes[0] → $steps.s1.items[0].candidate_code`
  - `candidate_codes[1] → $steps.s1.items[1].candidate_code`
- `planner.py` 为“解释第二名”步骤写入：
  - `candidate_code → $steps.s1.items[1].candidate_code`
- `AgentPlanStep.bindings` 正式记录参数到步骤输出的绑定关系；
- `graph.py` 沿用递归解析器把 `$steps.*` 绑定为真实参数；
- 排名步骤失败时，后续比较步骤标记 `skipped`；
- 新增计划校验测试：写工具入只读计划被拒绝、循环依赖被拒绝。

## 3. 测试结果

```text
ruff check app tests alembic
pytest -q tests/test_agent_plan_execution.py tests/test_agent_plan_contracts.py tests/test_agent_graph.py tests/test_intent_router.py
```

结果：`47 passed in 4.48s`。

后端全量：

```text
ruff check app tests alembic && pytest -q
263 passed in 82.77s
```

类型检查：

```text
mypy app/agent/planner.py app/agent/plan_validator.py app/agent/graph.py app/agent/error_boundary.py app/agent/prompts app/services/agent.py app/schemas/agent_plan.py
Success: no issues found in 13 source files
```

## 4. 当前限制

1. 绑定仅覆盖排名 → 比较、排名 → 解释两类已知链路；
2. 尚未接入通用工具输出契约注册表；
3. 计划执行仍为串行，失败即停止后续步骤；
4. 多意图计划默认关闭；
5. 有限 ReAct、Prompt 运行时可配置版本和写操作挂起尚未实现。

## 5. 下一步

- Step 3：实现有限 ReAct 只读开放式分析；
- 接入 `agent-react-v1` 与 `agent-answer-v1` Prompt；
- 增加最大步数、重复调用、无进展和工具错误安全回答测试。
