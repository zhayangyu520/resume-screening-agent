# 共享契约 v0.1

> 状态：Frozen Draft  
> 维护人：杨英杰  
> 更新时间：2026-12-14  
> 规则：共享契约变更必须先更新本文件并由技术负责人确认。组员不得在自己的工作包中静默修改。

## 1. 所有权

| 范围 | 所有者 |
|---|---|
| `backend/app/schemas/` | 杨英杰 |
| `backend/app/api/v1/router.py` | 杨英杰 |
| `docker-compose.yml` | 杨英杰 |
| MySQL 迁移 | 杨英杰 |
| Agent 工具协议 | 杨英杰 |
| 前端通用布局、主题和 API 客户端 | 张淑涵实现，杨英杰审核 |
| 解析服务内部实现 | 王鑫钰 |
| 规则排序内部实现 | 杜旭娜 |
| 复核和 Agent UI | 靳尧玮 |

## 2. 核心 Schema

代码位置：`backend/app/schemas/contracts.py`

已冻结的核心对象：

- `ParsedDocument`
- `ResumeParsed`
- `ParsedJD`
- `EvidenceRef`
- `RankingCandidateView`
- `ScreeningResult`
- `ScoreBreakdown`
- `TaskSnapshot`
- `TaskStatusResponse`
- `ToolDefinition`
- `ToolResult`
- `AgentMessageRequest`
- `AgentMessageResponse`

### 2.1 敏感字段隔离

`RankingCandidateView` 只允许：

- `candidate_code`
- `resume_version_id`
- 教育
- 工作经历
- 项目
- 技能
- 证书

禁止加入：

- 姓名
- 电话
- 邮箱
- 性别
- 年龄
- 籍贯
- 照片
- 地址
- 联系方式

单元测试：`backend/tests/test_contracts.py`

## 3. 枚举

### 解析状态

```text
success
partial
failed
needs_manual_review
```

### 系统筛选状态

```text
eligible
review_required
rejected
```

### 人工处置

```text
unreviewed
shortlisted
on_hold
rejected_by_human
```

### 任务状态

```text
queued
running
waiting_review
completed
completed_with_errors
failed
cancelled
```

### 技能匹配

```text
direct
adjacent
missing
```

## 3.1 用户角色

```text
recruiter  招聘人员
reviewer   审核人员
admin      管理员
```

密码使用 bcrypt 哈希，JWT 使用 HS256。Access Token 默认 30 分钟，Refresh Token 默认 7 天。

登录接口：

```text
POST /auth/login
POST /auth/refresh
GET  /auth/me
```

管理员用户接口：

```text
GET   /users
POST  /users
PATCH /users/{id}/role
PATCH /users/{id}/status
```

写操作和用户管理接口必须经过身份认证；管理员用户接口只允许 `admin` 角色访问。

## 4. API

统一前缀：`/api/v1`

### 健康检查

```text
GET /health/live
GET /health/ready
```

### 岗位与 JD 版本

```text
GET  /jobs
POST /jobs
GET  /jobs/{job_id}
GET  /jobs/{job_id}/versions
POST /jobs/{job_id}/versions
```

说明：

- 路径中的 `job_id` 对外传递业务编码 `job_code`，不暴露数据库自增主键；
- `GET /jobs` 和岗位详情要求登录；
- 创建岗位、创建 JD 版本只允许 `recruiter` 和 `admin`；
- 修改 JD 生成新的 `version_no`，旧版本保留并变为非活动版本；
- 历史筛选任务继续引用创建时的旧版本。

### 文件与简历批次

```text
POST /files/upload
GET  /files/{file_code}
POST /resume-batches
GET  /resume-batches/{batch_id}
GET  /resume-batches/{batch_id}/files
```

当前实现：

- 上传接口要求 Bearer 登录；
- 支持 PDF、DOCX、Markdown；
- 校验扩展名、20 MB 限制和真实文件签名；
- 使用 SHA256 生成内容寻址 object key；
- 同一批次重复文件不重复写对象，返回 `duplicate=true`；
- 不同批次相同文件复用同一个 MinIO 对象，但保留独立 files 记录；
- 文件元数据写入 MySQL `files` 表；
- 文件查询接口只返回元数据，不直接返回原始文件内容。

### 筛选任务

```text
POST /screening-tasks
GET  /screening-tasks/{task_id}
GET  /screening-tasks/{task_id}/results
```

创建任务请求使用业务编码：

```json
{
  "job_code": "JOB-xxxx",
  "job_version_no": 1,
  "batch_code": "BATCH-xxxx",
  "weight_profile_id": "weights-v1",
  "idempotency_key": "唯一幂等键"
}
```

任务快照响应示例：

```json
{
  "job_version_id": "JOB-xxxx:v1",
  "resume_batch_id": "BATCH-xxxx",
  "model_version": "deepseek-chat",
  "prompt_version": "v1",
  "rule_version": "rules-v1",
  "weight_version": "weights-v1",
  "input_hash": "..."
}
```

说明：

- 任务创建只允许 `recruiter` 和 `admin`；
- 任务查询和结果查询要求登录；
- 相同 `idempotency_key` 重复提交返回同一个 `task_code`；
- 数据库自增 ID 不向 API 暴露；
- 结果查询支持 `page` 和 `page_size`，默认按总分降序。

### 审计日志

```text
GET /audit-logs
```

查询参数：

```text
task_code
action
entity_type
actor_id
page
page_size
```

权限：

- `reviewer` 和 `admin` 可以查询；
- `recruiter` 返回 403；
- 未登录返回 401。

审计范围：

```text
auth.login_success
auth.login_failed
user.created
user.role_changed
user.status_changed
job.created
job.version_created
resume_batch.created
file.uploaded
file.duplicate_detected
screening_task.created
screening_task.idempotent_hit
agent.tool_invoked
agent.confirmation.created
agent.confirmation.used
```

每个 HTTP 请求生成或透传 `X-Request-ID`，响应头和审计事件中的 `request_id` 保持一致。审计详情只记录脱敏摘要、哈希和版本，不记录 Token、密码、文件内容或完整联系方式。

### 候选人

```text
GET /candidates/{candidate_code}
GET /candidates/{candidate_code}?task_code=TASK-xxxx
```

说明：

- 需要登录；
- 不传 `task_code` 时返回该候选人最新一次筛选结果；
- 传入 `task_code` 时返回指定历史任务结果，历史结果不随简历或规则修改而变化；
- 响应中的 `resume_version_id` 使用业务编码 `CAND-xxxx:vN`；
- 只投影 `ResumeParsed` 白名单字段，不读取 `resume_sensitive`，不返回姓名、联系方式、性别、年龄和籍贯；
- 简历尚未解析完成返回 409，候选人结果或任务不存在返回 404；
- `skill_matches` 和 `hard_conditions` 从 `screening_results` 的 JSON 明细列还原。

### Agent

```text
POST /agent/threads
POST /agent/threads/{thread_id}/messages
GET  /agent/threads/{thread_id}
GET  /agent/threads/{thread_id}/events
POST /agent/confirmations
POST /agent/confirmations/{token}/execute
```

消息请求体：

```json
{
  "message": "帮我筛选这批简历",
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

消息响应可选字段：

```json
{
  "requires_confirmation": true,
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
    "expires_at": "2026-12-15T07:08:09+00:00"
  }
}
```

确认令牌创建请求：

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

确认执行请求：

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

规则：

- 所有 Agent 接口都要求登录，线程只允许所属用户访问，不存在或越权统一返回 404；
- 当前消息中的业务编码优先于页面上下文，页面上下文优先于线程历史上下文；
- 只使用白名单工具，不向 Agent 暴露数据库 CRUD；
- 当前消息、Agent 回复、工具调用和事件分别写入 `agent_messages`、`tool_invocations` 和 `agent_events`；
- 写操作必须先生成确认令牌，令牌只在成功响应中返回原始值，数据库只保存 SHA256；
- 确认令牌 5 分钟过期、单次使用、绑定用户、线程、动作和参数哈希；
- 当前只有 `start_screening` 接入真实执行器，其他写工具明确返回 409，不伪造成功；
- 原始确认令牌不写入 SSE 事件和审计详情；
- 当前意图识别采用规则路由，不调用外部 LLM；后续接入模型时保持接口结构不变。

### Agent SSE 事件

```text
GET /agent/threads/{thread_id}/events
```

响应类型：`text/event-stream`。

游标：

- 请求头 `Last-Event-ID` 支持断线续传；
- 查询参数 `after_id=0` 支持从头回放；
- 未带游标时从当前线程最新事件之后开始；
- 每条 SSE 帧包含 `id`、`event`、`data` 三个字段。

事件类型：

```text
tool_started
tool_completed
tool_failed
confirmation_required
agent_message
```

每个事件由 `agent_events` 自增 ID 保证顺序；空闲时每 15 秒发送 `: ping` 心跳。

### Agent 会话历史

```text
GET /agent/threads/{thread_id}?message_limit=50&tool_limit=50
```

说明：

- 需要登录，线程不存在或不属于当前用户返回 404；
- `message_limit` 和 `tool_limit` 范围为 1–200，默认 50；
- 返回线程状态、岗位/任务/候选人业务上下文、`latest_event_id`；
- 返回最近 N 条消息和工具轨迹，均按时间正序；
- 工具轨迹来自 `tool_invocations`，只返回脱敏参数和结果摘要；
- `latest_confirmation` 返回最近一次确认卡片的动作、规范化参数、摘要、影响、过期时间和状态；
- 确认状态取值：`pending`、`expired`、`used`；
- 历史接口不返回原始确认令牌；需要重新确认时，前端应使用 `action` 和 `arguments` 重新调用 `POST /agent/confirmations`；
- 前端恢复历史后可以使用 `latest_event_id` 作为 `after_id` 继续订阅 SSE，避免重复处理历史事件。

## 5. Agent 工具

只读工具：

```text
search_jobs
get_job
get_task_status
get_rankings
get_candidate_detail
explain_candidate
compare_candidates
get_audit_log
```

需要确认的写操作：

```text
start_screening
resolve_unknown
manual_reorder
generate_interview_questions
generate_comment_draft
```

工具清单代码：`backend/app/agent/tools.py`

规则：

- 工具是业务能力边界，不是数据库 CRUD；
- 写操作必须返回 `requires_human_confirmation=true`；
- 确认令牌单次使用、5 分钟过期；
- Agent 默认 8 个决策步；
- 单会话最多 12 次工具调用；
- 状态轮询不计入决策步；
- 超预算停止并请求澄清。

## 6. 评分契约

```text
total_score =
  0.50 × skill_score
+ 0.30 × experience_score
+ 0.20 × project_score
```

技能：

```text
direct = 1.0
adjacent = 0.6
missing = 0
```

同分排序：

1. 总分降序；
2. 证据覆盖率降序；
3. 相关经验降序；
4. `candidate_code` 升序。

## 7. 数据版本

任务创建时冻结：

- `job_version_id`
- `resume_batch_id`
- `model_version`
- `prompt_version`
- `rule_version`
- `weight_version`
- `input_hash`

后续字段和规则修改不改变历史任务。

## 8. 页面路由

```text
/dashboard
/jobs
/uploads
/tasks/:taskId
/results/:taskId
/candidates/:candidateCode
/review
/interview
/audit
```

通用 UI：

- Ant Design 5；
- 浅色主题；
- 主色 `#1F4E79`；
- 左侧导航 220px；
- 顶部栏 56px；
- 内容边距 24px；
- Agent 侧栏 420px；
- 桌面端优先。

## 9. 变更流程

1. 在 Issue 中说明变更原因和影响模块。
2. 更新 `contracts.py` 和本文件。
3. 补充或修改契约测试。
4. 由技术负责人审核。
5. 合并后通知 A/B/C/D 四组同步 main。
