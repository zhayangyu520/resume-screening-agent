# TL-07-01 筛选任务 Worker 执行链完成记录

> 负责人：杨英杰
> 完成日期：2026-12-16
> 状态：阶段完成（离线单测、20 份真实演示数据、真实 Docker Compose API E2E 均通过；性能与浏览器 E2E 待补）
> 相关提交：`8ab5b33`（WP-05 契约修复）、`00cd23a`（Worker 执行链）
> 关联 PR：WP-05 `#18` 已合并，合并提交 `869be99`

## 1. 目标

把 WP-02 文档解析、WP-03 简历抽取、WP-04 JD 解析、WP-05 规则匹配与排序接入筛选任务执行器，由 Celery Worker 完成：

```text
StoredFile（MinIO/文件）
  -> WP-02 parse_document
  -> WP-03 extract_resume
  -> ResumeVersion.parsed_json
  -> WP-04 ParsedJD
  -> WP-05 rank_candidates
  -> screening_results + evidence 落库
  -> task.status / progress / audit
```

## 2. 完成内容

### 2.1 筛选任务执行器

新增 `backend/app/services/screening_runner.py`：

- 按批次读取 `StoredFile`，同一任务重试复用已有 `Resume`/`ResumeVersion`；
- 调用 `parse_document` 和 `extract_resume`；
- 已有成功/部分成功/人工复核的 `ResumeVersion` 直接复用，不重复消耗模型；
- 调用 WP-04 `ParsedJD` 和 WP-05 `rank_candidates`；
- 结果写入 `screening_results`，证据写入 `evidence`；
- 证据编号由原始 `EV-...` 映射为数据库 `EVID-{id}`，同步重写：
  - `skill_matches_json.evidence_ids`
  - `hard_conditions_json.evidence_ids`
- 单个文件读取/解析失败不拖垮整批：
  - 该文件版本标记 `failed`；
  - 该候选人生成 `review_required`、无分数、人工复核理由；
  - 任务状态变为 `completed_with_errors`。
- 任务重试时清理同任务旧结果/证据后重建，已完成任务重入直接返回摘要；
- 写审计事件 `screening_task.completed` 或 `screening_task.completed_with_errors`；
- 捕获灾难性异常时任务标记 `failed`，错误信息只保存异常类型，不写简历正文。

### 2.2 Celery Worker 与任务派发

- `backend/app/worker.py` 新增 Celery 任务 `screening.run_task`。
- `backend/app/services/screening_tasks.py` 在创建任务并提交后派发 Worker；幂等重试遇到 queued 任务会尝试重新派发。
- 新增 `TASK_DISPATCH_ENABLED` 配置：
  - 生产/Compose 默认 `true`；
  - `tests/conftest.py` 默认关闭，避免单元测试连接真实 Redis。
- `docker-compose.yml` 与 `.env.example` 已同步配置项。

### 2.3 WP-05 合并后兼容修复

- 学历等级统一为项目标注规范：大专=1、本科=2、硕士=3、博士=4（高中=0）。
- WP-05 支持 WP-04 传入的整数规则值。
- WP-04 的必备技能组 `G*`（`weight > 0`）纳入硬性过滤：
  - 生成 `SKILL-GROUP-{group_id}` 条件；
  - all_of 全部直接命中才 pass；
  - 有相近命中/缺证据为 unknown；
  - 明确缺失为 fail；
  - `PREF-*` 且 `weight == 0` 的加分组不参与硬性淘汰。
- 硬性条件结果不再把 JD 规则证据算作候选人证据覆盖，避免虚增证据覆盖率。
- 排序理由适配 `education_level` 英文规则类型。

### 2.4 测试与测试记录

- 新增跨模块集成测试：`backend/tests/integration/test_wp03_wp04_wp05_pipeline.py`
- 新增 Worker 测试：`backend/tests/test_screening_runner.py`
- 新增离线真实数据冒烟脚本：`scripts/evaluate/smoke_worker_pipeline.py`
- 统一测试记录：`docs/project/测试记录/测试执行总表.md`

## 3. 实际验证结果

### 3.1 WP-05 PR #18 分支独立验证

```text
All checks passed!
74 passed in 45.28s
```

### 3.2 集成与规则测试

```text
39 passed in 2.76s
```

### 3.3 Worker 定向测试

```text
3 passed in 5.53s
```

### 3.4 后端全量测试

```text
All checks passed!
115 passed in 52.59s
```

### 3.5 mypy

```text
Success: no issues found in 30 source files
```

### 3.6 真实 Docker Compose API E2E

```text
COMPOSE_E2E job=JOB-1AD36827 batch=BATCH-6E94DF0408CF task=TASK-CE2C1327E4AE status=completed results=2 evidence=15 top=CAND-FILE-EC2DD4AF4C29 eligibility=eligible score=93.0
```

Celery 日志：

```text
Task screening.run_task[8844bb4d-2adc-4362-b23c-c31903cd26f8] succeeded in 3.0689081410018844s:
{'task_code': 'TASK-CE2C1327E4AE', 'status': 'completed', 'total': 2, 'completed': 2, 'failed': 0, 'result_count': 2}
```

### 3.7 真实 20 份简历离线 Worker 冒烟

```text
WORKER_SMOKE task=TASK-B22D35D1D587 status=completed files=20 results=20 evidence_rows=233 eligibility={'eligible': 1, 'review_required': 1, 'rejected': 18}
TOP CAND-FILE-SMOKE-001 eligible score=93.0 coverage=0.82
TOP CAND-FILE-SMOKE-009 review_required score=90.67 coverage=0.64
TOP CAND-FILE-SMOKE-002 rejected score=None coverage=0.18
```

## 4. 已知限制

1. 真实 Docker Compose API E2E 已通过；浏览器 E2E 与性能采样尚未执行。
2. `weight_profile_id` 当前只冻结在任务快照中，执行器使用默认技能/经验/项目 50/30/20 权重，尚未实现按配置读取多套权重。
3. `LLM_MODE=real` 的真实 DeepSeek 网络调用仍未消费真实 Key 执行；mock 模式已验证。
4. 简历解析在筛选任务执行时进行；上传后立即异步预解析的独立任务尚未实现，但同一份 `ResumeVersion` 可被后续任务复用。
5. 失败任务的人工重试 API 尚未补充；当前可依赖幂等重试/后续运维重新投递。

## 5. 下一步

1. 采集真实 Compose 环境下的首响时间、Agent 完整响应时间、工具调用耗时和 Worker 执行耗时。
2. 推动组员完成 WP-07/WP-08、WP-09、WP-11，并用浏览器跑完整前端 E2E。
3. 如需真实模型抽取，再用测试 Key 执行一次 `LLM_MODE=real` 冒烟并追加测试记录。