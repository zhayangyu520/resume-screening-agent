# 任务完成记录：TL-05-01 Agent 会话与 MySQL 只读工具

> 负责人：杨英杰  
> 完成日期：2026-12-15  
> 分支：main  
> Commit Hash：`63fd222`  
> PR：课程项目主分支评审

## 1. 任务目标

把 Agent 从“只做规则意图分类、返回占位回答”的骨架，升级为可运行的单 Agent 业务链路：

```text
自然语言输入
  → LangGraph 意图识别
  → 参数抽取与校验
  → 只读业务工具
  → MySQL 查询
  → 组织回答
  → 会话、消息、工具调用和审计落库
```

同时保证：

- 不引入多 Agent；
- Agent 不直接暴露数据库 CRUD；
- 所有写操作只返回人工确认要求，不直接执行；
- 不读取或返回联系方式等敏感字段；
- 会话上下文在同一线程内可继承，消除“这个任务”“这个候选人”等指代。

## 2. 完成内容

### 2.1 Agent 会话与接口

- `POST /api/v1/agent/threads` 改为要求登录，并为当前用户创建持久化 `agent_threads` 记录；
- `POST /api/v1/agent/threads/{thread_id}/messages` 改为要求登录，并校验线程归属；
- 其他用户访问线程或线程不存在时统一返回 404，避免泄露线程存在性；
- 每轮消息持久化到 `agent_messages`；
- 每次工具选择持久化到 `tool_invocations`；
- 每次工具选择写入审计事件 `agent.tool_invoked`。

### 2.2 LangGraph 主流程

新增/更新节点：

```text
classify_intent
  → extract_arguments
  → validate_arguments
  → execute_tool
  → compose_answer
```

实现内容：

- 根据中文自然语言识别岗位、任务、排名、候选人、解释、对比、审计、筛选等意图；
- 从消息和线程上下文提取 `JOB-xxxx`、`TASK-xxxx`、`CAND-xxxx`；
- 支持“前 3 名”“3 条”“limit=3”等数量表达；
- 校验工具是否存在、必填参数是否齐全、角色权限是否满足；
- 校验决策步数（默认 8）和单会话工具调用上限（默认 12）；
- 写工具统一返回 `requires_human_confirmation=true`；
- 组织中文回答，并附带证据编号。

### 2.3 MySQL 只读工具

已接入真实业务服务：

| 工具 | 数据来源 | 权限 |
|---|---|---|
| `search_jobs` | `jobs` / `job_versions` | 已登录用户 |
| `get_job` | MySQL 岗位与最新 JD 版本 | 已登录用户 |
| `get_task_status` | `screening_tasks` 快照 | 已登录用户 |
| `get_rankings` | `screening_results` / `evidence` | 已登录用户 |
| `get_candidate_detail` | 候选人详情服务与安全简历投影 | 已登录用户 |
| `explain_candidate` | 结果、分数、理由和证据 | 已登录用户 |
| `compare_candidates` | 最多 5 位候选人的结果对比 | 已登录用户 |
| `get_audit_log` | `audit_events` | reviewer / admin |

写工具：

```text
start_screening
resolve_unknown
manual_reorder
generate_interview_questions
generate_comment_draft
```

当前只返回人工确认要求，不直接写数据库。

### 2.4 上下文处理

- 当前消息中显式出现的业务编码优先级最高；
- 页面传入的 `context` 次之；
- 没有新编码时使用线程历史上下文；
- 有效业务编码会写回 `agent_threads` 的 `job_id`、`task_id`、`candidate_code`；
- 只在线程内保存短期上下文，不做跨会话长期记忆。

### 2.5 轨迹与脱敏

- `tool_invocations.arguments_masked_json` 只保存白名单参数；
- `tool_invocations.result_masked_json` 只保存成功标记、状态、摘要、证据编号和数据字段名；
- 不把完整候选人简历、完整推荐列表或审计详情复制进工具调用表；
- Agent 回答只包含业务编码、状态、分数和简要理由，不返回联系方式。

## 3. 设计和技术决策

### 3.1 为什么使用单 Agent 而不是多 Agent

当前 MVP 的核心流程是固定、受控且可审计的：

```text
用户请求 → 意图 → 工具 → 结果 → 回答
```

多 Agent 会增加角色通信、状态同步和成本，但不会显著提升当前场景的正确性。先把单 Agent 的工具边界、确认机制和审计轨迹做可靠，更符合课程 MVP 和后续生产演进路径。

### 3.2 为什么 Agent 只调用高层业务工具

Agent 不直接拼接 SQL，也不暴露 `SELECT/INSERT/UPDATE/DELETE`。每个工具对应一个业务能力：

- `get_rankings` 读取经过排序和权限边界处理的结果；
- `get_candidate_detail` 使用安全简历投影，不读取 `resume_sensitive`；
- `get_audit_log` 在工具内部再次校验角色；
- 写工具没有执行入口，只能返回确认要求。

这样即使意图识别错误，也不会突破业务服务的权限和数据边界。

### 3.3 为什么写操作只返回确认标记

用户明确要求“任何写操作需要人工明确确认”。当前阶段先完成确认门禁：

```text
Agent 识别写意图
  → ToolResult(status=waiting_confirmation)
  → AgentMessageResponse.requires_human_confirmation=true
  → 不写业务表
```

后续 TL-05-02 会继续实现：

- 确认令牌创建；
- 5 分钟过期；
- 单次使用；
- 参数哈希绑定；
- 确认后执行对应工具。

### 3.4 为什么使用真实 MySQL 只读工具而不是继续返回 mock

当前已有可靠的 MySQL 表和业务服务：

- 岗位、JD 版本、任务快照；
- 候选人安全详情和结果明细；
- 审计事件；
- 证据列表。

因此 Agent 可以直接读取真实数据，先形成可演示、可测试的单 Agent 工具链路。尚未依赖组员产出的部分只有“真实筛选执行”和“真实面试/评语生成”。

### 3.5 为什么保留规则意图识别

当前阶段使用确定性规则识别意图，原因：

- 不依赖外部模型 Key，离线测试稳定；
- 与 LangGraph 状态流转解耦，后续可以替换为 LLM 分类节点；
- 同样的请求和输入上下文得到可预测结果，便于 QA 复现；
- 当前 API 契约不随分类器实现改变。

后续接入 DeepSeek 时，只替换 `classify_intent` 和参数抽取节点，不改变工具层和响应结构。

## 4. Agent 图结构

```text
START
  ↓
classify_intent      识别意图和候选工具
  ↓
extract_arguments    从消息/页面上下文/线程上下文抽取参数
  ↓
validate_arguments   工具白名单、必填参数、RBAC、步数预算
  ↓
execute_tool         MySQL 只读工具 / 写操作确认拦截
  ↓
compose_answer       生成中文回答和证据编号
  ↓
END
```

预算：

```text
最大决策步数：8
最大工具调用数：12
```

## 5. 接口和权限变化

```text
POST /api/v1/agent/threads
POST /api/v1/agent/threads/{thread_id}/messages
```

变化：

- 两个接口从无认证改为必须登录；
- `POST /agent/threads` 从返回随机字符串改为写入 `agent_threads`；
- 消息接口不再接受任意假会话，必须使用当前用户自己的线程；
- 响应结构保持：

```json
{
  "thread_id": "THREAD-xxxx",
  "intent": "query_rankings",
  "answer": "...",
  "tool_name": "get_rankings",
  "requires_confirmation": false,
  "evidence_ids": ["EVID-1"]
}
```

## 6. 修改文件清单

| 文件 | 修改说明 |
|---|---|
| `backend/app/schemas/contracts.py` | 新增岗位搜索、岗位详情和候选人详情意图枚举 |
| `backend/app/agent/tools.py` | 补全只读工具定义和参数 Schema |
| `backend/app/agent/executors.py` | 新增 MySQL 只读工具执行器 |
| `backend/app/agent/graph.py` | 重写 LangGraph 主流程和参数/权限/确认逻辑 |
| `backend/app/services/agent.py` | 新增线程、上下文、消息、工具调用和审计服务 |
| `backend/app/api/v1/routes/agent.py` | 接入登录、持久化会话和消息处理 |
| `backend/tests/test_agent_graph.py` | 更新图分类、确认拦截和只读意图测试 |
| `backend/tests/test_agent_api.py` | 新增真实数据库工具、上下文、权限和落库测试 |
| `backend/tests/test_candidates_db.py` | 统一任务进度种子为 0–1 契约 |
| `docs/architecture/CONTRACTS.md` | 更新 Agent 接口和工具契约 |

## 7. 测试与真实输出

### 7.1 格式、静态检查和自动化测试

```text
docker run --rm -v "D:\idea_workspace\resume-screening-agent\backend:/app" resume-screening-backend-test sh -c "ruff format --check app tests alembic && ruff check app tests alembic && pytest -q"
```

实际输出：

```text
70 files already formatted
All checks passed!
.................................                                        [100%]
34 passed in 37.06s
```

结果：通过 34 项，失败 0 项。

### 7.2 Alembic 检查

```text
No new upgrade operations detected.
```

本任务没有修改数据库表结构，复用已有的 `agent_threads`、`agent_messages`、`tool_invocations`、`audit_events` 表，因此没有新增迁移。

### 7.3 真实 Docker + MySQL 联调

实际输出摘要：

```text
unauth_thread_status=401
recruiter_thread_created=True
search_intent=search_jobs tool=search_jobs
write_intent=start_screening requires_confirmation=True answer_contains_confirm=True
recruiter_audit_denied=True
reviewer_audit_allowed=True
screening_tasks_before=1 after=1
招聘人员线程：messages=6, tools=3, audits=3, waiting=1
审核人员线程：messages=2, tools=1, audits=1, waiting=0
cleanup_ok=True
```

验证结论：

- 未登录无法创建 Agent 会话；
- 登录后可创建持久化线程；
- `search_jobs` 返回真实 MySQL 岗位；
- 写操作返回确认标记，任务总数前后不变；
- recruiter 查询审计被拒绝，reviewer 查询审计成功；
- 消息、工具调用和审计事件均真实落库；
- 联调线程和审计记录已清理。

## 8. 验收标准对照

| 验收项 | 完成情况 | 证据 |
|---|---|---|
| Agent 意图识别进入 LangGraph | 通过 | `test_agent_graph.py` 与 API 测试 |
| 只读工具查询真实 MySQL | 通过 | `search_jobs` 返回真实岗位 |
| 上下文可以在同线程跨轮继承 | 通过 | 首轮传上下文，后续“这个任务/这个候选人”成功查询 |
| 写操作需要人工确认 | 通过 | 写意图 `requires_confirmation=true` |
| 写操作不直接修改数据库 | 通过 | 任务数量前后均为 1 |
| 审计日志权限受 RBAC 限制 | 通过 | recruiter 无权，reviewer 成功 |
| 工具调用和消息落库 | 通过 | 真实 MySQL 计数验证 |
| 不暴露敏感字段 | 通过 | 候选人详情只返回安全投影 |
| 工具调用有审计事件 | 通过 | `agent.tool_invoked` 计数验证 |
| 无新数据库迁移也能运行 | 通过 | `alembic check` |

## 9. 已知限制与风险

- 意图识别目前是规则路由，不是 LLM 分类；复杂表达可能需要补充规则或后续接入 DeepSeek；
- 写工具目前只返回确认标记，尚未创建确认令牌并执行确认后的写操作；
- 还没有 `confirmation_tokens` 的创建、过期、单次使用和参数哈希绑定 API；
- 还没有 Agent SSE 事件流；
- 当前主分支 `AgentDrawer` 仍写死 `THREAD-DEMO`，需要 WP-10 改为先调用 `POST /agent/threads`；
- 主分支前端尚未合并 WP-06 登录态和 Bearer 拦截器，在合并前通过浏览器调用 Agent 会收到 401；
- 暂无 `GET /agent/threads/{id}` 和消息历史查询接口；
- 线程上下文只保存岗位、任务和候选人编号，不做跨会话长期记忆。

## 10. 未完成事项

- 确认令牌创建和单次执行接口；
- 写工具执行：`start_screening`、`manual_reorder`、面试题与评语草稿；
- SSE 实时轨迹；
- LLM 意图识别和工具参数抽取；
- WP-10 Agent Chat 和轨迹 UI 联调；
- 线程历史查询和会话恢复接口。

## 11. AI 使用说明

使用 Codex 完成 Agent 工具注册表、MySQL 执行器、LangGraph 节点、线程上下文、消息和工具调用落库、RBAC 校验、自动化测试、真实 Docker/MySQL 联调和契约更新。实现过程中使用虚构数据和演示账号，没有使用真实个人信息。

## 12. 后续建议

- 下一步实现 TL-05-02：确认令牌与 SSE 事件协议；
- 给 D 组 WP-10 明确前端接入顺序：
  1. 先 `POST /agent/threads`；
  2. 保存返回的 `thread_id`；
  3. 发送消息时携带当前页面 `context`；
  4. 收到 `requires_confirmation=true` 时展示确认弹窗，不直接调用写接口；
- 合并 WP-06 分支后，Agent 请求会自动携带 Bearer Token；
- 等待 WP-02/03/04、WP-05 完成后，再把真实筛选执行接入写工具确认链路。

## 13. 提交前检查

- [x] 提交信息使用中文；
- [x] 已完成真实测试；
- [x] 已完成真实 MySQL 联调；
- [x] 已记录 Commit Hash；
- [x] 未提交密钥或真实个人信息；
- [x] 共享契约已同步；
- [x] 完成记录与代码一致。