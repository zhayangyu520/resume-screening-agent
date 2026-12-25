# 智能简历筛选与招聘助手

> 独立课程项目工作空间  
> 项目负责人/技术负责人：杨英杰  
> 当前阶段：工作包已认领、PRD v1.0 完成、项目骨架与共享契约已建立  
> GitHub：https://github.com/zhayangyu520/resume-screening-agent

## 项目定位

面向招聘人员的小型企业单租户智能筛选辅助系统：

- 解析 PDF、DOCX、Markdown 简历和岗位 JD；
- 执行可解释的硬性条件过滤与候选人排序；
- 使用 Agent + LangGraph 处理自然语言请求；
- 所有结论绑定原文证据；
- 支持人工复核、公平性约束和全流程审计。

## 技术栈

- Python 3.11 + FastAPI + Pydantic v2
- LangGraph + OpenAI-compatible DeepSeek API
- MySQL 8.0 + SQLAlchemy 2 + Alembic
- Redis + Celery
- MinIO
- React 18 + TypeScript + Vite + Ant Design 5
- Docker Compose
- GitHub Actions

## 快速启动

1. 复制环境变量模板：

```powershell
Copy-Item .env.example .env
```

2. 启动全部服务：

```powershell
docker compose up -d --build
```

3. 访问：

```text
前端：http://localhost:3000
后端 API：http://localhost:8000
OpenAPI：http://localhost:8000/docs
MinIO Console：http://localhost:9101
```

默认 `LLM_MODE=mock`，不会调用真实模型。需要使用 DeepSeek 时，在本地 `.env` 中设置：

```text
LLM_MODE=real
LLM_API_KEY=你的密钥
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-chat
```

不要把 `.env` 或 API Key 提交到 GitHub。

## 演示账号初始化

本地数据库迁移完成后，可运行以下命令创建三个虚构演示账号：

```powershell
docker compose exec backend python -m app.scripts.seed_users
```

演示账号：

```text
recruiter / Recruiter@123
reviewer  / Reviewer@123
admin     / Admin@123
```

这些账号只用于本地开发和课堂演示。正式使用前必须修改密码，并在本地 `.env` 中设置至少 32 字节的 `JWT_SECRET`。

## 常用命令

```powershell
docker compose ps
docker compose logs -f
docker compose down
docker compose build backend worker frontend
```

## 筛选任务自动重试与死信队列

筛选任务只对任务级基础设施瞬态异常自动重试，例如超时、连接失败、数据库短暂不可用、Redis/Kombu 临时错误。单份简历解析失败仍以 `completed_with_errors` 结束，由人工点击“重试失败文件”，不会自动重试整个任务。

默认策略：

```text
TASK_RETRY_ENABLED=true
TASK_MAX_RETRIES=3
TASK_RETRY_BACKOFF_SECONDS=5
TASK_RETRY_BACKOFF_MAX_SECONDS=60
TASK_RETRY_JITTER_RATIO=0.2
TASK_DEAD_LETTER_QUEUE=screening.dead_letter
```

- 首次执行失败后最多自动重试 3 次，总计最多 4 次执行；
- 退避按 5s → 10s → 20s 指数增长，叠加 ±20% 抖动并限制在 60s 内；
- 自动重试耗尽、任务参数无效或未知内部错误会持久化到 `dead_letter_tasks`；
- Celery 配置启用 `acks_late`、`reject_on_worker_lost` 和 `prefetch_multiplier=1`；
- 死信消息副本投递到 `screening.dead_letter` 队列，数据库记录是死信事实源；
- 管理员接口：
  - `GET /api/v1/admin/dead-letters`
  - `GET /api/v1/admin/dead-letters/{dead_letter_id}`
  - `POST /api/v1/admin/dead-letters/{dead_letter_id}/requeue`
  - `POST /api/v1/admin/dead-letters/{dead_letter_id}/discard`

死信重投会恢复任务为 `queued` 并重新派发到 `screening` 队列；如果派发失败，系统自动恢复原来的死信状态。

## 后端本地开发依赖

从仓库根目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e "./backend[dev]"
```

后端运行时依赖已包含文档解析库：`PyMuPDF`、`pdfplumber`、`python-docx`、`Markdown`。拉取最新主分支后，如果本地曾安装过旧依赖，请重新执行上面的安装命令；使用 Docker 时执行：

```powershell
docker compose up -d --build backend worker
```

## 项目结构

```text
backend/      FastAPI、共享 Schema、Agent、Worker、测试
frontend/     React 工作台、页面路由、Agent 侧栏
infra/        Nginx 等基础设施配置
docs/         PRD、架构契约、组员交接和工作包
deliverables/ Word/PDF PRD 交付物
scripts/      构建和验证脚本
.github/     CI、Issue 模板和 PR 模板
```

## 已冻结契约

- [共享契约](docs/architecture/CONTRACTS.md)
- [架构决策 ADR-001](docs/architecture/ADR-001-monorepo-contract-first.md)
- [开发与提交规范](docs/project/开发与提交规范.md)
- [任务完成记录模板](docs/project/任务完成记录/任务完成记录模板.md)
- [代码导览与答辩说明](docs/defense/代码导览与答辩说明.md)
- [项目全景与答辩面试手册](docs/defense/项目全景与答辩面试手册.md)
- [每日项目完成日报模板](docs/project/日报/日报模板.md)
- [PRD v1.0](docs/prd/PRD_v1.0.md)
- [技术附录](docs/prd/TECHNICAL_APPENDIX_v1.0.md)

## 工作包

| 组合 | 负责人 | 工作包 |
|---|---|---|
| A | 杜旭娜 | WP-01、WP-05、WP-11 |
| B | 王鑫钰 | WP-02、WP-03、WP-04 |
| C | 张淑涵 | WP-06、WP-07、WP-08 |
| D | 靳尧玮 | WP-09、WP-10、WP-12 |
| TL | 杨英杰 | 架构、Agent、平台、集成和最终交付 |

所有工作包均通过 GitHub Issue 跟踪。组员从 `main` 创建 `feat/WP-XX-姓名` 分支，提交 PR 后由技术负责人审核合并。

## 当前约束

- 不虚构公司、实习、团队规模、真实用户量和上线事实。
- 项目按生产级设计，但个人项目表述必须真实。
- 所有性能与评测数据在未实测前均标记为设计目标。
