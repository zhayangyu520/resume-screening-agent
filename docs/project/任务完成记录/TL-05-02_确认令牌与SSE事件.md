# 任务完成记录：TL-05-02 Agent 确认令牌与 SSE 事件

> 负责人：杨英杰  
> 完成日期：2026-12-15  
> 分支：main  
> Commit Hash：`73318e4`  
> PR：课程项目主分支评审

## 1. 任务目标

在 TL-05-01 的 Agent 会话与只读工具基础上，补齐两个关键能力：

1. **写操作确认闭环**：任何写操作都必须先获得 5 分钟有效、单次使用、参数哈希绑定的一次性确认令牌，校验通过后才能执行；
2. **Agent SSE 事件流**：按顺序推送 `tool_started`、`tool_completed`、`tool_failed`、`confirmation_required`、`agent_message` 事件，支持断线重连和游标回放。

当前真正接入执行器的写工具只有 `start_screening`；其他写工具必须明确返回“尚未接入执行器”，不能伪造成功。

## 2. 完成内容

### 2.1 确认令牌基础

- 新增确认令牌 Schema：
  - `PendingConfirmation`
  - `ConfirmationCreateRequest`
  - `ConfirmationIssueResponse`
  - `ConfirmationExecuteRequest`
  - `ConfirmationExecuteResponse`
- `AgentContext` 增加可选字段：
  - `batch_code`
  - `job_version_no`
  - `weight_profile_id`
- 新增 `services/agent_confirmations.py`：
  - `issue_confirmation`：校验角色、动作、岗位、JD 版本、批次，规范化参数并生成令牌；
  - `create_confirmation`：创建令牌并写入 `confirmation_required` 事件和审计；
  - `execute_confirmation`：校验令牌有效性、归属、过期、使用状态和参数哈希，再执行写操作；
  - `mask_arguments` / `mask_tool_result`：只保存白名单参数和脱敏结果摘要。

### 2.2 确认令牌安全规则

- 原始令牌格式：`CONF-<random>`；
- 数据库 `confirmation_tokens.token_hash` 只保存原始令牌的 SHA256，不保存明文令牌；
- 绑定：
  - 用户；
  - Agent 线程；
  - 动作；
  - 参数规范化后的 SHA256；
  - 5 分钟过期时间；
- 单次使用：成功执行后写入 `used_at`，重复执行返回 409；
- 参数篡改：执行参数哈希不一致返回 409；
- 过期：返回 409，并提示重新发起确认；
- 其他用户：返回 404，避免泄露令牌存在性。

### 2.3 当前可执行写操作

当前实现：

```text
start_screening
```

规范化参数：

```json
{
  "job_code": "JOB-xxxx",
  "job_version_no": 1,
  "batch_code": "BATCH-xxxx",
  "weight_profile_id": "weights-v1",
  "idempotency_key": "agent-xxxxxxxxxxxxxxxx"
}
```

执行流程：

```text
校验令牌
  → 设置 used_at
  → 调用 create_task
  → 创建 queued 筛选任务和快照
  → 写入第二个 ToolInvocation（success）
  → 写入 tool_completed 和 agent_message 事件
  → 写入 agent.confirmation.used / agent.tool_invoked 审计
```

当前未接入执行器的写工具：

```text
resolve_unknown
manual_reorder
generate_interview_questions
generate_comment_draft
```

这些工具创建确认令牌时明确返回 409“尚未接入执行器”，不创建任务、不修改数据、不伪造成功。

### 2.4 Agent 事件表与 SSE

- 新增 `AgentEvent` ORM 模型和 `agent_events` 表；
- 新增迁移 `20261215_0004_Agent事件表.py`；
- 新增 `services/agent_events.py`：
  - `append_agent_event`：追加事件；
  - `list_agent_events`：按 `after_id` 游标顺序读取；
  - `get_latest_event_id`：获取线程最新事件 ID；
  - `format_sse_event`：生成标准 `id/event/data` SSE 帧；
  - `stream_agent_events`：异步轮询、心跳和断线续传；
- `GET /api/v1/agent/threads/{thread_id}/events` 返回 `text/event-stream`；
- 支持：
  - `Last-Event-ID` 请求头；
  - `?after_id=0` 回放全部事件；
  - 无游标时从当前最新事件之后开始；
  - 15 秒无事件发送 `: ping` 心跳；
  - `Cache-Control: no-cache`、`X-Accel-Buffering: no`。

支持事件：

```text
tool_started
tool_completed
tool_failed
confirmation_required
agent_message
```

事件载荷中不包含原始确认令牌。

### 2.5 LangGraph 回调

- `AgentGraphState` 增加：
  - `on_tool_start`
  - `on_tool_complete`
  - `tool_invocation_id`
- 工具执行前写入 `ToolInvocation(status=running)` 和 `tool_started` 事件；
- 工具执行后更新状态和耗时，写入 `tool_completed` / `tool_failed`；
- 写工具的 `waiting_confirmation` 由后续 `confirmation_required` 事件承接；
- `extract_arguments` 支持 `BATCH-xxxx`、`job_version_no` 和 `weight_profile_id`。

## 3. 接口契约

### 3.1 创建确认令牌

```text
POST /api/v1/agent/confirmations
```

请求体：

```json
{
  "thread_id": "THREAD-xxxx",
  "action": "start_screening",
  "arguments": {
    "job_code": "JOB-xxxx",
    "job_version_no": 1,
    "batch_code": "BATCH-xxxx",
    "weight_profile_id": "weights-v1"
  }
}
```

响应：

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
  "summary": "为岗位 JOB-xxxx v1 创建筛选任务，批次 BATCH-xxxx，权重配置 weights-v1。",
  "impact": "将新增一条 queued 筛选任务并写入任务快照；后续由 Worker 执行解析和筛选。",
  "reversible": false,
  "expires_at": "2026-12-15T07:08:09+00:00"
}
```

### 3.2 执行确认令牌

```text
POST /api/v1/agent/confirmations/{token}/execute
```

请求体必须回传创建令牌时返回的规范化 `arguments`。令牌、用户、动作和参数哈希必须完全一致。

### 3.3 Agent 消息响应中的确认信息

`POST /api/v1/agent/threads/{thread_id}/messages` 在写操作参数完整时返回可选的 `pending_confirmation`，包含：

- `action`
- `arguments`
- `summary`
- `impact`
- `reversible`
- `confirmation_token`
- `expires_at`

参数缺失或执行器未接入时不返回确认令牌。

### 3.4 SSE 事件

```text
GET /api/v1/agent/threads/{thread_id}/events
```

SSE 帧示例：

```text
id: 2
event: confirmation_required
data: {"confirmation_id":"CONF-1","action":"start_screening",...}
```

## 4. 完整确认流程

```text
用户自然语言："帮我筛选这批简历"
  → Agent Graph 识别 start_screening
  → 抽取岗位、版本、批次、权重
  → 写工具返回 waiting_confirmation
  → 创建 ConfirmationToken（只存 token_hash）
  → 返回 pending_confirmation + 原始令牌（仅当前响应）
  → SSE 推送 tool_started、confirmation_required、agent_message
  → 用户确认
  → POST /agent/confirmations/{token}/execute
  → 校验未使用、未过期、用户一致、参数哈希一致
  → create_task 创建 TASK-xxxx 筛选任务
  → token.used_at 落库
  → SSE 推送 tool_completed、agent_message
  → 审计记录完整闭环
```

## 5. 修改文件清单

| 文件 | 修改说明 |
|---|---|
| `backend/app/models/agent.py` | 新增 AgentEvent 模型 |
| `backend/app/models/__init__.py` | 导出 AgentEvent |
| `backend/alembic/versions/20261215_0004_Agent事件表.py` | 新增 agent_events 表迁移 |
| `backend/app/schemas/contracts.py` | 扩展 AgentContext、确认令牌与执行响应 Schema |
| `backend/app/agent/graph.py` | 支持批次/版本/权重参数和工具执行回调 |
| `backend/app/services/agent.py` | 接入工具回调、事件、确认令牌和审计 |
| `backend/app/services/agent_confirmations.py` | 确认令牌创建、校验和执行服务 |
| `backend/app/services/agent_events.py` | 事件追加、游标查询和 SSE 生成 |
| `backend/app/api/v1/routes/agent.py` | 新增 SSE 和确认令牌端点 |
| `backend/tests/test_agent_api.py` | 扩展只读、确认、过期、权限和 SSE 测试 |
| `backend/tests/test_models.py` | 增加 agent_events 表断言 |

## 6. 测试与真实输出

### 6.1 Ruff 与 pytest

```text
docker run --rm -v "D:\idea_workspace\resume-screening-agent\backend:/app" resume-screening-backend-test sh -c "ruff format app tests alembic && ruff check app tests alembic --fix && ruff format app tests alembic && ruff check app tests alembic && pytest -q"
```

实际输出摘要：

```text
Ruff format: 11 files reformatted, 62 files left unchanged
All checks passed!
pytest: 37 passed in 44.24s
```

### 6.2 Alembic 检查

```text
20261215_0004 (head)
No new upgrade operations detected.
```

### 6.3 真实 Docker + MySQL 联调

实际输出：

```text
job_code=JOB-0162A5C0 batch_code=BATCH-5E0BD2D2FB66
thread_created=True
requires_confirmation=True
pending_action=start_screening token_prefix_ok=True
tampered_execute_status=409
execute_success=True task_id=TASK-3BD10D541BBE status=success
repeat_execute_status=409
event_types=tool_started,confirmation_required,agent_message,tool_completed,agent_message
token_used=True
audit_actions=agent.confirmation.created,agent.confirmation.used,agent.tool_invoked,screening_task.created
cleanup_ok=True
```

真实 SSE 返回示例：

```text
id: 1
event: tool_started
data: {"tool_name":"start_screening",...}

id: 2
event: confirmation_required
data: {"confirmation_id":"CONF-1","action":"start_screening",...}

id: 3
event: agent_message
data: {"role":"assistant","intent":"start_screening",...}
```

验证结论：

- 确认令牌真实创建；
- 篡改参数被 409 拦截；
- 正确参数真实创建筛选任务；
- 同一令牌第二次执行被 409 拒绝；
- SSE 按事件 ID 顺序输出；
- `token.used_at` 已写入数据库；
- 审计记录完整；
- 联调岗位、批次、任务和 Agent 会话已清理。

## 7. 验收标准对照

| 验收项 | 完成情况 | 证据 |
|---|---|---|
| 确认令牌只保存哈希 | 通过 | `token_hash != 原始令牌` 自动化测试 |
| 确认令牌 5 分钟过期 | 通过 | 过期测试 409 |
| 确认令牌单次使用 | 通过 | 第二次执行 409 |
| 确认参数篡改被拒绝 | 通过 | 真实联调 409 |
| 确认后真实创建筛选任务 | 通过 | 真实创建 `TASK-3BD10D541BBE` |
| 非招聘人员不能创建任务 | 通过 | reviewer 返回 403 |
| 未接入执行器的写工具不伪造成功 | 通过 | 409 “尚未接入执行器” |
| SSE 事件有顺序和游标 | 通过 | `agent_events` 自增 ID 与 `after_id` 测试 |
| tool_started / completed / failed 事件 | 通过 | 真实事件序列与自动化测试 |
| confirmation_required 事件 | 通过 | 真实 SSE 帧 |
| agent_message 事件 | 通过 | 真实 SSE 帧 |
| 原始确认令牌不进入事件日志 | 通过 | 事件只记录 confirmation_id |
| 无新迁移错误 | 通过 | `20261215_0004 (head)` + `alembic check` |
| 全量测试通过 | 通过 | 37 passed |

## 8. 已知限制与风险

- 当前仅 `start_screening` 接入了真实写执行器，其他写工具只返回“尚未接入执行器”；
- SSE 使用数据库轮询（默认 0.5 秒）而不是 Redis Pub/Sub，当前单机 MVP 足够；多实例部署下也可通过共享 MySQL 工作，但延迟取决于轮询间隔；
- `GET /agent/threads/{id}/events` 无游标时只推送连接之后的新事件；需要历史回放时前端应传 `after_id=0` 或使用 `Last-Event-ID`；
- `GET /agent/threads/{id}` 会话历史查询接口尚未实现；
- 主分支 `AgentDrawer` 仍使用 `THREAD-DEMO`，WP-10 需要改为正式创建会话、消费 `pending_confirmation` 和连接 SSE；
- 主分支前端尚未合并 WP-06 的登录和 Bearer Token 拦截器，浏览器联调 Agent 前需要先完成合并；
- 确认令牌目前在 Agent 消息响应中返回给前端，前端不得把原始令牌写入 URL、日志或 `localStorage`。

## 9. 未完成事项

- 接入 `resolve_unknown`、`manual_reorder`、`generate_interview_questions`、`generate_comment_draft` 的真实执行器；
- 实现 `GET /agent/threads/{id}` 会话和消息历史查询；
- 实现 Agent 的 LLM 意图识别和参数抽取；
- WP-10 Agent UI：确认卡片、SSE 工具轨迹、停止/重连；
- 合并 WP-06 前端认证后完成浏览器端到端联调；
- 真实筛选 Worker 执行链路（等待 WP-02/03/04、WP-05）。

## 10. AI 使用说明

使用 Codex 完成 `agent_events` 迁移、确认令牌服务、SSE 流、LangGraph 工具回调、审计接入、接口测试、真实 Docker/MySQL 联调和完成记录。联调数据全部为临时虚构数据，并已在验证后清理。

## 11. 后续建议

- 下一步可补充 `GET /agent/threads/{id}` 和 `GET /agent/threads/{id}/messages` 会话恢复接口；
- D 组 WP-10 按以下顺序接入：
  1. `POST /agent/threads` 创建会话；
  2. 连接 `GET /agent/threads/{thread_id}/events?after_id=0`（或建立连接后发送消息）；
  3. 发送消息并处理 `pending_confirmation`；
  4. 用户确认后调用 `/agent/confirmations/{token}/execute`；
  5. 使用 SSE 事件展示工具轨迹和确认状态；
- 合并 WP-06 后验证浏览器 Bearer Token 与 Agent SSE 的联调；
- 等 WP-02/03/04、WP-05 完成后，把 `start_screening` 接入真实 Celery 执行。

## 12. 提交前检查

- [x] 提交信息使用中文；
- [x] 已完成自动化测试；
- [x] 已完成真实 MySQL 迁移和接口联调；
- [x] 已记录 Commit Hash；
- [x] 未提交密钥或真实个人信息；
- [x] 共享契约已同步；
- [x] 完成记录与代码一致。