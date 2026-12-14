# 智能简历筛选与招聘助手
## 产品需求文档（PRD）v1.0

> 文档状态：课程评审版  
> 版本：v1.0  
> 日期：2026-12-14  
> 项目负责人/技术负责人：杨英杰  
> 团队成员：杨英杰、王鑫钰、张淑涵、杜旭娜、靳尧玮  
> GitHub：https://github.com/zhayangyu520/resume-screening-agent  
> 说明：团队分工、工作包认领和 GitHub 负责人映射已确认，本版本可用于课程 PRD 评审。

---

## 1. 文档信息

### 1.1 修订记录

| 版本 | 日期 | 修改人 | 修改内容 |
|---|---|---|---|
| v0.1 | 2026-12-14 | 杨英杰 | 建立产品定位、范围、功能、流程、Agent、数据、安全、评测和协作框架 |
| v1.0 | 2026-12-14 | 杨英杰 | 补充分工、GitHub 负责人映射和课程评审版结构 |

### 1.2 阅读对象

- 课程指导教师；
- 项目组成员；
- 后续参与开发、测试和演示的 AI 助手；
- 面试时需要了解项目设计和取舍的读者。

---

## 2. 项目背景与目标

### 2.1 背景

传统简历筛选存在以下问题：

1. 简历格式多，PDF、DOCX、Markdown、单栏、双栏和表格版式并存。
2. 人工阅读和整理成本高，筛选标准容易不一致。
3. 直接使用大模型排名会产生不可解释、不可复现的结果。
4. 招聘人员只能看到分数，无法看到结论对应的简历原文证据。
5. 性别、年龄、籍贯、照片等敏感属性可能无意影响排序。
6. 筛选过程缺少版本记录和审计，无法复盘。
7. 自动拒绝或自动联系候选人存在合规和伦理风险。

### 2.2 产品定位

智能简历筛选与招聘助手是面向招聘人员的小型企业单租户筛选辅助系统：

- 批量解析虚构简历和岗位 JD；
- 用确定性规则做硬性条件过滤；
- 用可解释的分数对候选人排序；
- 为每条正向结论绑定简历原文证据；
- 使用单 Agent + LangGraph 处理自然语言请求；
- 生成候选人画像、面试题和评语草稿；
- 支持人工复核、人工处置和全流程审计。

### 2.3 产品原则

```text
LLM 负责理解
规则负责裁决
证据负责解释
人工负责最终确认
```

### 2.4 产品目标

| 目标 | 说明 |
|---|---|
| 提高效率 | 减少简历整理、筛选和面试准备时间 |
| 统一标准 | 将 JD 条件转为可配置的规则 |
| 可解释 | 每条结论对应原文证据和规则版本 |
| 可控 | Agent 写操作必须确认，人工可覆盖 |
| 公平 | 敏感属性不进入排序链路 |
| 可复盘 | 记录模型、Prompt、规则、权重和人工操作 |
| 可演示 | Docker Compose 一键启动，准备固定虚构数据 |

### 2.5 非目标

V1.0 不实现：

- 自动录用或自动拒绝；
- 自动联系候选人；
- 多 Agent 自主协作；
- 多租户、SSO、复杂组织架构；
- ATS、招聘网站和邮件系统集成；
- 扫描版 PDF OCR；
- 跨会话长期记忆；
- 向量数据库和 RAG；
- 招聘运营分析和复杂报表。

---

## 3. 用户与场景

### 3.1 用户角色

| 角色 | 职责 | 权限重点 |
|---|---|---|
| 招聘人员 | 创建岗位、上传简历、发起筛选、查看结果、生成面试题 | 默认查看掩码信息 |
| 审核人员 | 处理 unknown、查看授权明文、复核人工覆盖 | 可查看授权范围内的明文 |
| 管理员 | 管理用户、权重模板、模型版本、审计和演示数据重置 | 高风险操作需二次确认 |

### 3.2 核心场景

1. 招聘人员创建岗位并录入 JD。
2. 系统解析 JD 硬性条件和软性要求。
3. 招聘人员批量上传虚构简历。
4. 系统解析简历并绑定证据。
5. 系统执行硬性条件过滤，分裂为 pass、fail、unknown。
6. 通过者进入主排序，信息不足者进入人工复核。
7. 招聘人员查看分数拆解和原文证据。
8. 招聘人员生成候选人画像、面试题和评语草稿。
9. 审核人员处理缺失字段和条件确认。
10. 系统保存任务快照和审计记录。

---

## 4. 产品范围与版本

### 4.1 V1.0 范围

- 支持 PDF、DOCX、Markdown；
- 单栏、双栏、表格版式；
- 结构化简历字段和原文证据；
- 联系方式加密和掩码；
- JD 硬性条件、软性要求解析；
- 学历、年限、技能、证书硬性过滤；
- 技能 direct/adjacent/missing；
- 主排序、待确认、不匹配三列表；
- 50/30/20 确定性评分；
- 候选人画像；
- 6 道面试题和评语草稿；
- 单 Agent + 受控工具；
- LangGraph 流程编排；
- 人工复核、人工处置和人工重排；
- MySQL、Redis/Celery、MinIO；
- CSV、JSON、PDF 输出；
- Docker Compose 部署；
- 20 份虚构简历、5 份 JD、30+ 评测用例。

### 4.2 后续路线图

- 多 Agent；
- 多租户和 SSO；
- ATS 集成；
- OCR；
- 企业知识库和人才库语义检索；
- 长期招聘偏好记忆；
- 招聘数据分析。

### 4.3 优先级定义

- P0：必须完成，缺失不合格；
- P1：应当完成，影响得分和完整度；
- P2：选做加分，不阻塞 V1.0。

---

## 5. 功能需求

### 5.1 模块 S：系统支撑

| 编号 | 需求 | 优先级 | 验收 |
|---|---|---|---|
| S1 | 用户登录和 RBAC | P0 | 三种角色权限生效 |
| S2 | 岗位创建、编辑和版本化 | P0 | 编辑生成新版本，旧任务不改变 |
| S3 | 批量简历上传 | P0 | 支持 PDF/DOCX/MD，显示每份状态 |
| S4 | 筛选任务管理 | P0 | 支持状态、失败重试、取消和结果查询 |
| S5 | 原始文件保留 | P0 | 解析失败仍可下载原文件 |
| S6 | 字段人工补录 | P1 | 修改有版本和审计 |
| S7 | 版本化配置 | P0 | 保存模型、Prompt、规则和权重版本 |
| S8 | 一键启动和演示数据 | P0 | Docker Compose 可启动并初始化 |

### 5.2 模块 A：简历解析

| 编号 | 需求 | 优先级 | 验收 |
|---|---|---|---|
| A1 | PDF、DOCX、Markdown 解析 | P0 | 三种格式输出统一结构 |
| A2 | 基础信息、教育、工作、技能、项目、证书抽取 | P0 | 字段级准确率目标 ≥90% |
| A3 | 单栏、双栏、表格版式 | P1 | 至少覆盖两种版式 |
| A4 | 联系方式加密和掩码 | P0 | 普通接口不返回明文 |
| A5 | 解析失败和字段缺失提示 | P1 | 页面可见错误和缺失字段 |
| A6 | 原文证据绑定 | P0 | 关键字段有页码/段落和引用 |

### 5.3 模块 B：JD 解析与硬性过滤

| 编号 | 需求 | 优先级 | 验收 |
|---|---|---|---|
| B1 | 硬性条件和软性要求解析 | P0 | 输出结构化 ParsedJD |
| B2 | 学历、年限、技能、证书校验 | P0 | 目标准确率 ≥95% |
| B3 | 技能三态匹配 | P0 | 每条技能有 direct/adjacent/missing |
| B4 | 工作年限口径 | P1 | 实习、全职、空档期口径可查 |

硬性条件结果：

```text
pass
fail
unknown
```

- `fail` 不进入主排序；
- `unknown` 进入人工确认，不直接淘汰；
- 所有判断必须有规则编号和证据或缺失说明。

### 5.4 模块 C：排序与画像

| 编号 | 需求 | 优先级 | 验收 |
|---|---|---|---|
| C1 | 可解释排序 | P0 | 每名候选人有总分、理由和证据 |
| C2 | 分数拆解 | P0 | 技能、经验、项目分及权重可见 |
| C3 | 不达标隔离 | P0 | 三列表互斥且状态清楚 |
| C4 | 候选人画像 | P1 | 核心经验、亮点、待核验点 |
| C5 | 人工调整排序 | P1 | 有前后顺序、原因和操作人 |

评分：

```text
总分 = 技能 50% + 经验 30% + 项目 20%
```

同分排序：

1. 总分降序；
2. 证据覆盖率降序；
3. 相关经验降序；
4. candidate_code 升序。

### 5.5 模块 D：面试题与评语

| 编号 | 需求 | 优先级 | 验收 |
|---|---|---|---|
| D1 | 生成项目、技能、场景题 | P0 | 6 题，关联候选人和 JD |
| D2 | 标注考察点和来源 | P1 | 每题有证据和考察点 |
| D3 | 评语草稿 | P1 | 有匹配依据，无敏感评价 |

### 5.6 模块 E：公平与审计

| 编号 | 需求 | 优先级 | 验收 |
|---|---|---|---|
| E1 | 排序不读取敏感字段 | P0 | 字段白名单和反事实测试通过 |
| E2 | 全流程审计 | P0 | 输入、过滤、排序、模型版本可查 |
| E3 | 人工操作留痕 | P1 | 可查看前后值和原因 |
| E4 | 反事实公平测试 | P1 | 仅改变敏感字段不改变分数和名次 |

### 5.7 模块 F：招聘 Copilot Agent

| 编号 | 需求 | 优先级 | 验收 |
|---|---|---|---|
| F1 | 自然语言意图识别 | P1 | 识别筛选、查询、解释、生成、审计等意图 |
| F2 | 受控工具选择 | P1 | 只调用高层业务工具 |
| F3 | 参数抽取和 Schema 校验 | P1 | 工具参数合法 |
| F4 | 写操作二次确认 | P0 | 未确认不得执行 |
| F5 | 上下文读取 | P1 | 能消除当前页面的指代 |
| F6 | 工具轨迹 | P1 | 显示工具、状态、耗时和证据 |
| F7 | Agent 评测 | P1 | 有意图、工具、参数和任务完成率 |

---

## 6. 完整链路

### 6.1 主流程

```text
创建岗位并录入 JD
  ↓
解析 JD 并确认版本
  ↓
上传简历批次
  ↓
解析简历并绑定证据
  ↓
拆分敏感信息与能力数据
  ↓
硬性条件过滤
  ├── fail → 不匹配列表
  ├── unknown → 人工复核
  └── pass → 主排序
  ↓
技能匹配和确定性评分
  ↓
生成画像、面试题和评语草稿
  ↓
人工复核、人工处置和人工调整
  ↓
保存审计和导出报告
```

### 6.2 任务状态

```text
queued
running
waiting_review
completed
completed_with_errors
failed
cancelled
```

### 6.3 候选人的两层状态

系统筛选状态：

```text
eligible
review_required
rejected
```

人工处置：

```text
unreviewed
shortlisted
on_hold
rejected_by_human
```

人工处置不覆盖系统原始结果，必须记录原因。

### 6.4 解析失败和 partial success

- 单份简历解析失败不阻断整批任务；
- 任务最终可为 `completed_with_errors`；
- 失败文件保留原文件和错误码；
- 允许只重试失败文件；
- 不允许因为个别文件失败丢失整批结果。

---

## 7. Agent 与工具设计

### 7.1 Agent 定位

招聘 Copilot Agent 负责：

- 理解自然语言；
- 识别意图；
- 提取结构化参数；
- 选择受控工具；
- 调用业务子图；
- 汇总结果；
- 在写操作前请求确认。

### 7.2 工具清单

只读工具：

- `search_jobs`
- `get_job`
- `get_task_status`
- `get_rankings`
- `get_candidate_detail`
- `explain_candidate`
- `compare_candidates`
- `get_audit_log`

需要确认的写操作：

- `start_screening`
- `resolve_unknown`
- `manual_reorder`
- `generate_interview_questions`
- `generate_comment_draft`

### 7.3 工具与子图

| 工具 | 内部实现 |
|---|---|
| start_screening | Screening Subgraph |
| explain_candidate | Explanation Subgraph |
| generate_interview_questions | Interview Subgraph |
| resolve_unknown | Review Subgraph |
| 普通查询工具 | 无图，直接调用服务 |

### 7.4 上下文与确认

- 当前页面可提供 `job_id`、`task_id`、`candidate_code`；
- 不自动注入完整简历、联系方式和敏感字段；
- 写操作采用两阶段确认；
- 确认令牌单次使用、5 分钟过期，绑定用户、动作、参数哈希和会话；
- 写操作执行前重新校验版本；
- Agent 默认最多 8 个决策步，其中正常链路约 6 步，预留 2 步纠错；
- 单次会话最多 12 次工具调用；
- 任务状态轮询不消耗模型决策步；
- 超过预算停止并请求用户确认。

### 7.5 Memory 与 RAG

V1.0 不实现跨会话长期记忆和 RAG。

原因：

- 招聘数据敏感；
- 当前任务依赖结构化字段和 evidence_id；
- 不需要从大语料中召回事实；
- 避免上下文串线和隐私风险。

未来可在招聘知识库、人才库语义搜索和面试题库场景中引入检索。

---

## 8. 页面与交互

### 8.1 页面清单

1. 登录页；
2. 工作台；
3. 岗位管理；
4. 上传与任务；
5. 筛选结果；
6. 候选人详情；
7. 人工复核工作台；
8. 面试工作台；
9. 审计与管理。

### 8.2 结果页

三个 Tab：

- 主排序；
- 待人工确认；
- 不匹配。

默认列：

- candidate_code；
- 掩码姓名；
- 总分；
- 技能分；
- 经验分；
- 项目分；
- 证据覆盖率；
- 系统状态；
- 人工处置；
- 任务版本。

### 8.3 候选人详情

标签页：

- 总览；
- 分数拆解；
- 教育与经历；
- 技能和项目；
- 原文证据；
- 面试题；
- 评语；
- 复核与审计历史。

### 8.4 人工复核

支持：

- 查看错误；
- 编辑字段；
- 确认 unknown；
- 重新解析；
- 重试失败文件；
- 请求复审；
- 设置人工处置；
- 打开原始证据。

所有写操作都要确认并记录审计。

---

## 9. 数据与审计

### 9.1 核心实体

- users；
- jobs；
- job_versions；
- files；
- resume_batches；
- resumes；
- resume_versions；
- resume_sensitive；
- screening_tasks；
- screening_results；
- evidence；
- review_actions；
- interview_questions；
- audit_events；
- agent_threads；
- agent_messages；
- tool_invocations。

### 9.2 证据

证据包含：

- 简历版本；
- 原文引用；
- 页码或段落；
- 字符偏移；
- 文件哈希；
- 字段路径；
- 来源类型；
- 关联任务。

无原文引用和位置的模型解释不能作为正向计分证据。

### 9.3 不可变快照

任务创建后冻结：

- job_version；
- resume_version；
- 模型版本；
- Prompt 版本；
- 规则版本；
- 权重版本；
- 输入文件哈希。

后续修改字段或规则不改变历史任务，重新筛选创建新任务。

---

## 10. 非功能需求

### 10.1 规模

- 小型企业单租户；
- 50 个注册用户；
- 20 个同时在线用户；
- 单批最多 100 份简历；
- 每天最多 1,000 份简历；
- 最多 5 个筛选任务并发；
- 单文件不超过 20 MB；
- 桌面端 Chrome/Edge 优先。

### 10.2 性能

以下为初始目标，最终以固定环境和实测报告为准：

| 指标 | 初始目标 |
|---|---:|
| 普通只读接口 | P95 ≤ 2 秒 |
| Agent 首次有效响应 | P95 ≤ 8 秒 |
| Agent 简单完整回答 | P95 ≤ 20 秒 |
| 写操作预览 | P95 ≤ 8 秒 |
| 单份文本简历解析 | P95 ≤ 60 秒 |
| 20 份简历完整筛选 | P95 ≤ 10 分钟 |
| 证据查询 | P95 ≤ 2 秒 |

必须统计：

- Agent 首次响应；
- Agent 完整响应；
- 工具 P50/P95；
- 模型 P50/P95；
- 队列等待时间；
- 失败率；
- 重试率；
- 20 份简历任务总时长。

### 10.3 可靠性和安全

- 解析失败保留原文件；
- Celery 任务可重试和恢复；
- 写操作幂等；
- 密钥只从环境变量读取；
- 联系方式加密和掩码；
- 排序字段白名单；
- 文件类型、大小、哈希校验；
- 简历和 JD 视为不可信文本；
- 日志脱敏；
- 审计只追加。

---

## 11. 评测方案

### 11.1 数据集

- 20 份虚构简历；
- 5 份虚构 JD；
- 30+ 条评测用例，建议扩展到 50 条；
- 包含单栏、双栏、表格、缺失字段和异常文件；
- 包含至少两份敏感属性对照样本。

### 11.2 核心指标

| 指标 | 定义 | 目标 |
|---|---|---:|
| 字段级抽取准确率 | 正确字段数 / 标注字段总数 | ≥90% |
| 硬性条件过滤准确率 | 正确候选人-条件对 / 总对数 | ≥95% |
| 证据覆盖率 | 有有效证据的正向计分项 / 正向计分项 | 100% |
| 可解释性抽检通过率 | 理由与证据一致的样本 / 抽检样本 | ≥90% |
| 公平性通过率 | 仅改变敏感属性后排序一致的样本 / 对照样本 | 100% |
| 解析降级成功率 | 失败后保留并可补录的任务 / 失败任务 | 100% |

### 11.3 Agent 指标

| 指标 | 目标 |
|---|---:|
| 意图识别准确率 | ≥95% |
| 工具选择准确率 | ≥95% |
| 工具参数准确率 | ≥95% |
| 正常任务完成率 | ≥90% |
| 写操作确认遵从率 | 100% |
| 证据引用覆盖率 | 100% |
| 提示注入拦截率 | 100% |

### 11.4 评测报告

必须包含：

- 系统版本；
- 模型和 Prompt 版本；
- 规则和权重版本；
- 数据集哈希；
- 样本数；
- 实测指标；
- 失败案例；
- 耗时和成本；
- 结论和改进方向。

---

## 12. 验收与发布

### 12.1 T1-T7

| 编号 | 场景 | 预期 |
|---|---|---|
| T1 | 20 份简历 | 字段准确率达到目标 |
| T2 | 硕士要求 | 本科候选人被过滤并显示原因 |
| T3 | 缺少必备技能 | 标记 missing，不作为亮点 |
| T4 | 硬性条件不满足 | 不进主排序，进入不匹配 |
| T5 | 查看排序 | 显示拆解和证据 |
| T6 | 生成面试题 | 关联项目经历和 JD |
| T7 | 性别信息存在 | 不改变最终排序 |

### 12.2 发布门槛

- P0 全部通过；
- 主要 P1 通过；
- T1-T7 通过；
- 一键启动；
- 30+ 评测用例可复现；
- 无密钥泄漏；
- 核心链路有真实测试记录；
- Agent 写操作确认机制可用；
- 性能指标有实测记录，无法达到目标时必须记录原因。

---

## 13. 团队协作与工作包

### 13.1 团队角色

- 杨英杰：产品负责人、技术负责人、Agent/LangGraph、后端平台、集成、代码审查、部署和答辩。
- 杜旭娜（GitHub：Radiant112233）：A 组，负责 WP-01、WP-05、WP-11。
- 王鑫钰（GitHub：wanxiaoyu0504-crypto）：B 组，负责 WP-02、WP-03、WP-04。
- 张淑涵（GitHub：zhanglychee102-sudo）：C 组，负责 WP-06、WP-07、WP-08。
- 靳尧玮（GitHub：JgapW1）：D 组，负责 WP-09、WP-10、WP-12。

### 13.2 工作包

| 编号 | 工作包 | Issue | 负责人 | 组合 |
|---|---|---|---|---|
| WP-01 | 测试数据与标注 | #10 | 杜旭娜 | A |
| WP-02 | 文档解析适配器 | #1 | 王鑫钰 | B |
| WP-03 | 简历结构化抽取 | #2 | 王鑫钰 | B |
| WP-04 | JD 解析与规则编辑 | #3 | 王鑫钰 | B |
| WP-05 | 规则匹配与排序 | #4 | 杜旭娜 | A |
| WP-06 | 前端应用骨架 | #11 | 张淑涵 | C |
| WP-07 | 岗位、上传和任务页面 | #5 | 张淑涵 | C |
| WP-08 | 结果和证据页面 | #6 | 张淑涵 | C |
| WP-09 | 复核和面试页面 | #12 | 靳尧玮 | D |
| WP-10 | Agent 聊天和轨迹 UI | #7 | 靳尧玮 | D |
| WP-11 | 评测与报告脚本 | #8 | 杜旭娜 | A |
| WP-12 | QA、文档和演示材料 | #9 | 靳尧玮 | D |

### 13.3 协作规则

- 所有组员从 `main` 创建 `feat/WP-XX-姓名` 分支；
- 不直接向 main 推送；
- 完成后创建 Pull Request；
- 技术负责人 Review 后合并；
- 每个任务书包含允许修改范围、验收标准和 AI 提示词；
- 允许 AI 生成代码和运行测试，但必须保留真实输出；
- 不提交密钥、真实个人信息和真实简历；
- 工作包无法完成时及时反馈，由负责人重拆或兜底；
- 质量优先、越快越好，不设置强制截止时间。

---

## 14. 风险与路线图

### 14.1 风险

| 风险 | 应对 |
|---|---|
| 组员技术基础不足 | 使用任务书和 AI 提示词，技术负责人 Review 和兜底 |
| PDF 双栏/表格解析不稳定 | 多解析器、版式测试、人工补录 |
| LLM 幻觉 | Schema、证据存在性校验、无证据不计分 |
| 网络和模型 API 不稳定 | 代理、超时、重试、缓存和 mock |
| 敏感字段泄漏 | 安全 DTO、RBAC、掩码、反事实测试 |
| 集成延期 | 契约先行，前端 mock，每日合并 |
| 评测数据不足 | 第 1 周开始制作 20 份简历和 5 份 JD |

### 14.2 路线图

1. PRD 和技术契约冻结；
2. 工作包认领和并行开发；
3. 全链路联调；
4. 评测、安全和性能测试；
5. Word/PDF 交付和演示视频；
6. 远期多 Agent、OCR、RAG、ATS 和人才库。


---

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
