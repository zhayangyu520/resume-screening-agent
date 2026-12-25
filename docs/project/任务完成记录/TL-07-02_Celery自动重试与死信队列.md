# 任务完成记录：TL-07-02 Celery 自动重试与死信队列

> 负责人：杨英杰  
> 完成日期：2026-12-24  
> 分支：`feat/celery-retry-dead-letter`  
> 状态：后端、迁移、死信持久化和管理员 API 已完成；未新增前端管理页面

## 1. 目标

为筛选任务增加生产化可靠性能力：

- Celery 任务级瞬态异常自动重试；
- 最大重试次数与指数退避；
- 重试耗尽或不可重试异常持久化到死信表；
- 死信消息进入独立 `screening.dead_letter` 队列；
- 管理员可查询、重投和丢弃死信；
- 保持单份简历解析失败的现有人工重试语义；
- 保持任务取消、幂等创建和结果唯一约束，不因重试重复写入。

## 2. 实现内容

### 2.1 配置

新增环境变量：

```text
TASK_RETRY_ENABLED=true
TASK_MAX_RETRIES=3
TASK_RETRY_BACKOFF_SECONDS=5
TASK_RETRY_BACKOFF_MAX_SECONDS=60
TASK_RETRY_JITTER_RATIO=0.2
TASK_DEAD_LETTER_QUEUE=screening.dead_letter
```

同步更新：

- `.env.example`
- `docker-compose.yml` 的 backend 和 worker 环境；
- `README.md` 使用说明。

### 2.2 重试分类与退避

新增 `backend/app/services/task_resilience.py`：

- 可重试：`TimeoutError`、`ConnectionError`、SQLAlchemy `OperationalError`、SQLAlchemy 超时、数据库连接失效、Redis/Kombu 临时错误；
- 不可重试：`ValueError`（参数/关联数据错误）、未知内部异常；
- 单份简历解析失败不走任务级自动重试，仍保持 `completed_with_errors`；
- 退避计算：5s → 10s → 20s，后续按指数增长并受 60s 上限约束；
- 抖动比例 ±20%，可在测试中固定为 0；
- 重试次数达到配置上限后停止。

### 2.3 Celery Worker

修改 `backend/app/worker.py`：

- `celery_app` 启用：
  - `task_acks_late=True`
  - `task_reject_on_worker_lost=True`
  - `worker_prefetch_multiplier=1`
- `screening.run_task` 任务显式启用 late ack 和 worker-lost reject；
- 捕获异常后：
  - 调用统一分类和重试决策；
  - 可重试且未超限：更新任务为 `queued`，记录 `retry_count`、`last_error_code`、`next_retry_at`，再调用 Celery `self.retry`；
  - 重试耗尽或不可重试：写入死信表、更新任务为 `failed`、写审计，并向 `screening.dead_letter` 投递通知副本；
  - 取消任务不重试、不进死信；
  - 携带原始 `trace_id` 到重试日志和死信记录。
- 新增 `screening.dead_letter` 任务定义；
- `execute_screening_task` 回滚和任务落库逻辑保持不变，避免破坏既有事务边界。

### 2.4 数据库与迁移

在 `ScreeningTask` 增加：

- `retry_count`
- `max_retries`
- `last_error_code`
- `next_retry_at`
- `dead_lettered_at`

新增 `DeadLetterTask` 表 `dead_letter_tasks`：

- 原任务关联；
- Celery task ID；
- 任务名、队列名；
- 参数和 kwargs 快照；
- 错误码、异常类型、脱敏错误摘要；
- 已重试次数与最大次数；
- `trace_id`；
- 状态：`dead_lettered / requeued / discarded`；
- 处理人、处理时间、处理备注；
- 创建/更新时间。

新增迁移：

```text
backend/alembic/versions/20261224_0006_celery_retry_dead_letter.py
```

在独立 MySQL 8 实例验证：

```text
upgrade head -> 20261224_0006 (head)
downgrade 20261223_0005 -> 20261223_0005
upgrade head -> 20261224_0006 (head)
```

首次 downgrade 发现 MySQL 外键索引删除顺序问题，已改为直接删除死信表后删除任务字段，并重新从空库验证通过。

### 2.5 死信服务与管理员 API

新增 `backend/app/services/dead_letters.py`：

- 幂等记录死信；
- 安全错误摘要，不保存 SQL、路径、密钥和原始异常文本；
- 分页查询与状态过滤；
- 人工重投：恢复任务为 `queued`、重置重试次数并重新派发；
- 重投派发失败时恢复原死信和任务状态，返回 503；
- 丢弃：保留任务 `failed`，只更新死信状态与审计；
- 所有重投、丢弃、派发失败写审计事件。

新增管理员接口：

```text
GET  /api/v1/admin/dead-letters
GET  /api/v1/admin/dead-letters/{dead_letter_id}
POST /api/v1/admin/dead-letters/{dead_letter_id}/requeue
POST /api/v1/admin/dead-letters/{dead_letter_id}/discard
```

仅 `admin` 角色可访问，沿用项目 RBAC 依赖。

## 3. 验收结果

- 新增 14 项自动化测试；
- 后端全量：`306 passed in 100.20s`；
- 评测基础设施：`24 passed in 3.94s`；
- Ruff：通过；
- mypy（4 个新增/变更核心模块）：通过；
- Docker Compose 配置：通过；
- Alembic MySQL 8 升级、回退、再升级：通过；
- 未调用真实 DeepSeek，保持 `LLM_MODE=mock`。

## 4. 设计边界

- 本功能处理的是**任务级基础设施异常**；单份简历解析失败不是 Celery 任务重试，而是业务降级与人工重试失败文件。
- `dead_letter_tasks` 是死信事实源；`screening.dead_letter` 是通知/保留队列，当前 compose 的普通 worker 不消费该队列，避免死信被自动吞掉。
- 管理员 API 已提供，前端死信管理页面本轮未实现。
- 没有做真实 Redis/MySQL 宕机、Worker 强杀等混沌测试；已验证 Celery 配置、异常分类、退避、状态持久化和 API 行为。
- 未实现死信自动清理/保留期限策略，后续可按生产要求增加。