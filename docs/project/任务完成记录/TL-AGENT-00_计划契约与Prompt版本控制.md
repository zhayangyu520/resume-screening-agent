# 任务完成记录：TL-AGENT-00 Agent 计划契约、错误安全边界与 Prompt 版本控制基础

> 负责人：杨英杰（自动开发窗口）
> 完成日期：2026-12-23
> 分支：feat/agent-plan-foundation
> 状态：Step 0 与 Step 0.5 完成，等待后续步骤实现

## 1. 任务目标

为后续 Agent 多意图 Plan-and-Execute、有限 ReAct、Prompt 版本控制和写操作挂起确认建立基础契约：

1. 定义 AgentMode、PlanStatus、PlanStepStatus、AgentPlan、AgentPlanStep 和 AgentMessageResponse 扩展字段；
2. 建立统一错误安全边界，避免底层异常、SQL、堆栈或内部路径直接进入 LLM 或用户回答；
3. 建立 Prompt 注册表和内置 Prompt 目录，记录 Prompt ID、版本、输出 Schema 版本和哈希；
4. 将 Agent 路由 Prompt 从内联字符串迁移为版本化文件，并在分类结果和 Agent 事件中记录 `routing_prompt_version`；
5. 统一筛选任务快照中的简历 Prompt 版本为 `resume-extract-v1`。

## 2. 完成内容

### 2.1 Agent 计划契约

新增 `backend/app/schemas/agent_plan.py`：

- `AgentMode`：single / plan / react；
- `PlanStatus`：pending / running / waiting_confirmation / completed / partial / failed / cancelled；
- `PlanStepStatus`：pending / running / success / failed / skipped / waiting_confirmation；
- `AgentPlanStep`：步骤编号、意图、工具、参数、依赖、绑定、确认标记、状态、错误码、结果摘要、证据、耗时、重试次数；
- `AgentPlan`：计划编号、模式、原始消息、步骤列表、计划状态、停止原因、证据编号；
- `AgentErrorInfo`：稳定错误码、用户提示、是否可重试、步骤编号和 trace_id。

扩展 `AgentMessageResponse`：

- `mode` 默认 `single`；
- 可选 `plan`、`plan_status`、`trace_id`、`stop_reason`；
- 保持原有字段兼容。

### 2.2 错误安全边界

新增 `backend/app/agent/error_boundary.py`：

- 将异常和已知错误码转换为 `AgentErrorInfo`；
- 统一生成用户可读消息；
- 不把原始异常文本、Traceback、SQL、文件路径交给用户；
- 覆盖 transient_error、invalid_arguments、permission_denied、budget_exceeded、internal_error 等错误码。

同时修改 `tool_resilience.py`：

- `ValueError` 参数错误不再拼接原始异常字符串，改为稳定的用户可读提示。

### 2.3 Prompt 版本控制基础

新增 `backend/app/agent/prompts/`：

- `registry.py`：PromptSpec 注册、按版本读取、元数据和哈希；
- `agent_router_prompt.py`：`agent-router-v1`；
- `agent_planner_prompt.py`：`agent-planner-v1`；
- `agent_react_prompt.py`：`agent-react-v1`；
- `agent_answer_prompt.py`：`agent-answer-v1`；
- `catalog.py`：统一注册简历抽取、JD 解析和 Agent 四类 Prompt。

已注册 Prompt：

| Prompt ID | 版本 | 用途 |
|---|---|---|
| resume_extraction | resume-extract-v1 | 简历结构化抽取 |
| jd_parse | jd-parse-v1 | JD 解析 |
| agent_router | agent-router-v1 | Agent 意图路由 |
| agent_planner | agent-planner-v1 | 多意图计划生成 |
| agent_react | agent-react-v1 | 有限 ReAct 决策 |
| agent_answer | agent-answer-v1 | 基于工具结果的回答组织 |

### 2.4 运行时接入

- `intent_router.py` 使用版本化的 `agent_router_prompt.SYSTEM_PROMPT`，不再在路由文件中维护重复 Prompt 原文；
- `graph.classify_intent` 返回 `routing_prompt_version`；
- `services/agent.py` 将 `routing_prompt_version` 写入 Agent 消息事件；
- `screening_tasks.py` 中任务快照的 `prompt_version` 统一为 `resume-extract-v1`，避免与 `ResumeVersion.prompt_version` 口径不一致。

## 3. 测试与验证

测试环境：本地 Docker 镜像 `resume-screening-backend-test`，挂载 `backend`。

### 3.1 定向测试

命令：

```text
ruff check app tests alembic
pytest -q tests/test_agent_plan_contracts.py tests/test_prompt_registry.py tests/test_intent_router.py tests/test_agent_graph.py tests/test_tool_resilience.py tests/test_jobs_tasks_db.py tests/test_screening_runner.py
```

结果：

```text
All checks passed!
66 passed in 17.42s
```

### 3.2 后端全量测试

命令：

```text
ruff check app tests alembic
pytest -q
```

结果：

```text
All checks passed!
255 passed in 81.33s
```

### 3.3 类型检查

```text
mypy app/schemas/agent_plan.py app/agent/error_boundary.py app/agent/prompts app/agent/graph.py app/agent/intent_router.py app/services/agent.py
```

结果：

```text
Success: no issues found in 12 source files
```

## 4. 当前边界与风险

1. 当前只完成契约和 Prompt 注册表基础，尚未实现 Planner、Plan Executor 和有限 ReAct 主循环；
2. Prompt 注册表目前支持按 Prompt ID/版本读取，尚未实现环境变量运行时版本选择、灰度发布和回滚开关；
3. `routing_prompt_version` 已写入分类结果和 Agent 消息事件，后续还需要统一写入所有 LLM 调用审计；
4. `JobVersion` 暂未新增 `prompt_version` 数据库字段，JD Prompt 版本目前只在注册表和后续审计中记录；
5. 工作区中存在用户已有的未提交文件（`frontend/src/layout/AppLayout.tsx` 和文档），本任务未修改或提交它们。

## 5. 下一步

1. 提交并推送 `feat/agent-plan-foundation` 分支；
2. 实现 Step 1：只读多意图 Planner 与 Plan Executor；
3. 在 Step 1 中接入 Prompt 注册表的运行时版本选择和 Agent 事件元数据；
4. 继续实现 Step 2 的依赖链和结果绑定。
