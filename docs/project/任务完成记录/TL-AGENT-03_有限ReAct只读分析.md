# 任务完成记录：TL-AGENT-03 有限 ReAct 只读开放式分析

> 负责人：杨英杰（自动开发窗口）
> 完成日期：2026-12-23
> 分支：feat/agent-plan-foundation
> 状态：Step 3 首版只读有限 ReAct 完成，功能开关默认关闭

## 1. 任务目标

为开放式分析请求增加有限 ReAct 只读循环，并保证：

1. 只允许调用只读工具；
2. 最多 4 个决策步骤、最多 6 次工具调用；
3. 重复工具和相同参数调用必须停止；
4. 相同结果无新增信息时停止；
5. 工具异常不泄露堆栈和内部文本；
6. mock 模式使用确定性决策器，不消耗真实模型费用；
7. real 模式使用 `agent-react-v1` 决策和 `agent-answer-v1` 回答组织 Prompt；
8. 默认关闭，避免不可控影响既有 Agent 行为。

## 2. 完成内容

### 2.1 有限 ReAct 模块

新增 `backend/app/agent/react_loop.py`：

- `is_open_analysis_message()`：识别开放式分析请求并排除写操作；
- `ReactDecision`：只允许 `call_tool` 或 `finish`；
- `ReactAnswer`：结构化最终回答；
- `ReactObservation`：安全工具观察；
- mock 确定性决策器：按排名 → 比较/解释顺序执行；
- real LLM 决策器：使用 `agent-react-v1` Prompt 和严格 Pydantic 验证；
- real LLM 回答组织器：使用 `agent-answer-v1` Prompt，校验 evidence_ids 属于工具观察；
- 异常/非法输出时回退确定性安全模板。

### 2.2 边界控制

- 只读工具白名单；
- 写工具调用立即拒绝并返回 `write_tool_blocked`，进入 `waiting_confirmation`，不修改数据；
- 最大步骤数 `AGENT_REACT_MAX_STEPS=4`；
- 最大工具调用次数 `AGENT_REACT_MAX_TOOL_CALLS=6`；
- 相同工具 + 相同参数重复调用返回 `repeated_action`；
- 相同结构化结果重复返回 `no_progress`；
- 工具错误沿用 `execute_tool` 的瞬态重试、预算和安全错误结构；
- 工具异常文本不进入最终回答；
- `requires_confirmation=false`，不执行任何写操作。

### 2.3 LangGraph 集成

`graph.py` 新增第三条分支：

```text
classify_intent
  ├── single → 既有单意图流程
  ├── plan   → 只读多意图计划执行
  └── react  → run_react_analysis → END
```

新增状态字段 `react_decider`，允许测试注入决策器；服务默认不传入。

### 2.4 ReAct 事件时间线

- ReAct 每个步骤通过 `on_plan_event` 输出 `plan_created`、`plan_step_started`、`plan_step_completed`、`plan_step_failed` 和最终 `plan_completed/plan_partial/plan_failed` 事件；
- 事件均携带 `plan_id`，供前端和 SSE 展示。

### 2.5 配置

`.env.example` 和 `docker-compose.yml` 增加：

```text
AGENT_REACT_ENABLED=false
AGENT_REACT_MAX_STEPS=4
AGENT_REACT_MAX_TOOL_CALLS=6
```

## 3. 测试与验证

### 3.1 定向测试

```text
ruff check app tests alembic
pytest -q tests/test_agent_react_loop.py tests/test_agent_plan_execution.py tests/test_agent_graph.py tests/test_intent_router.py tests/test_agent_plan_contracts.py tests/test_prompt_registry.py
```

结果：`56 passed in 4.62s`。

### 3.2 后端全量

```text
ruff check app tests alembic && pytest -q
267 passed in 82.96s
```

### 3.3 类型检查

```text
mypy app/agent/react_loop.py app/agent/graph.py app/agent/planner.py app/agent/plan_validator.py app/agent/error_boundary.py app/agent/prompts app/services/agent.py app/schemas/agent_plan.py
Success: no issues found in 14 source files
```

覆盖测试：

1. mock 模式排名 → 比较两步分析；
2. 写工具调用被拒绝且不执行；
3. 重复调用自动停止；
4. 内部异常安全回答，不出现 Traceback、OperationalError 或路径。

## 4. 当前边界与限制

1. 有限 ReAct 默认关闭；
2. real 模式尚未用真实 DeepSeek 做费用冒烟，只验证了事件/诊断和 mock/注入决策器；
3. 真实 LLM 决策器使用全局请求预算，尚未接入单独 ReAct 熔断/并发闸门；
4. ReAct 写工具被拦截后已能返回确认交接信息，但是否执行后续确认仍由统一确认令牌流程负责；
5. `$steps` 绑定目前主要位于 Plan 路径，ReAct 参数由决策器自行给出；
6. 没有修改用户已有未提交文件。

## 5. 下一步

1. 对真实 DeepSeek 做小样本冒烟（需用户 API Key 和授权费用）；
2. 实现 Step 4：计划/ReAct 写操作挂起、确认令牌绑定 `plan_id/step_id` 与恢复；
3. 为 Prompt 版本增加运行时配置、灰度和回滚；
4. 补充真实 ReAct 评测集和前后对比报告。
