# 2026-12-23 张淑涵：Agent 计划与有限 ReAct 前端展示任务说明

## 1. 任务目标

后端 Agent 多意图计划和有限 ReAct 已合并到 `main`，需要在 Agent 抽屉中展示：

- 当前执行模式：single / plan / react；
- 计划步骤列表；
- 每一步状态、耗时、重试次数、错误码和结果摘要；
- 等待人工确认的步骤；
- 确认卡片中的 `plan_id`、`step_id`；
- 不展示堆栈、SQL、内部异常或敏感信息。

本任务只修改 `frontend/`，不修改后端、数据库、Agent 图或确认令牌逻辑。

## 2. 后端已经提供的新契约

### 2.1 AgentResponse 新字段

`frontend/src/api/types.ts` 中扩展 `AgentResponse`：

```ts
export type AgentMode = 'single' | 'plan' | 'react';
export type PlanStatus =
  | 'pending'
  | 'running'
  | 'waiting_confirmation'
  | 'completed'
  | 'partial'
  | 'failed'
  | 'cancelled';
export type PlanStepStatus =
  | 'pending'
  | 'running'
  | 'success'
  | 'failed'
  | 'skipped'
  | 'waiting_confirmation';

export interface AgentPlanStep {
  step_id: string;
  intent: string;
  tool_name: string;
  arguments: Record<string, unknown>;
  depends_on: string[];
  bindings: Record<string, string>;
  requires_confirmation: boolean;
  status: PlanStepStatus;
  error_code?: string | null;
  result_summary?: string | null;
  evidence_ids: string[];
  duration_ms?: number | null;
  retry_count: number;
}

export interface AgentPlan {
  plan_id: string;
  mode: AgentMode;
  original_message: string;
  steps: AgentPlanStep[];
  status: PlanStatus;
  stop_reason?: string | null;
  evidence_ids: string[];
}
```

`AgentResponse` 增加：

```ts
mode?: AgentMode;
plan?: AgentPlan | null;
plan_status?: PlanStatus | null;
trace_id?: string | null;
stop_reason?: string | null;
```

`PendingConfirmation` 增加：

```ts
plan_id?: string | null;
step_id?: string | null;
```

兼容要求：后端旧响应可能没有 `mode`、`plan`、`plan_status`，前端必须按 `mode ?? 'single'` 处理，不能因缺失字段崩溃。

### 2.2 AgentThreadDetail 新字段

`GET /api/v1/agent/threads/{thread_id}` 的 `AgentThreadDetail` 新增：

```ts
latest_plan?: AgentPlan | null;
```

页面刷新或重新打开 Agent 抽屉时，优先用 `latest_plan` 恢复最近计划状态；没有该字段时回退为空计划。

### 2.3 SSE 事件

后端 Agent 事件可能包含：

```text
plan_created
plan_step_started
plan_step_completed
plan_step_failed
plan_step_waiting_confirmation
plan_waiting_confirmation
plan_completed
plan_partial
plan_failed
```

已有事件继续保留：

```text
agent_message
confirmation_required
tool_started
tool_completed
tool_failed
```

`agent_message` 的 SSE payload 也可能带：

```text
plan
plan_id
step_id
plan_status
stop_reason
mode
```

计划事件示例：

```json
{
  "plan_id": "PLAN-ABC123",
  "step_id": "s1",
  "tool_name": "get_rankings",
  "status": "success",
  "duration_ms": 35,
  "retry_count": 0,
  "evidence_ids": ["EVID-1"],
  "message": "已读取任务排名。"
}
```

## 3. 建议修改文件

优先修改：

```text
frontend/src/api/types.ts
frontend/src/features/agent/events.ts
frontend/src/features/agent/AgentDrawer.tsx
frontend/src/features/agent/useAgentStream.ts
```

可以新增：

```text
frontend/src/features/agent/PlanTimeline.tsx
frontend/src/features/agent/plan.ts
frontend/src/features/agent/plan.test.mjs
```

不要修改后端文件。

## 4. 前端展示要求

### 4.1 模式标记

顶部或消息区域显示：

```text
模式：单意图 / 多步计划 / 有限 ReAct
```

只有 `mode` 存在且不是 `single` 时显示强调标记。

### 4.2 计划步骤时间线

每一步显示：

```text
步骤编号：s1
工具：get_rankings
状态：等待 / 执行中 / 成功 / 失败 / 跳过 / 等待确认
耗时：35 ms
重试：0
错误码：invalid_arguments（仅当失败）
摘要：...
证据：EVID-1、EVID-2
```

状态颜色建议：

- `pending`：灰色；
- `running`：蓝色；
- `success`：绿色；
- `failed`：红色；
- `skipped`：灰色/删除线；
- `waiting_confirmation`：橙色。

### 4.3 等待确认

当 `plan_status === 'waiting_confirmation'` 或步骤状态为 `waiting_confirmation`：

- 继续复用现有 `ConfirmationCard`；
- 卡片显示 `plan_id`、`step_id`（若存在）；
- 不自动提交确认；
- 用户取消或确认后，继续按现有确认流程处理；
- 确认后处理 `agent_message` / `plan_completed` 事件更新步骤状态。

### 4.4 事件合并

`events.ts` 需要做最小兼容扩展：

- `agent_message` 携带 `plan` 时，将其保存为当前计划；
- `plan_created` 初始化计划与步骤；
- `plan_step_started/completed/failed/waiting_confirmation` 按 `plan_id + step_id` 更新对应步骤；
- `plan_completed/plan_partial/plan_failed` 更新计划状态；
- 重复事件不得造成步骤重复或状态回退；
- 旧响应没有计划字段时保持原行为。

## 5. 安全与体验边界

- 不展示 `Traceback`、SQL、内部路径、API Key、JWT；
- 失败步骤只显示 `result_summary` 或安全错误提示；
- 不把 `arguments` 中的敏感内容直接展示；
- 不把计划步骤当业务结果，最终业务结论仍以 `answer`、证据编号和结果页为准；
- 确认卡片仍必须由用户点击确认；
- 已有单意图聊天、上下文编辑、停止接收、错误重试功能不得回退。

## 6. 验证要求

真实执行：

```text
cd frontend
npm run lint
npm run build
```

如已有前端测试命令，一并执行并记录结果；至少补充以下测试：

1. 没有 `mode/plan` 的旧响应仍可正常渲染；
2. `plan_created` 后能显示步骤；
3. 步骤 started → completed 状态更新；
4. 步骤 failed 展示安全错误摘要；
5. waiting_confirmation 显示确认卡片；
6. 确认后步骤状态更新为 success；
7. 重复事件不重复渲染步骤。

需要在 Agent 抽屉中验证：

- 单意图请求仍正常；
- `查看任务状态并查看排名` 显示两步计划；
- `查看排名并为第一名生成面试题` 显示等待确认步骤；
- 等待确认前不会自动执行写操作；
- 页面刷新后，在现有接口能力范围内恢复最近会话状态；
- 前端控制台和页面不出现技术异常文本。

## 7. 交付要求

- 独立分支，建议 `feat/frontend-agent-plan-timeline`；
- 所有 Commit 信息使用中文；
- 创建 PR，不直接提交 `main`；
- 写 `docs/project/任务完成记录/` 或日报时只记录真实执行结果；
- 不写答辩文档；
- 完成后汇报修改文件、测试命令、测试结果和未完成项。

## 8. 给执行 AI 的提示词

```text
你现在负责 resume-screening-agent 的前端增量任务：在 Agent 抽屉中展示后端新增的多意图计划和有限 ReAct 执行时间线。

先阅读：
- frontend/src/api/types.ts
- frontend/src/features/agent/events.ts
- frontend/src/features/agent/AgentDrawer.tsx
- frontend/src/features/agent/useAgentStream.ts
- docs/handoff/2026-12-23_张淑涵_Agent计划与ReAct前端任务说明.md

后端已提供：
- AgentResponse.mode: single/plan/react
- AgentResponse.plan、plan_status、trace_id、stop_reason
- AgentPlanStep 的 status、duration_ms、retry_count、error_code、result_summary、evidence_ids
- PendingConfirmation.plan_id/step_id
- SSE 事件 plan_created、plan_step_started、plan_step_completed、plan_step_failed、plan_step_waiting_confirmation、plan_waiting_confirmation、plan_completed/plan_partial/plan_failed

你的任务：
1. 在 types.ts 增加对应类型，并保持旧响应可选字段兼容；
2. 在 events.ts 合并计划事件，按 plan_id+step_id 更新步骤，不重复、不回退；
3. 在 AgentDrawer 中增加模式标记和计划步骤时间线；
4. 复用现有 ConfirmationCard 处理 waiting_confirmation，显示 plan_id/step_id；
5. 不显示堆栈、SQL、内部路径、API Key 或敏感参数；
6. 不修改 backend/、数据库和核心 Agent 逻辑；
7. 运行前端 lint、build 和相关测试，记录真实输出；
8. 使用中文 Commit，独立分支并创建 PR，不直接提交 main。
```
