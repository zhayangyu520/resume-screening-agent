# 任务完成记录：TL-05-03 Agent 会话历史恢复

> 负责人：杨英杰  
> 完成日期：2026-12-15  
> 分支：main  
> Commit Hash：`d9cfd56`  
> PR：课程项目主分支评审

## 1. 任务目标

让 Agent 抽屉在页面刷新后能够恢复完整工作现场：

- 线程状态和当前岗位/任务/候选人上下文；
- 最近的用户消息和 Agent 回复；
- 最近的脱敏工具调用轨迹；
- 最近一次写操作确认状态；
- 当前最新事件 ID，用于衔接 SSE 游标。

恢复过程不能返回原始确认令牌，也不能返回姓名、联系方式等敏感信息。

## 2. 完成内容

- 新增历史恢复 Schema：
  - `AgentThreadContext`
  - `AgentMessageHistoryItem`
  - `AgentToolInvocationHistoryItem`
  - `AgentConfirmationHistoryItem`
  - `AgentThreadDetail`
- 扩展 `services/agent.py`：
  - `get_agent_thread_detail`：查询线程、上下文、消息、工具轨迹和确认状态；
  - `_latest_confirmation`：从最新 `confirmation_required` 事件还原确认卡片，并读取 `confirmation_tokens.used_at` / `expires_at` 判断状态；
  - `_as_utc`：兼容 SQLite 与 MySQL 的时区处理。
- 新增接口：

```text
GET /api/v1/agent/threads/{thread_id}
```

查询参数：

```text
message_limit  默认 50，范围 1–200
tool_limit     默认 50，范围 1–200
```

- 返回内容：
  - 线程业务编码、状态、创建/更新时间；
  - 当前上下文：`job_id`、`task_id`、`candidate_code`；
  - `latest_event_id`；
  - 最近 `message_limit` 条消息，按时间正序；
  - 最近 `tool_limit` 条工具轨迹，按时间正序；
  - 最近一次确认状态 `pending` / `expired` / `used`。
- 复用已有数据表：
  - `agent_threads`
  - `agent_messages`
  - `tool_invocations`
  - `confirmation_tokens`
  - `agent_events`
- 本任务不需要新增数据库迁移。

## 3. 设计决策

### 3.1 为什么用单个线程详情接口恢复

页面刷新时前端需要一次请求恢复抽屉状态；如果拆成多个请求，容易出现消息已恢复但确认状态未加载的中间态。`GET /agent/threads/{thread_id}` 返回线程上下文、消息、工具轨迹和确认状态，适合 Agent 抽屉初始化。

### 3.2 为什么消息和工具轨迹按时间正序返回

数据库查询先按主键倒序取最近的 N 条，再在服务层反转，返回最旧到最新的顺序。这样可以：

- 限制返回条数；
- 保证前端直接按数组顺序渲染对话；
- 不改变数据写入顺序。

### 3.3 为什么历史接口不返回原始确认令牌

原始确认令牌只返回给创建它的那次响应，数据库只保存 SHA256。页面刷新后，历史接口只返回：

- `confirmation_id`，例如 `CONF-1`；
- 动作；
- 规范化参数；
- 摘要、影响范围和是否可撤销；
- 过期时间；
- 当前状态。

如果前端需要重新确认，应使用历史中的 `action` 和 `arguments` 重新调用 `POST /agent/confirmations` 获取新令牌，再由用户确认执行。

### 3.4 为什么从 confirmation_required 事件还原确认卡片

`ConfirmationToken` 只保存参数哈希，不保存可读参数；`agent_events` 中的 `confirmation_required` 载荷保存了脱敏后的确认卡片信息（动作、业务参数、摘要、影响和过期时间）。历史恢复结合：

```text
agent_events（确认卡片内容）
  + confirmation_tokens（used_at / expires_at）
```

即可得到 `pending`、`expired`、`used` 状态，同时避免把原始令牌落库。

### 3.5 为什么返回 latest_event_id

SSE 接口支持 `after_id` 和 `Last-Event-ID`。前端恢复历史后可以拿着 `latest_event_id` 继续连接：

```text
GET /agent/threads/{thread_id}/events?after_id={latest_event_id}
```

这样只接收后续新事件，不会重复处理历史事件。

## 4. 接口示例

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
  "updated_at": "2026-12-15T08:00:05",
  "latest_event_id": 13,
  "messages": [
    {
      "message_code": "MSG-1",
      "role": "user",
      "content": "搜索岗位",
      "intent": null,
      "tool_name": null,
      "created_at": "2026-12-15T08:00:01"
    }
  ],
  "tool_invocations": [
    {
      "invocation_code": "TOOL-1",
      "tool_name": "search_jobs",
      "arguments_masked": {},
      "result_masked": {
        "success": true,
        "status": "success"
      },
      "status": "success",
      "duration_ms": 12,
      "error_code": null,
      "created_at": "2026-12-15T08:00:01"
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

## 5. 修改文件清单

| 文件 | 修改说明 |
|---|---|
| `backend/app/schemas/contracts.py` | 新增 Agent 历史恢复 Schema |
| `backend/app/services/agent.py` | 新增线程详情、消息/工具轨迹和确认状态查询 |
| `backend/app/api/v1/routes/agent.py` | 新增 `GET /agent/threads/{thread_id}` |
| `backend/tests/test_agent_api.py` | 新增历史恢复、分页限制、权限、确认状态和过期测试 |

## 6. 测试与真实输出

### 6.1 Ruff 与 pytest

```text
docker run --rm -v "D:\idea_workspace\resume-screening-agent\backend:/app" resume-screening-backend-test sh -c "ruff format --check app tests alembic && ruff check app tests alembic && pytest -q"
```

实际输出：

```text
73 files already formatted
All checks passed!
...............................                                          [100%]
39 passed in 45.53s
```

结论：通过 39 项，失败 0 项。

### 6.2 Alembic 检查

```text
No new upgrade operations detected.
```

本任务复用已有表，没有新增迁移。

### 6.3 真实 Docker + MySQL 联调

实际输出：

```text
first_message_count=4
first_tool_count=2
first_confirmation_status=pending
raw_token_leaked=False
limited_messages=1 limited_tools=1
after_execute_messages=5
after_execute_tools=3
after_execute_confirmation_status=used
latest_event_id=13
unauth_history_status=401
cleanup_ok=True
```

验证结论：

- 刷新后能够恢复 4 条消息和 2 条工具轨迹；
- 待确认状态为 `pending`；
- 原始确认令牌未出现在历史响应中；
- `message_limit` 和 `tool_limit` 生效；
- 确认执行后状态变为 `used`；
- 消息和工具轨迹各自追加；
- `latest_event_id` 可供后续 SSE 续传；
- 未登录返回 401；
- 联调数据已清理。

## 7. 验收标准对照

| 验收项 | 完成情况 | 证据 |
|---|---|---|
| 恢复线程状态和上下文 | 通过 | 真实接口返回 job/task/candidate 上下文 |
| 恢复正常聊天消息 | 通过 | `first_message_count=4` |
| 恢复工具轨迹 | 通过 | `first_tool_count=2` |
| 恢复最近确认状态 | 通过 | `pending` → `used` 真实变化 |
| 不返回原始确认令牌 | 通过 | `raw_token_leaked=False` |
| 支持条数限制 | 通过 | `limited_messages=1 limited_tools=1` |
| 未登录不可访问 | 通过 | `unauth_history_status=401` |
| 非线程所属用户不可访问 | 通过 | 自动化测试 404 |
| 无新增数据库迁移 | 通过 | `alembic check` |
| 全量测试通过 | 通过 | 39 passed |

## 8. 已知限制与风险

- 当前只支持最近 N 条消息和工具轨迹，尚未实现 `before_message_id` 向前翻页；
- 尚未提供线程列表、重命名、归档和删除接口；
- 历史接口不返回原始确认令牌，前端需要重新确认时应调用 `POST /agent/confirmations` 生成新令牌；
- Agent 意图识别仍是规则路由，尚未接入 LLM；
- 主分支前端 `AgentDrawer` 仍使用 `THREAD-DEMO`，正式历史恢复与 UI 展示需要 WP-10 接入；
- 浏览器端联调前需要合并 WP-06 的登录和 Bearer 拦截器；
- 真实筛选任务执行仍等待 WP-02/03/04 与 WP-05 产出。

## 9. 未完成事项

- `before_message_id` 分页与 `before_invocation_id` 分页；
- 线程列表和线程管理接口；
- WP-10 Agent UI 接入历史恢复和 SSE；
- LLM 意图识别和参数抽取；
- 真实筛选 Worker 接入。

## 10. AI 使用说明

使用 Codex 完成历史恢复 Schema、服务、接口、测试、真实 Docker/MySQL 联调和完成记录。测试使用虚构数据，联调产生的数据已清理。

## 11. 后续建议

- 下一步优先准备给 D 组 WP-10 的 Agent UI 联调说明，并合并张淑涵 WP-06 的登录/Bearer 能力；
- 前端页面刷新顺序建议：
  1. 调用 `GET /agent/threads/{thread_id}` 恢复上下文、消息、工具和确认卡片；
  2. 用 `latest_event_id` 作为 `after_id` 连接 SSE；
  3. 若 `latest_confirmation.status` 为 `pending`，使用其 `action` 和 `arguments` 调用 `POST /agent/confirmations` 重新获取令牌，再执行确认；
- 后续再实现 `before_message_id` 分页和线程列表。

## 12. 提交前检查

- [x] 提交信息使用中文；
- [x] 已完成自动化测试；
- [x] 已完成真实 MySQL 联调；
- [x] 已记录 Commit Hash；
- [x] 未提交密钥或真实个人信息；
- [x] 未新增不必要数据库迁移；
- [x] 完成记录与代码一致。