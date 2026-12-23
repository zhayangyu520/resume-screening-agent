# 任务完成记录：TL-AGENT-01 只读多意图 Plan-and-Execute

> 负责人：杨英杰（自动开发窗口）
> 完成日期：2026-12-23
> 分支：feat/agent-plan-foundation
> 状态：Step 1 只读多意图基础完成，功能开关默认关闭

## 1. 任务目标

在保留原单意图 Agent 行为的前提下，为 Agent 接入只读多意图计划能力：

1. 识别多个只读意图；
2. 生成顺序计划；
3. 校验工具白名单、参数、权限、依赖和步骤上限；
4. 按顺序执行只读工具；
5. 支持排名结果绑定到候选人比较步骤；
6. 返回结构化计划步骤、状态和汇总回答；
7. 通过默认关闭的功能开关保护既有 53/33/5/20/10 回归集。

## 2. 完成内容

### 2.1 多意图识别

新增功能开关：

```text
AGENT_MULTI_INTENT_PLAN_ENABLED=false
AGENT_PLAN_MAX_STEPS=3
```

开启后，识别到多个强意图且包含“并/并且/然后/再/同时/顺便/另外/以及”等连接词时：

- 全部为只读意图且步骤数不超过上限：进入计划路径；
- 含写操作意图：仍返回混合意图澄清，不自动执行写操作；
- 开关关闭：保持原有单意图/澄清行为。

### 2.2 计划生成与校验

新增 `backend/app/agent/planner.py`：

- `READ_ONLY_INTENT_TOOLS` 只读意图工具映射；
- `WRITE_INTENTS` 写意图集合；
- `build_read_only_plan()` 生成 `AgentPlan`；
- 排名步骤之后自动为 `compare_candidates` 绑定前两名；
- 排名步骤之后根据“第一名/第二名”为 `explain_candidate` 绑定候选人；
- 支持 `$steps.s1.items[0].candidate_code` 形式的参数引用。

新增 `backend/app/agent/plan_validator.py`：

- 步骤数上限；
- 步骤编号唯一；
- 工具存在且在只读白名单；
- 必填参数检查；
- 依赖存在；
- 循环依赖检测；
- `get_audit_log` 角色权限检查。

### 2.3 LangGraph 分支

修改 `backend/app/agent/graph.py`：

- `classify_intent` 返回 `mode` 和 `detected_intents`；
- 新增 `build_plan` 节点；
- 新增 `execute_plan` 节点；
- 新增 `compose_plan_answer` 节点；
- 通过条件边保留 `single` 路径并增加 `plan` 路径；
- 计划步骤逐项执行，复用现有 `validate_arguments`、`execute_tool`、工具重试和回调轨迹；
- 步骤失败时标记后续步骤 `skipped`，返回部分完成结果；
- 最终回答由步骤摘要组成，不泄露内部异常。

### 2.4 API 响应与配置

- Agent 响应支持 `mode`、`plan`、`plan_status`、`trace_id`、`stop_reason`；
- `services/agent.py` 能解析计划字典并写入 Agent 事件；
- `.env.example` 和 `docker-compose.yml` 增加多意图计划开关与最大步骤数；
- API 层新增真实多意图计划测试。

## 3. 测试与验证

### 3.1 定向测试

```text
ruff check app tests alembic
pytest -q tests/test_agent_plan_execution.py tests/test_agent_plan_contracts.py tests/test_prompt_registry.py tests/test_agent_graph.py tests/test_intent_router.py tests/test_tool_resilience.py
```

结果：

```text
59 passed in 4.63s
```

### 3.2 API 集成测试

```text
pytest -q tests/test_agent_api.py::test_agent_multi_intent_plan_api_returns_plan_and_trace tests/test_agent_plan_execution.py
```

结果：

```text
5 passed in 5.88s
```

### 3.3 后端全量

```text
ruff check app tests alembic
pytest -q
```

结果：

```text
All checks passed!
260 passed in 81.52s
```

### 3.4 类型检查

```text
mypy app/agent/planner.py app/agent/plan_validator.py app/agent/graph.py app/agent/error_boundary.py app/agent/prompts app/services/agent.py app/schemas/agent_plan.py
```

结果：

```text
Success: no issues found in 13 source files
```

## 4. 当前边界与风险

1. 多意图计划开关默认关闭，避免改变既有 53 条 Agent 回归、20 条路由集和混合意图澄清行为；
2. 当前只支持只读计划，写操作不会进入计划执行，必须等待 Step 4；
3. 计划的参数抽取仍使用现有规则，尚未接入 LLM Planner；
4. 计划执行目前为串行，不支持并行步骤；
5. `explain_candidate` 的“第一名/第二名”绑定基于当前消息中的简单序数规则，复杂表达还需要 LLM Planner 或更完整绑定；
6. 尚未实现有限 ReAct 和 Prompt 版本配置化选择；
7. 工作区用户已有修改 `frontend/src/layout/AppLayout.tsx` 和未跟踪文档未被修改或提交。

## 5. 下一步

1. 实现 Step 2 的依赖链补全：更多步骤输出契约、复杂绑定和失败传播测试；
2. 接入 LLM Planner Prompt `agent-planner-v1`，仅在规则规划无法确定时兜底；
3. 实现 Step 3 有限 ReAct 只读循环；
4. 实现 Prompt 运行时可配置版本、灰度和回滚。
