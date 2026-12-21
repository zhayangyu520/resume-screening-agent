# LLM 路由并发闸门 V9→V10 对比

- 日期：2026-12-21
- 优化前基线：V9 代码 `296c05f`（报告由早期脚本生成，raw metadata `git_commit=unknown`）
- V10 实现：`ce8a965`；提交号回退修复：`88d1e3f`
- 数据集：`evaluation/routing_concurrency_cases.json`（6 个低置信路由请求）
- 目标：限制同时进入 LLM 的路由请求数量，避免突发流量压垮模型/连接池；过载时快速安全回退 `unknown`。

## 1. V10 实现

- `intent_router.py` 新增 `LLMRouterConcurrencyGate`：
  - 进程内 `BoundedSemaphore` 限制最大并发；
  - 默认 `AGENT_LLM_ROUTER_MAX_CONCURRENCY=4`；
  - 默认排队超时 `AGENT_LLM_ROUTER_QUEUE_TIMEOUT_SECONDS=1`；
  - 获取不到槽位时立即返回 `routing_source=llm_concurrency_limited`，不调用模型；
  - 正常完成/异常均通过 `finally` 释放槽位；
  - 熔断打开时不占用并发槽位，直接返回 `llm_circuit_open`。
- 路由顺序：规则 → 护栏/上下文/历史 → 语义 → 熔断检查 → 并发闸门 → LLM。
- `.env.example`、`docker-compose.yml` 与 `Settings` 已同步配置。

## 2. 并发消融结果

### 2.1 过载场景：6 个并发请求，延迟模拟 150ms

| 指标 | V9 无闸门 | V10，闸门=2，排队超时=50ms |
|---|---:|---:|
| 正确意图 | 6/6 | 2/6（4 条 `llm_concurrency_limited`） |
| 最大并发任务 | 6 | 6 |
| 最大实际 LLM 并发 | **6** | **2** |
| 分类 P50 | 150.65 ms | 50.90 ms |
| 分类 P95 | 157.12 ms | 158.18 ms |
| 吞吐 | 36.7 cases/s | 37.4 cases/s |

解释：过载时 V10 有意让超过闸门容量的 4 条请求快速回退 `unknown`，不继续把请求压给 LLM；P50 下降是因为 4 条快速失败。这个场景验证的是过载保护，不是准确率提升。

### 2.2 正常负载：2 并发、闸门=2

- 6/6 全部命中 LLM，`llm_concurrency_limited=0`；
- 最大实际 LLM 并发=2；
- P50 `150.88ms`、P95 `156.78ms`、吞吐约 `13.03 cases/s`；
- 说明正常负载下不会误伤。

### 2.3 真实 DeepSeek 并发：2 并发

| 指标 | V10 真实结果 |
|---|---:|
| 正确意图 | **6/6** |
| 模型调用 | 6 |
| 最大实际 LLM 并发 | 2 |
| Prompt Tokens | 3719 |
| Completion Tokens | 317 |
| Total Tokens | **4036** |
| `estimated_cost` | 0.0（费率未配置） |
| LLM 分类 P50 | 786.57 ms |
| LLM 分类 P95 / P99 / Max | 1465.73 ms |
| 吞吐 | 2.04 cases/s |

结论：共享客户端、并发闸门、熔断器与 Token 采集在 2 并发真实请求下工作正常，没有重复调用或串用上下文。

## 3. 自动化与回归

- 后端全量：`242 passed in 82.02s`
- V10 路由/网关定向测试：`29 passed in 3.68s`
- Ruff/Mypy：通过
- 53 条 Agent 回归：`53/53`
- 33 条困难集：`33/33`
- 5 条对象引用：`5/5`
- V4 工具可靠性故障注入：`10/10`

## 4. 口径与限制

1. 并发闸门是单进程 `BoundedSemaphore`，多 Uvicorn worker/多实例部署时需要在 Redis 或网关层做全局并发控制。
2. 过载快速回退会降低成功率但保护后端稳定性；生产环境应根据模型配额、P95 和错误率调整 `max_concurrency` 与排队超时。
3. 真实并发样本只有 6 次调用、2 并发，不代表高并发 SLA。
4. 成本费率仍为 0，`estimated_cost=0.0` 不是实际免费。
5. 熔断器仍为单进程内存状态。

## 5. 报告索引

- V9 无闸门基线：`evaluation/reports/routing_concurrency_before.*`（原始 metadata 提交号 unknown；代码版本 `296c05f`）
- V10 过载：`evaluation/reports/routing_concurrency_v10.*`
- V10 正常负载：`evaluation/reports/routing_concurrency_v10_healthy.*`
- V10 真实并发：`evaluation/reports/routing_concurrency_v10_real.*`
- 回归：`agent_regression_v10.*`、`agent_optimization_v10.*`、`agent_entity_v10.*`、`tool_resilience_v10.*`