# TL-10-01 轻量 trace_id 全链路完成记录

> 负责人：杨英杰
> 完成日期：2026-12-16
> 提交：`11f0996`
> 状态：已完成（轻量 trace_id 已通过单元、全量、mypy 和真实 Docker Compose 验证；OpenTelemetry 暂不接入）

## 1. 目标

在不引入 OpenTelemetry、不修改数据库表结构、不破坏现有 `request_id` 接口的前提下，建立统一的业务 `trace_id`，串联：

```text
HTTP 请求
  -> FastAPI 中间件
  -> 审计事件
  -> Agent 工具事件
  -> 筛选任务派发
  -> Celery task headers
  -> Worker 上下文与日志
  -> LLM 结构化输出日志
```

## 2. 完成内容

### 2.1 请求上下文

修改 `backend/app/core/request_context.py`：

- 新增 `new_trace_id()`：生成 `TRC-{16位大写十六进制}`；
- 新增 `set_trace_id()` / `reset_trace_id()` / `get_trace_id()`；
- 保留原有 `set_request_id()` / `reset_request_id()` / `get_request_id()` 兼容接口；
- `get_trace_id()` 在仅有旧 `request_id` 上下文时也兼容返回该值；
- 使用 `ContextVar` + `finally` reset，避免并发请求串值。

### 2.2 FastAPI 中间件

修改 `backend/app/main.py`：

- 请求入口优先级：
  - `X-Trace-ID`
  - `X-Request-ID`
  - 自动生成 `TRC-...`
- 对传入值做长度和字符清洗，非法值自动重新生成；
- 响应头同时返回：
  - `X-Trace-ID`
  - `X-Request-ID`
- HTTP 请求结束后清理 trace/request context；
- 原 `X-Request-ID` 客户端继续兼容。

### 2.3 审计统一

修改 `backend/app/services/audit.py`、`backend/app/schemas/audit.py`：

- 不修改 `audit_events.request_id` 数据库列；
- 将统一 trace_id 写入现有 `request_id` 列，避免数据库迁移；
- `detail_json` 自动补充 `trace_id`；
- 审计 API 响应新增可选 `trace_id` 字段，同时保留 `request_id` 兼容字段；
- 每次审计写入都自动关联当前上下文 trace_id。

### 2.4 Agent 事件

修改 `backend/app/services/agent_events.py`：

- `append_agent_event()` 自动读取当前 trace_id；
- 自动将 `trace_id` 注入事件 `payload_json`；
- 覆盖：
  - `tool_started`
  - `tool_completed`
  - `tool_failed`
  - `agent_message`
  - `confirmation_required`
- 未调用 append 的审计事件由审计服务统一补 trace_id。

### 2.5 Celery 与 Worker

修改 `backend/app/services/screening_tasks.py`、`backend/app/worker.py`：

- 派发筛选任务改为：

```python
run_screening_task.apply_async(
    args=[task_id],
    headers={"trace_id": trace_id},
)
```

- Worker 任务改为 `bind=True`，从 `self.request.headers` 读取 `trace_id`；
- 缺少 trace_id 时自动生成；
- Worker 执行期间设置 trace_id/request_id 上下文；
- Worker 日志输出 `task_id`、`status`、`trace_id`；
- 任务结束 `finally` 清理上下文；
- 返回结果中增加 `trace_id`，便于日志和运维定位。

修改 `backend/app/services/screening_runner.py`：

- 筛选执行器开始/完成日志附带 `trace_id`；
- 任务完成审计由审计服务自动带 trace_id。

### 2.6 LLM 日志

修改 `backend/app/services/llm_gateway.py`：

- 结构化输出校验失败日志增加 `trace_id`；
- 不改变 DeepSeek/OpenAI 调用逻辑，仍为后续真实 LLM 阶段的轻量关联基础。

### 2.7 测试和 E2E 脚本

新增 `backend/tests/test_trace_id.py`，并更新：

- `backend/tests/test_audit.py`
- `backend/tests/test_screening_runner.py`
- `scripts/evaluate/e2e_compose_smoke.py`

真实 Compose E2E 现在会：

1. 创建任务时发送 `X-Trace-ID`；
2. 断言响应头返回同一个 trace_id；
3. 等待 Celery Worker 完成；
4. 登录 reviewer 查询 `/api/v1/audit-logs`；
5. 断言 `screening_task.completed` 的 `request_id`、`trace_id`、`detail_json.trace_id` 都一致。

## 3. 真实测试结果

### 3.1 trace_id / 审计 / Worker 定向测试

```text
10 passed in 15.49s
```

### 3.2 全量后端测试（第一轮）

```text
120 passed in 52.05s
```

### 3.3 mypy

首次检查发现既有 Agent 模块 6 个类型收窄问题（非 trace_id 逻辑错误），修复后：

```text
All checks passed!
Success: no issues found in 8 source files
22 passed in 30.18s
```

### 3.4 全量后端测试（类型修复后）

```text
120 passed in 50.80s
```

### 3.5 真实 Docker Compose E2E（trace_id 闭环）

```text
COMPOSE_E2E
job=JOB-AE7EEB4E
batch=BATCH-F02046CB4101
task=TASK-A39D423054BA
status=completed
results=2
evidence=15
top=CAND-FILE-6E7D9FE64C39
eligibility=eligible
score=93.0
trace_id=TRC-A88C3967A7454AD0
```

Worker 日志真实节选：

```text
screening.run_task started task_id=7 trace_id=TRC-A88C3967A7454AD0
screening task started task_id=7 trace_id=TRC-A88C3967A7454AD0
screening task completed task_code=TASK-A39D423054BA status=completed results=2 trace_id=TRC-A88C3967A7454AD0
screening.run_task finished task_id=7 status=completed trace_id=TRC-A88C3967A7454AD0
Task screening.run_task[...] succeeded in 2.9534218279950437s:
{'task_code': 'TASK-A39D423054BA', 'status': 'completed',
 'total': 2, 'completed': 2, 'failed': 0, 'result_count': 2,
 'trace_id': 'TRC-A88C3967A7454AD0'}
```

审计接口验证：

- `screening_task.completed` 事件存在；
- `request_id == trace_id == detail_json.trace_id`；
- 值为 `TRC-A88C3967A7454AD0`。

### 3.6 最终全量回归

```text
All checks passed!
120 passed in 50.66s
```

## 4. 验收标准对照

| 验收标准 | 结果 |
|---|---|
| `X-Trace-ID` 透传并返回响应头 | 通过 |
| 兼容旧 `X-Request-ID` | 通过 |
| 无请求头自动生成 `TRC-...` | 通过 |
| 审计事件保存 trace_id | 通过（复用 request_id 列 + detail_json） |
| Agent 事件带 trace_id | 通过 |
| Celery headers 传递 trace_id | 通过 |
| Worker 上下文和日志使用同一 trace_id | 通过，真实 Compose 验证 |
| 并发/请求结束后清理上下文 | 通过上下文 reset 和测试覆盖 |
| 不引入 OpenTelemetry/数据库迁移 | 通过 |
| 测试记录完整 | 通过，已追加测试执行总表 |

## 5. 已知限制

1. 当前是轻量 trace_id，不是 OpenTelemetry span；还没有 FastAPI/SQLAlchemy/LLM 自动 span 和 Jaeger/Tempo 可视化。
2. 复用 `audit_events.request_id` 列承载 trace_id，未新增数据库 `trace_id` 列；后续生产化再迁移。
3. `ToolInvocation`/`AgentEvent` 表本身没有 trace_id 列，trace_id 保存在事件 payload 和审计 detail 中；查询时可按 payload/detail 查。
4. LLM 真实网络调用未执行；trace_id 已注入结构化输出警告日志，后续接入真实 DeepSeek 时继续沿用。
5. 尚未采集首响/完整响应/工具耗时指标，下一步再做 TL-10-02 性能采集。

## 6. 下一步

1. 在现有 trace_id 基础上增加性能计时字段/脚本；
2. 采集真实 Compose 的：
   - 创建任务首响；
   - Worker 入队到完成；
   - 文件解析/简历抽取/排序/落库耗时；
   - Agent 完整响应与工具耗时；
3. 等前端 WP-07/08/09 合并后补浏览器 E2E；
4. 进入生产化阶段后再引入 OpenTelemetry + Jaeger/Tempo。