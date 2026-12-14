# 技术附录 v1.0
## 智能简历筛选与招聘助手

> 配套文档：`docs/prd/PRD_v1.0.md`  
> 版本：v1.0  
> 日期：2026-12-14  
> 状态：课程评审版  
> 技术负责人：杨英杰

---

## 1. 技术选型

| 层次 | 选型 | 原因 |
|---|---|---|
| 主语言 | Python 3.11 | 解析、LLM 和评测生态成熟 |
| Web 后端 | FastAPI | 类型、OpenAPI、异步接口友好 |
| 数据校验 | Pydantic v2 | 约束 LLM 输出和工具参数 |
| 主数据库 | MySQL 8.0 | 团队熟悉；JSON、事务和索引满足 V1.0 |
| ORM/迁移 | SQLAlchemy 2 + Alembic | 数据建模和版本迁移 |
| 队列/缓存 | Redis + Celery | 异步解析、长任务、重试和临时上下文 |
| 对象存储 | MinIO | 原始简历、报告和附件 |
| Agent 编排 | LangGraph | 显式 State、Node、条件边和人工确认 |
| 模型接入 | OpenAI-compatible API | 可替换模型供应商 |
| 文档解析 | PyMuPDF、pdfplumber、python-docx、Markdown | 覆盖目标文件格式 |
| 加密 | cryptography | 联系方式加密 |
| 前端 | React 18、TypeScript、Vite、Ant Design 5 | 后台工作台和表格页面效率 |
| 前端数据层 | Axios、TanStack Query | API、缓存和轮询 |
| 实时状态 | SSE | 任务和工具轨迹推送 |
| 测试 | pytest、httpx、Playwright（可选） | 单元、接口和页面测试 |
| 可观测 | structlog、request_id | 请求、任务、工具和模型轨迹 |
| 部署 | Docker Compose + Nginx | 一键启动和演示 |

### 1.1 为什么使用 MySQL

- 团队更熟悉，降低开发和排错成本；
- MySQL 8.0 JSON 字段满足结构化简历、JD 和快照存储；
- InnoDB 事务和索引满足任务、审计和证据查询；
- 后续语义检索接入独立组件，不依赖数据库扩展。

### 1.2 明确不引入

- LangChain Agent/Chain 全家桶；
- 多 Agent 自主协作；
- 向量数据库和 RAG；
- OCR；
- 外部 ATS 和消息系统。

---

## 2. 总体架构

```text
Chrome / Edge
  ↓
React + TypeScript + Ant Design
  ↓ REST / SSE
FastAPI + JWT + RBAC
  ↓
Agent LangGraph
  ↓
受控 Tool Layer
  ├── 普通查询工具
  └── 业务子图
       ├── Screening Subgraph
       ├── Explanation Subgraph
       ├── Interview Subgraph
       └── Review Subgraph
  ↓
MySQL 8.0 / Redis / Celery / MinIO / OpenAI-compatible API
```

### 2.1 分层

#### 表现层

- 岗位、上传、任务、结果、候选人、复核、面试、审计；
- 不计算分数；
- 不直接访问数据库；
- 通过 REST/SSE 访问后端。

#### 应用层

- FastAPI；
- JWT + RBAC；
- 文件上传；
- 任务创建和状态；
- SSE；
- 统一错误和 API 响应。

#### 业务层

- 文档解析；
- LLM 抽取；
- Schema 和证据校验；
- 硬性条件规则；
- 技能匹配和排序；
- 画像、面试题和评语；
- 审计。

#### 数据层

- MySQL：业务事实、任务快照、结果、证据、审计；
- Redis：Celery Broker、缓存、短期上下文、幂等键、确认令牌；
- MinIO：原始文件、报告和附件；
- LLM：抽取和生成。

---

## 3. Agent LangGraph

### 3.1 外层 Agent 图

```text
receive_message
  ↓
classify_intent
  ↓
extract_arguments
  ↓
validate_arguments
  ↓
permission_check
  ↓
select_tool
  ↓
execute_tool
  ↓
observe_result
  ↓
need_more_tools?
  ├── yes → select_tool
  └── no → compose_answer
              ↓
         audit_agent_trace
              ↓
             END
```

### 3.2 筛选子图

```text
prepare_task
  ↓
parse_jd
  ↓
parse_resumes
  ↓
validate_extraction
  ↓
hard_filter
  ├── pass → rank_candidates
  ├── fail → rejected_list
  └── unknown → human_review
                    ↓
             recheck_condition
                ├── pass → rank_candidates
                └── fail → rejected_list
  ↓
generate_profile
  ↓
persist_audit
  ↓
END
```

### 3.3 Agent State

```python
class AgentState(BaseModel):
    thread_id: str
    user_id: str
    intent: str | None
    arguments: dict
    current_job_id: str | None
    current_task_id: str | None
    current_candidate_code: str | None
    step_count: int
    tool_call_count: int
    pending_confirmation: dict | None
    errors: list[dict]
```

### 3.4 Screening State

```python
class ScreeningState(BaseModel):
    task_id: str
    job: ParsedJD
    parsed_resumes: list[ResumeParsed]
    candidates: list[RankingCandidateView]
    rejected_candidates: list[ScreeningResult]
    unknown_candidates: list[ScreeningResult]
    ranked_results: list[ScreeningResult]
    errors: list[ParseError]
    model_version: str
    prompt_version: str
    rule_version: str
    weight_version: str
```

State 中不得包含姓名、性别、年龄、照片、籍贯和联系方式。

### 3.5 循环预算

| 预算 | 默认值 |
|---|---:|
| Agent 决策步数 | 8 |
| 正常链路预期 | 6 |
| 纠错预留 | 2 |
| 单工具自动重试 | 2 |
| 单会话最大工具调用 | 12 |
| 确认令牌有效期 | 5 分钟 |

- 只读瞬时错误可指数退避重试；
- 创建任务使用幂等键；
- 写操作没有幂等保证时不自动重试；
- 状态轮询由确定性客户端执行，不消耗 Agent 决策步；
- 超过预算停止并请求人工澄清。

---

## 4. 工具契约

### 4.1 查询工具

| 工具 | 入参 | 输出 | 权限 |
|---|---|---|---|
| search_jobs | keyword, page | 岗位摘要 | recruiter+ |
| get_job | job_id, version | ParsedJD | recruiter+ |
| get_task_status | task_id | 状态和进度 | recruiter+ |
| get_rankings | task_id, limit, filters | 排名列表 | recruiter+ |
| get_candidate_detail | candidate_code, task_id | 安全详情 | recruiter+ |
| explain_candidate | candidate_code, task_id | 证据化解释 | recruiter+ |
| compare_candidates | candidate_codes, task_id | 对比结果 | recruiter+ |
| get_audit_log | task_id, filters | 审计记录 | reviewer+ |

### 4.2 写操作工具

| 工具 | 作用 | 确认 |
|---|---|---|
| start_screening | 创建筛选任务 | 必须 |
| resolve_unknown | 确认 unknown | 必须 |
| manual_reorder | 人工调整顺序 | 必须 |
| generate_interview_questions | 生成并保存草稿 | 必须 |
| generate_comment_draft | 生成评语草稿 | 必须 |

### 4.3 ToolResult

```python
class ToolResult(BaseModel):
    success: bool
    task_id: str | None = None
    status: str
    data: dict | None = None
    evidence_ids: list[str] = []
    audit_id: str | None = None
    requires_human_confirmation: bool = False
    message: str
```

---

## 5. 数据模型

### 5.1 users

- id；
- username；
- password_hash；
- role；
- is_active；
- created_at。

### 5.2 jobs

- id；
- title；
- jd_raw；
- created_by；
- created_at。

### 5.3 job_versions

- id；
- job_id；
- version_no；
- parsed_jd_json；
- rule_version；
- created_by；
- created_at；
- is_active。

### 5.4 files / resume_batches

- files：object_path、sha256、size、mime_type、owner；
- resume_batches：job_id、created_by、status、created_at。

### 5.5 resumes / resume_versions

- resumes：candidate_code、file_id、batch_id、current_version；
- resume_versions：parsed_json、parse_status、missing_fields、model_version、prompt_version。

### 5.6 resume_sensitive

- resume_id；
- name_encrypted；
- phone_encrypted；
- email_encrypted；
- gender_encrypted；
- age_encrypted；
- native_place_encrypted；
- photo_object_path。

### 5.7 screening_tasks

- id；
- job_version_id；
- resume_batch_id；
- status；
- model_version；
- prompt_version；
- rule_version；
- weight_version；
- input_hash；
- created_by；
- created_at。

### 5.8 screening_results

- task_id；
- resume_version_id；
- candidate_code；
- eligibility；
- human_disposition；
- total_score；
- skill_score；
- experience_score；
- project_score；
- evidence_coverage；
- reason_json；
- created_at。

### 5.9 evidence

- result_id；
- field_key；
- quote；
- page_no；
- paragraph_no；
- char_start；
- char_end；
- source_file_hash；
- source_type；
- resume_version_id。

### 5.10 review_actions

- result_id；
- actor_id；
- action_type；
- old_value；
- new_value；
- reason；
- confirmation_token_id；
- created_at。

### 5.11 audit_events

- actor_id；
- action；
- request_id；
- task_id；
- input_hash；
- output_hash；
- model_version；
- prompt_version；
- rule_version；
- created_at。

### 5.12 agent_threads / messages / tool_invocations

- agent_threads：user_id、current_context、created_at；
- agent_messages：thread_id、role、content、created_at；
- tool_invocations：thread_id、tool_name、arguments_masked、result_masked、duration_ms、status、error_code。

---

## 6. API 设计

统一前缀：

```text
/api/v1
```

### 6.1 认证与用户

```text
POST /auth/login
POST /auth/logout
GET  /users/me
GET  /users
PATCH /users/{id}/role
```

### 6.2 岗位

```text
GET  /jobs
POST /jobs
GET  /jobs/{id}
POST /jobs/{id}/parse
GET  /jobs/{id}/versions
POST /jobs/{id}/versions
```

### 6.3 文件与批次

```text
POST /files/upload
GET  /files/{id}
POST /resume-batches
GET  /resume-batches/{id}
POST /resume-batches/{id}/retry-failed
```

### 6.4 任务

```text
POST /screening-tasks
GET  /screening-tasks/{id}
POST /screening-tasks/{id}/cancel
GET  /screening-tasks/{id}/events
```

### 6.5 结果与证据

```text
GET  /screening-tasks/{id}/results
GET  /screening-results/{id}
GET  /evidence/{id}
GET  /candidates/{candidate_code}
GET  /screening-tasks/{id}/export.csv
GET  /screening-tasks/{id}/export.json
GET  /screening-tasks/{id}/report.pdf
```

### 6.6 复核与面试

```text
GET  /review-queue
POST /review-actions
POST /screening-results/{id}/resolve-unknown
POST /screening-results/{id}/human-disposition
POST /interview-questions
PATCH /interview-questions/{id}
POST /review-comments
PATCH /review-comments/{id}
```

### 6.7 Agent

```text
POST /agent/threads
GET  /agent/threads/{id}
POST /agent/threads/{id}/messages
GET  /agent/threads/{id}/events
POST /agent/confirmations
POST /agent/confirmations/{token}/execute
```

### 6.8 SSE 事件

```text
task_status
parse_progress
tool_started
tool_completed
tool_failed
agent_message
confirmation_required
```

---

## 7. 评分与规则

### 7.1 总分

```text
total_score = 0.50 * skill_score
            + 0.30 * experience_score
            + 0.20 * project_score
```

### 7.2 技能分

```text
skill_score =
  Σ(skill_weight × match_factor) / Σ(skill_weight) × 100
```

```text
direct = 1.0
adjacent = 0.6
missing = 0
```

### 7.3 经验分

- 全职按月累计；
- 实习单独统计，默认不计入硬性年限；
- 重叠区间去重；
- 空档期不补；
- ongoing 按任务创建日期计算；
- 日期缺失返回 unknown。

### 7.4 项目分

```text
项目分 =
  技能相关性 40%
+ 业务领域相关性 30%
+ 岗位职责相似度 20%
+ 证据充分度 10%
```

证据充分度由证据数量、完整性和可定位性确定，不使用模型自报置信度。

### 7.5 同分排序

1. 总分降序；
2. 证据覆盖率降序；
3. 相关经验降序；
4. candidate_code 升序。

---

## 8. 安全与公平

### 8.1 敏感信息

- 联系方式加密；
- 默认掩码；
- 明文查看需权限、原因和审计；
- 排序只用 candidate_code 和能力字段；
- 日志不写完整明文。

### 8.2 威胁模型

- 越权访问；
- 简历 Prompt 注入；
- 恶意文件；
- 超大文件；
- 伪造确认令牌；
- 重复创建任务；
- 审计篡改；
- 工具参数注入；
- 敏感字段进入排序。

### 8.3 控制措施

- JWT + RBAC + 对象级权限；
- 文件 MIME、扩展名、大小和哈希校验；
- 文档作为不可信文本；
- 确认令牌单次使用、短过期、参数绑定；
- 任务幂等键；
- 审计只追加；
- 排序 DTO 白名单；
- 反事实公平测试；
- 关键写操作二次确认。

---

## 9. 异步任务与错误恢复

### 9.1 Celery 任务

- 简历解析；
- 批量筛选；
- 面试题批量生成；
- 报告导出。

### 9.2 重试

- 瞬时网络/限流可自动重试 2 次；
- Schema、权限、损坏文件不自动重试；
- 写操作需幂等键；
- 失败保留原文件和错误；
- 支持只重试失败文件。

### 9.3 任务错误码

```text
unsupported_file_type
file_too_large
empty_document
corrupted_file
unsupported_scanned_pdf
llm_timeout
llm_schema_invalid
tool_timeout
permission_denied
task_cancelled
```

---

## 10. 性能与可观测

| 指标 | 初始目标 |
|---|---:|
| 普通只读接口 | P95 ≤ 2 秒 |
| Agent 首次有效响应 | P95 ≤ 8 秒 |
| Agent 简单完整回答 | P95 ≤ 20 秒 |
| 写操作预览 | P95 ≤ 8 秒 |
| 单份文本简历解析 | P95 ≤ 60 秒 |
| 20 份简历完整筛选 | P95 ≤ 10 分钟 |

记录：

- API P50/P95；
- Agent first response；
- Agent complete response；
- 工具 P50/P95；
- 模型 P50/P95；
- 队列等待；
- 失败率；
- 重试率；
- token 和成本。

性能目标为初始设计目标，最终以固定环境实测报告为准。

---

## 11. 评测与验收

### 11.1 数据

- 20 份虚构简历；
- 5 份虚构 JD；
- 30+ 条评测用例；
- 单栏、双栏、表格、损坏文件和缺失字段；
- 敏感属性对照样本。

### 11.2 指标

- 字段级抽取准确率；
- 关键字段准确率；
- 硬性条件过滤准确率；
- 证据覆盖率；
- 可解释性抽检通过率；
- 公平性通过率；
- 降级成功率；
- Agent 意图、工具、参数和任务完成率；
- 提示注入拦截率；
- P50/P95 和成本。

### 11.3 报告

- 版本、环境、模型、Prompt、规则、权重；
- 数据集哈希；
- 样本数；
- 实测结果；
- 失败样本；
- 结论和后续改进。

---

## 12. 部署

```yaml
services:
  frontend:
    build: ./frontend
  backend:
    build: ./backend
  worker:
    build: ./backend
    command: celery -A app.worker worker
  mysql:
    image: mysql:8.0
  redis:
    image: redis:7
  minio:
    image: minio/minio
```

环境变量：

```text
DATABASE_URL
REDIS_URL
MINIO_ENDPOINT
MINIO_ACCESS_KEY
MINIO_SECRET_KEY
LLM_BASE_URL
LLM_API_KEY
LLM_MODEL
JWT_SECRET
```

密钥不得提交仓库。

---

## 13. GitHub 协作

- GitHub 仓库：https://github.com/zhayangyu520/resume-screening-agent
- 所有工作包对应 Issue；
- 组员从 main 创建 `feat/WP-XX-姓名`；
- 完成后创建 PR；
- 技术负责人 Review 后合并；
- 不直接推送 main；
- 不强制推送；
- 不提交敏感信息；
- AI 可以执行命令和测试，但必须保留真实结果并人工确认业务含义；
- 贡献以 Issue、PR、commit 和验收输出为准。

---

## 14. 待定与后续冻结

以下内容属于实现阶段的技术冻结和验证项，不阻塞本 PRD 评审：

- 最终数据库字段、索引和迁移文件；
- OpenAPI 详细 Schema 和示例；
- 具体模型供应商、模型名称和线上版本；
- 管理员最终确认的权重模板；
- 页面低保真线框图和高保真视觉稿；
- 性能测试参考环境和实测数据；
- 评测集真实运行结果和失败案例；
- 最终代码提交和演示视频。
