# 任务完成记录：TL-AGENT-04 计划写步骤挂起与确认令牌绑定

> 负责人：杨英杰（自动开发窗口）
> 完成日期：2026-12-23
> 分支：feat/agent-plan-foundation
> 状态：Step 4 首版完成（末尾单个写步骤暂停、确认后执行）

## 1. 任务目标

让只读多意图计划可以包含一个末尾写步骤，并保证：

1. 写步骤在执行前暂停为 `waiting_confirmation`；
2. 不经过确认令牌绝不执行写操作；
3. 确认令牌绑定 `plan_id` 和 `step_id`；
4. 只读步骤的结果可以绑定给写步骤；
5. 确认后执行一次写操作，并返回计划步骤信息；
6. 默认关闭写计划开关，保持既有行为。

## 2. 完成内容

### 2.1 计划包含可确认写步骤

- `planner.py` 增加 `CONFIRMABLE_WRITE_INTENT_TOOLS`；
- 写意图只能位于计划末尾，最多一个；
- `requires_confirmation=True`；
- `generate_interview_questions` 可以从 `get_rankings` 第一名绑定 `result_id`；
- 修正“第一名”被误解析为面试题数量的问题，默认仍为 6 道。

### 2.2 执行器挂起

`graph.py` 的 `execute_plan_node`：

- 只读步骤正常执行；
- 遇到写步骤时标记 `waiting_confirmation`；
- 返回 pending step 的工具和已解析参数；
- 不调用写工具执行器；
- 计划状态为 `waiting_confirmation`。

`compose_plan_answer_node` 返回：

- `requires_confirmation=True`；
- `tool_name` 和 `arguments`；
- `plan_id`、`step_id`；
- 安全提示“当前没有修改任何数据”。

### 2.3 确认令牌绑定

- `ConfirmationToken` 增加 `plan_id`、`step_id` 可空列；
- 新增 Alembic 迁移 `20261223_0005_confirmation_plan_binding.py`；
- `issue_confirmation`/`create_confirmation` 接收可选 plan_id/step_id；
- `PendingConfirmation`、SSE 公共事件和审计事件包含 plan_id/step_id；
- 确认执行后返回数据和消息包含计划步骤信息；
- 计划执行过程中追加 `plan_created`、`plan_step_started`、`plan_step_completed`、`plan_step_failed`、`plan_waiting_confirmation` 事件；
- 确认执行后追加 `plan_completed` 事件，并把计划步骤标记为 success、计划状态标记为 completed；
- 原有不带 plan_id/step_id 的确认流程保持兼容。

### 2.4 配置

```text
AGENT_PLAN_WRITES_ENABLED=false
```

仅当 `AGENT_MULTI_INTENT_PLAN_ENABLED=true` 且 `AGENT_PLAN_WRITES_ENABLED=true` 时，计划才允许包含末尾单个写步骤。

## 3. 测试结果

定向测试：

```text
ruff check app tests alembic
pytest -q tests/test_agent_plan_execution.py tests/test_agent_api.py::test_agent_plan_write_step_creates_plan_bound_confirmation tests/test_agent_api.py::test_agent_multi_intent_plan_api_returns_plan_and_trace tests/test_agent_plan_contracts.py
```

结果：`19 passed in 9.81s`（首次执行后修正 state 字段，再单独通过计划确认测试）。

后端全量：

```text
ruff check app tests alembic && pytest -q
273 passed in 83.30s
```

类型检查：

```text
mypy ... -> Success: no issues found in 8 source files
```

Alembic：

```text
20261223_0005 (head)
```

API 验证：

- 计划先执行排名查询；
- 写步骤返回 `waiting_confirmation`；
- 确认令牌记录真实 `plan_id` 和 `step_id`；
- 确认后生成面试题草稿；
- 响应数据返回对应 `plan_id` 和 `step_id`。

## 4. 当前限制

1. 写步骤只能是计划末尾，确认后不自动恢复后续多步；
2. 目前只支持一个写步骤；
3. 多意图计划与写计划开关默认关闭；
4. 前端计划展示尚未由本自动化修改，交由前端工作包；
5. 真实 DeepSeek ReAct 冒烟和运行时 Prompt 版本选择尚未完成。

## 5. 下一步

- 继续完成确认后的多步恢复状态持久化；
- 前端展示计划步骤与等待确认状态；
- Prompt 运行时版本配置、灰度、回滚；
- 真实 DeepSeek 费用冒烟。
