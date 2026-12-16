# WP-10 Agent 聊天和轨迹 UI：后端联调与 AI 执行说明

> 交接对象：靳尧玮（WP-10 负责人）  
> 主分支基线：`d4f1731`（WP-06 已合并，Agent 后端 TL-05-01/02/03 已完成）  
> 适用形式：将本文末尾“给 AI 的完整提示词”连同本文件一起交给开发 AI。

## 1. 本文用途

本文件只说明 WP-10 如何接入**已经完成并在 main 上的 Agent 后端**，避免前端 AI 重新发明接口、跳过人工确认或使用旧的 `THREAD-DEMO` 占位。

WP-10 必须实现：

- Agent 右侧聊天抽屉；
- 当前页面上下文提示；
- 多轮对话；
- 工具调用轨迹；
- 页面刷新后的历史恢复；
- SSE 实时事件；
- 写操作确认卡片和确认执行；
- 错误、断线和空状态处理。

WP-10 不修改后端、不修改 LangGraph、不新增数据库表、不修改共享契约。

## 2. 当前已具备的前端基础（WP-06 已合并）

主分支已经包含：

- `frontend/src/api/client.ts`：Axios 自动附带 `Authorization: Bearer <access_token>`；401 单飞刷新并重试一次；
- `frontend/src/api/session.ts`：JWT 和当前用户保存于 `sessionStorage`，不使用 `localStorage`；
- `frontend/src/api/auth.ts`：登录、退出、恢复登录态和主动刷新；
- `frontend/src/components/AuthGuard.tsx`：未登录跳转 `/login`，F5 后调用 `/auth/me` 恢复；
- `frontend/src/api/sse.ts`：已提供 `connectAgentEvents` 基础封装；
- `frontend/src/api/types.ts`：已有登录、用户和基础 Agent 响应类型；
- `frontend/src/layout/AgentDrawer.tsx`：目前仍是旧占位实现，URL 写死为 `/agent/threads/THREAD-DEMO/messages`，缺少上下文、历史恢复、SSE 和确认卡片。

WP-06 的 `apiClient` 已经自动附带 Bearer Token，**WP-10 不需要再手动读取或拼接 Authorization 头**。

`frontend/src/api/sse.ts` 已有：

```ts
connectAgentEvents(threadId: string, callbacks: SseCallbacks): SseConnection
```

它已经会从 `session.ts` 读取 Access Token。但当前没有 `after_id` 参数，WP-10 需要做**向后兼容的增量扩展**：

```ts
connectAgentEvents(threadId, callbacks, afterId?: number)
```

当 `afterId` 存在时，请求：

```text
/agent/threads/{threadId}/events?after_id={afterId}
```

不要破坏 `connectAgentEvents(threadId, callbacks)` 原有调用方式。

## 3. 后端接口总览

所有接口前缀：`/api/v1`。  
所有 Agent 接口都要求登录；线程只能由创建它的用户访问，否则返回 404。

```text
POST /agent/threads
GET  /agent/threads/{thread_id}
POST /agent/threads/{thread_id}/messages
GET  /agent/threads/{thread_id}/events
POST /agent/confirmations
POST /agent/confirmations/{token}/execute
```

### 3.1 创建会话

```text
POST /api/v1/agent/threads
Authorization: Bearer <access_token>
```

响应（201）：

```json
{
  "thread_id": "THREAD-xxxxxxxxxxxx"
}
```

要求：

- 不要继续使用 `THREAD-DEMO`；
- 每次创建新会话都使用后端返回的真实 `thread_id`；
- 可以将 `thread_id` 存入 `sessionStorage` 以便刷新恢复，但不要使用 `localStorage`。

### 3.2 恢复线程历史

```text
GET /api/v1/agent/threads/{thread_id}?message_limit=50&tool_limit=50
Authorization: Bearer <access_token>
```

返回：

```json
{
  "thread_id": "THREAD-xxxxxxxxxxxx",
  "status": "active",
  "context": {
    "job_id": "JOB-xxxx",
    "task_id": "TASK-xxxx",
    "candidate_code": "CAND-xxxx"
  },
  "created_at": "2026-12-15T08:00:00",
  "updated_at": "2026-12-15T08:05:00",
  "latest_event_id": 13,
  "messages": [
    {
      "message_code": "MSG-1",
      "role": "user",
      "content": "这个任务前 3 名是谁",
      "intent": null,
      "tool_name": null,
      "created_at": "2026-12-15T08:00:01"
    },
    {
      "message_code": "MSG-2",
      "role": "assistant",
      "content": "任务 TASK-xxxx 的结果：...",
      "intent": "query_rankings",
      "tool_name": "get_rankings",
      "created_at": "2026-12-15T08:00:02"
    }
  ],
  "tool_invocations": [
    {
      "invocation_code": "TOOL-1",
      "tool_name": "get_rankings",
      "arguments_masked": {
        "task_id": "TASK-xxxx",
        "limit": 3
      },
      "result_masked": {
        "success": true,
        "status": "success",
        "message": "任务 TASK-xxxx 共 1 条结果，本次返回 1 条。",
        "evidence_ids": ["EVID-1"],
        "data_keys": ["items", "page", "page_size", "task_id", "total"]
      },
      "status": "success",
      "duration_ms": 12,
      "error_code": null,
      "created_at": "2026-12-15T08:00:02"
    }
  ],
  "latest_confirmation": {
    "confirmation_id": "CONF-1",
    "action": "start_screening",
    "arguments": {
      "job_code": "JOB-xxxx",
      "job_version_no": 1,
      "batch_code": "BATCH-xxxx",
      "weight_profile_id": "weights-v1",
      "idempotency_key": "agent-xxxxxxxxxxxxxxxx"
    },
    "summary": "为岗位 JOB-xxxx v1 创建筛选任务。",
    "impact": "将新增一条 queued 筛选任务并写入任务快照。",
    "reversible": false,
    "expires_at": "2026-12-15T08:05:00+00:00",
    "status": "pending"
  }
}
```

`latest_confirmation.status`：

- `pending`：尚未使用且未过期；
- `expired`：已过期；
- `used`：已成功执行。

注意：历史接口**不返回原始确认令牌**。如果页面刷新后需要重新确认，必须使用 `latest_confirmation.action` 和 `latest_confirmation.arguments` 重新调用 `POST /agent/confirmations` 获取新令牌。

### 3.3 发送消息

```text
POST /api/v1/agent/threads/{thread_id}/messages
Authorization: Bearer <access_token>
Content-Type: application/json
```

请求体：

```json
{
  "message": "这个任务前 3 名是谁",
  "context": {
    "job_id": "JOB-xxxx",
    "task_id": "TASK-xxxx",
    "candidate_code": "CAND-xxxx",
    "batch_code": "BATCH-xxxx",
    "job_version_no": 1,
    "weight_profile_id": "weights-v1"
  }
}
```

所有 `context` 字段都是可选的；如果当前页面只有岗位或任务，只传已有字段即可。字段含义：

- `job_id`：业务编码 `JOB-xxxx`，不是数据库自增 ID；
- `task_id`：业务编码 `TASK-xxxx`；
- `candidate_code`：业务编码 `CAND-xxxx`；
- `batch_code`：业务编码 `BATCH-xxxx`；
- `job_version_no`：正整数 JD 版本号；
- `weight_profile_id`：权重配置编码，例如 `weights-v1`。

响应（200）：

```json
{
  "thread_id": "THREAD-xxxxxxxxxxxx",
  "intent": "start_screening",
  "answer": "工具 start_screening 需要人工确认：...",
  "tool_name": "start_screening",
  "requires_confirmation": true,
  "evidence_ids": [],
  "pending_confirmation": {
    "action": "start_screening",
    "arguments": {
      "job_code": "JOB-xxxx",
      "job_version_no": 1,
      "batch_code": "BATCH-xxxx",
      "weight_profile_id": "weights-v1",
      "idempotency_key": "agent-xxxxxxxxxxxxxxxx"
    },
    "summary": "为岗位 JOB-xxxx v1 创建筛选任务。",
    "impact": "将新增一条 queued 筛选任务并写入任务快照。",
    "reversible": false,
    "confirmation_token": "CONF-...",
    "expires_at": "2026-12-15T08:05:00+00:00"
  }
}
```

判断规则：

- `requires_confirmation=false`：普通只读查询，直接展示回答和工具轨迹；
- `requires_confirmation=true` 且 `pending_confirmation` 非空：展示确认卡片；
- `requires_confirmation=true` 且 `pending_confirmation=null`：说明写操作参数不完整或执行器尚未接入；展示 `answer`，**不要显示确认按钮**；
- 当前只有 `start_screening` 有真实执行器；`resolve_unknown`、`manual_reorder`、`generate_interview_questions`、`generate_comment_draft` 会进入“尚未接入执行器”分支，不要伪造成功。

### 3.4 Agent SSE 事件流

```text
GET /api/v1/agent/threads/{thread_id}/events?after_id=0
Authorization: Bearer <access_token>
Accept: text/event-stream
```

说明：

- 需要登录且线程属于当前用户；
- `after_id` 是可选事件游标，只返回 `id > after_id` 的事件；
- 也支持 `Last-Event-ID` 请求头；
- 不传游标时，后端从线程当前最新事件之后开始推送；
- 当前前端 `connectAgentEvents` 没有 `afterId` 参数，WP-10 需要给 `frontend/src/api/sse.ts` 增加可选参数；
- SSE 帧包含 `id`、`event`、`data` 三个字段；
- 空闲时每 15 秒发送 `: ping` 心跳。

事件类型与载荷：

```json
{
  "event": "tool_started",
  "data": {
    "invocation_id": 1,
    "tool_name": "get_rankings",
    "arguments": {
      "task_id": "TASK-xxxx",
      "limit": 3
    }
  }
}
```

```json
{
  "event": "tool_completed",
  "data": {
    "invocation_id": 1,
    "tool_name": "get_rankings",
    "status": "success",
    "duration_ms": 12,
    "task_id": "TASK-xxxx",
    "evidence_ids": ["EVID-1"],
    "message": "任务 TASK-xxxx 共 1 条结果，本次返回 1 条。"
  }
}
```

```json
{
  "event": "tool_failed",
  "data": {
    "invocation_id": 2,
    "tool_name": "get_candidate_detail",
    "status": "failed",
    "duration_ms": 5,
    "message": "候选人结果不存在"
  }
}
```

```json
{
  "event": "confirmation_required",
  "data": {
    "confirmation_id": "CONF-1",
    "action": "start_screening",
    "arguments": {
      "job_code": "JOB-xxxx",
      "job_version_no": 1,
      "batch_code": "BATCH-xxxx",
      "weight_profile_id": "weights-v1",
      "idempotency_key": "agent-xxxxxxxxxxxxxxxx"
    },
    "expires_at": "2026-12-15T08:05:00+00:00",
    "summary": "为岗位 JOB-xxxx v1 创建筛选任务。",
    "impact": "将新增一条 queued 筛选任务并写入任务快照。",
    "reversible": false
  }
}
```

```json
{
  "event": "agent_message",
  "data": {
    "message_id": 2,
    "role": "assistant",
    "content": "任务 TASK-xxxx 的结果：...",
    "intent": "query_rankings",
    "tool_name": "get_rankings",
    "requires_confirmation": false,
    "evidence_ids": ["EVID-1"],
    "confirmation": null
  }
}
```

历史去重映射：

- SSE `agent_message.message_id` 对应历史接口 `message_code = "MSG-" + message_id`；
- SSE `tool_started/tool_completed/tool_failed.invocation_id` 对应历史接口 `invocation_code = "TOOL-" + invocation_id`；
- SSE `confirmation_required.confirmation_id` 对应历史接口 `latest_confirmation.confirmation_id`；
- SSE 中不包含原始 `confirmation_token`，原始令牌只在创建确认时的响应中出现。

### 3.5 重新创建确认令牌

```text
POST /api/v1/agent/confirmations
Authorization: Bearer <access_token>
Content-Type: application/json
```

请求体：

```json
{
  "thread_id": "THREAD-xxxxxxxxxxxx",
  "action": "start_screening",
  "arguments": {
    "job_code": "JOB-xxxx",
    "job_version_no": 1,
    "batch_code": "BATCH-xxxx",
    "weight_profile_id": "weights-v1"
  }
}
```

响应（200）：

```json
{
  "confirmation_token": "CONF-...",
  "action": "start_screening",
  "arguments": {
    "job_code": "JOB-xxxx",
    "job_version_no": 1,
    "batch_code": "BATCH-xxxx",
    "weight_profile_id": "weights-v1",
    "idempotency_key": "agent-xxxxxxxxxxxxxxxx"
  },
  "summary": "为岗位 JOB-xxxx v1 创建筛选任务。",
  "impact": "将新增一条 queued 筛选任务并写入任务快照。",
  "reversible": false,
  "expires_at": "2026-12-15T08:05:00+00:00"
}
```

只有用户明确点击“重新确认/生成确认令牌”后才调用；不要自动确认。

### 3.6 执行确认

```text
POST /api/v1/agent/confirmations/{token}/execute
Authorization: Bearer <access_token>
Content-Type: application/json
```

请求体必须回传创建令牌时返回的规范化 `arguments`：

```json
{
  "arguments": {
    "job_code": "JOB-xxxx",
    "job_version_no": 1,
    "batch_code": "BATCH-xxxx",
    "weight_profile_id": "weights-v1",
    "idempotency_key": "agent-xxxxxxxxxxxxxxxx"
  }
}
```

响应（200）：

```json
{
  "success": true,
  "action": "start_screening",
  "task_id": "TASK-xxxxxxxxxxxx",
  "status": "success",
  "message": "已确认并创建筛选任务 TASK-xxxxxxxxxxxx，当前状态为 queued。",
  "data": {
    "task_id": "TASK-xxxxxxxxxxxx",
    "status": "queued",
    "progress": 0.0,
    "snapshot": {
      "job_version_id": "JOB-xxxx:v1",
      "resume_batch_id": "BATCH-xxxx",
      "model_version": "deepseek-chat",
      "prompt_version": "v1",
      "rule_version": "rules-v1",
      "weight_version": "weights-v1",
      "input_hash": "..."
    }
  }
}
```

常见错误：

| 状态码 | 含义 |
|---|---|
| 403 | 当前角色无权执行写操作 |
| 404 | 确认令牌无效或线程不存在 |
| 409 | 令牌已使用、过期、参数不一致或写操作尚未接入 |

## 4. 必须新增或扩展的前端类型

在 `frontend/src/api/types.ts` 增加/扩展：

```ts
export interface AgentContext {
  job_id?: string | null;
  task_id?: string | null;
  candidate_code?: string | null;
  batch_code?: string | null;
  job_version_no?: number | null;
  weight_profile_id?: string | null;
}

export interface PendingConfirmation {
  action: string;
  arguments: Record<string, unknown>;
  summary: string;
  impact: string;
  reversible: boolean;
  confirmation_token?: string | null;
  expires_at?: string | null;
}

export interface AgentResponse {
  thread_id: string;
  intent: string;
  answer: string;
  tool_name?: string;
  requires_confirmation: boolean;
  evidence_ids: string[];
  pending_confirmation?: PendingConfirmation | null;
}
```

历史恢复类型必须覆盖：

- `AgentThreadDetail`
- `AgentMessageHistoryItem`
- `AgentToolInvocationHistoryItem`
- `AgentConfirmationHistoryItem`
- 确认创建和执行响应。

## 5. 页面刷新与会话生命周期

推荐流程：

```text
Agent 抽屉打开 / 页面刷新
  ↓
检查 sessionStorage 中是否有当前 tab 的 thread_id
  ├── 有：
  │     → GET /agent/threads/{thread_id}
  │     → 成功：恢复 context、messages、tool_invocations、latest_confirmation
  │     → 用 detail.latest_event_id 作为 afterId 连接 SSE
  │     → 失败 404：清除旧 thread_id，重新创建线程
  └── 没有：
        → POST /agent/threads
        → 将 thread_id 写入 sessionStorage
        → 连接 SSE（afterId=0 或建立连接后再发送消息）
```

要求：

- 线程 ID 建议使用 `sessionStorage`，不使用 `localStorage`；
- 页面刷新后必须恢复历史消息和工具轨迹，不能只显示一句“会话已丢失”；
- 连接 SSE 时使用 `after_id=detail.latest_event_id`，避免重复显示历史消息；
- 当 SSE 断开时，重新调用 `GET /agent/threads/{thread_id}`，再用最新 `latest_event_id` 重连；
- 同一标签页可以保留当前线程；不做跨浏览器、跨设备长期记忆。

## 6. 页面上下文

当前页面可以传入的字段：

```text
/jobs/:jobId           → job_id
/results/:taskId       → task_id
/candidates/:code      → candidate_code
/uploads               → job_id / batch_code（如果页面已有）
```

规则：

- `job_id` 必须是 `JOB-xxxx`；
- `task_id` 必须是 `TASK-xxxx`；
- `candidate_code` 必须是 `CAND-xxxx`；
- 不要把数据库自增 ID 传给 Agent；
- 页面变化时更新上下文栏，但不要自动清空当前对话；
- 用户可以在发送消息时看到当前上下文标签。

## 7. 状态机建议

```text
idle
  → thinking（POST message 进行中）
  → calling_tool（收到 tool_started）
  → waiting_confirmation（收到 confirmation_required 或 pending_confirmation）
  → completed（收到 agent_message 或确认执行成功）
  → failed（tool_failed 或请求错误）
  → stopped（用户断开 SSE / 停止展示）
```

注意：后端目前没有“取消正在执行的 Agent 请求”接口。停止按钮只能停止前端流式连接和更新状态，不能声称已取消后端任务。

## 8. 写操作确认卡片

卡片必须显示：

- 动作名称：`pending_confirmation.action`；
- 摘要：`summary`；
- 影响范围：`impact`；
- 是否可撤销：`reversible`；
- 过期时间：`expires_at`；
- 参数摘要：`arguments`（不显示原始令牌到 URL）。

操作：

```text
用户点击确认
  → POST /agent/confirmations/{confirmation_token}/execute
  → body: { arguments: pending_confirmation.arguments }
  → 成功后刷新线程历史或等待 SSE tool_completed / agent_message
```

错误处理：

- 409 过期：提示“确认已过期”，调用 `GET /agent/threads/{thread_id}` 刷新状态；
- 409 已使用：刷新历史，禁用旧确认按钮；
- 409 参数不一致：不要重试篡改参数，重新发起确认；
- `pending_confirmation` 为空：不显示确认按钮，只显示 `answer`。

页面刷新后如果 `latest_confirmation.status` 为 `pending` 或 `expired`：

```text
用户点击“重新确认”
  → POST /agent/confirmations
  → 传入 thread_id、action、arguments
  → 获得新 confirmation_token
  → 用户再次明确确认后才调用 execute
```

绝对不能在页面加载时自动执行确认。

## 9. 严格禁止事项

- 禁止继续请求 `/agent/threads/THREAD-DEMO/messages`；
- 禁止修改 `backend/`、`docker-compose.yml`、数据库迁移或 `docs/architecture/CONTRACTS.md`；
- 禁止在前端硬编码演示密码或凭据；
- 禁止把 JWT 或 `confirmation_token` 写入 `localStorage`、URL、console 或错误提示；
- 禁止展示模型隐藏思维链；
- 禁止展示完整联系方式、姓名、年龄、性别、籍贯；
- 禁止绕过确认令牌直接调用写接口；
- 禁止把 `requires_confirmation=true` 但 `pending_confirmation=null` 当作可执行确认；
- 禁止删除其他工作包页面；
- 禁止直接向 `main` 推送；使用自己的分支并创建 PR。

## 10. 允许修改的文件范围

建议目录：

```text
frontend/src/features/agent/
  AgentDrawer.tsx
  AgentContextBar.tsx
  ChatMessage.tsx
  ToolTraceItem.tsx
  ConfirmationCard.tsx
  AgentErrorState.tsx
  useAgentStream.ts
```

允许的必要增量：

```text
frontend/src/api/types.ts      增加 Agent 历史/确认类型
frontend/src/api/sse.ts        为 connectAgentEvents 增加可选 afterId
frontend/src/layout/AppLayout.tsx  仅调整 AgentDrawer 引用（如移动组件）
```

`frontend/src/layout/AgentDrawer.tsx` 当前是旧占位组件，可以替换为接入真实接口的组件，或将新组件从 `features/agent` 导出并更新引用。

## 11. 测试和验收

执行：

```text
cd frontend
npm ci
npm run lint
npm run build
```

人工联调必须验证：

1. 登录 recruiter 后打开 Agent 抽屉；
2. 首次打开调用 `POST /agent/threads`，不再出现 `THREAD-DEMO`；
3. 发送“搜索岗位”，看到工具轨迹 `search_jobs` 和回答；
4. 携带 job/batch/version/weights 上下文发送“帮我筛选这批简历”，显示确认卡片；
5. 点击确认后调用 execute，展示 `TASK-xxxx` 创建结果；
6. 再次确认同一个令牌被拒绝，页面显示已使用/过期状态；
7. 刷新页面后调用 `GET /agent/threads/{thread_id}`，历史消息、工具轨迹和最近确认卡片恢复；
8. SSE 断开后重连不重复历史消息；
9. 未登录访问 Agent 页面跳转 `/login`；
10. 页面控制台、URL、localStorage、错误提示中不出现 Token 或确认令牌。

验收标准：

- Agent 抽屉支持多轮对话；
- 页面上下文可见；
- 工具调用轨迹可见；
- SSE 正常接收 `tool_started` / `tool_completed` / `tool_failed` / `confirmation_required` / `agent_message`；
- 写操作必须经过确认卡片和确认令牌；
- 刷新页面后能够恢复历史；
- `npm run lint`、`npm run build` 通过；
- 不修改后端和共享契约。

## 12. 交付要求

- 在独立分支开发；
- 所有 Commit 使用中文说明；
- 创建 PR，不直接提交 `main`；
- 写 `docs/project/任务完成记录/WP-10_完成记录.md`；
- 写当天日报 `docs/project/日报/YYYY-MM-DD_靳尧玮.md`；
- 记录真实执行的 lint/build 输出和未解决问题；
- 完成后在群里反馈分支、PR、测试输出和需要联调的事项。

---

## 13. 给 AI 的完整提示词

> 你是本项目 WP-10“Agent 聊天和轨迹 UI”的开发助手。请先阅读以下文件，不要先改代码：
>
> 1. `docs/handoff/WP-10_Agent_UI_后端联调说明.md`（本文）
> 2. `docs/architecture/CONTRACTS.md` 中 Agent 和 SSE 部分
> 3. `frontend/src/api/client.ts`、`frontend/src/api/session.ts`、`frontend/src/api/sse.ts`、`frontend/src/api/types.ts`
> 4. `frontend/src/layout/AgentDrawer.tsx`、`frontend/src/layout/AppLayout.tsx`
>
> 先复述以下内容并等待确认：
>
> - 六个后端接口及各自请求/响应；
> - `pending_confirmation`、确认令牌和 `latest_confirmation` 的区别；
> - Agent SSE 五类事件及去重映射；
> - 页面刷新恢复顺序；
> - 禁止事项和允许修改的文件范围。
>
> 确认后按以下顺序实现：
>
> 1. 在 `frontend/src/api/types.ts` 增加 Agent 上下文、历史恢复、确认令牌类型，并给 `AgentResponse` 增加可选 `pending_confirmation`；
> 2. 在 `frontend/src/api/sse.ts` 向后兼容地增加可选 `afterId` 参数，调用 `/agent/threads/{id}/events?after_id=...`；
> 3. 实现 `features/agent/useAgentStream.ts`：创建/恢复线程、连接 SSE、重连后重新获取历史、按 `message_id`/`invocation_id`/`confirmation_id` 去重；
> 4. 实现 `AgentContextBar`、`ChatMessage`、`ToolTraceItem`、`ConfirmationCard`、`AgentErrorState`；
> 5. 替换或重构 `AgentDrawer.tsx`：页面刷新后先 `GET /agent/threads/{thread_id}` 恢复历史，再连接 SSE；首次使用调用 `POST /agent/threads`，禁止使用 `THREAD-DEMO`；
> 6. 发送消息时携带当前页面上下文；收到 `pending_confirmation` 显示确认卡片，用户明确确认后调用 `/agent/confirmations/{token}/execute`；
> 7. 处理 401、403、404、409、网络错误、SSE 断开和确认过期；不要把 JWT 或确认令牌写入 console、URL、localStorage 或错误提示；
> 8. 不修改后端、Docker、数据库迁移和共享契约；不展示思维链和敏感个人信息；不绕过确认直接写数据；
> 9. 运行 `cd frontend && npm ci && npm run lint && npm run build`，反馈真实输出；
> 10. 写 `WP-10_完成记录.md` 和当天日报，使用中文 Commit，创建 PR，不直接推 main。
>
> 每个实现块完成后，先说明修改了哪些文件、每个文件负责什么、验证了什么，再继续下一块。遇到不确定的契约先问，不要自行猜测 API 路径或字段。