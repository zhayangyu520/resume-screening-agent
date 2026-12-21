# LLM 路由专用预算 V8→V9 对比

- 日期：2026-12-21
- V8 实现：`9c3d2b9`、`23f7907`、`76ac1b8`
- V9 实现：`9028f00`
- 目标：把在线意图路由与简历/JD 抽取的超时预算隔离，降低最坏等待时间，并在 FastAPI 启动时同时预热路由客户端。

## 1. V9 变更

| 配置 | 抽取/全局（V8） | 路由专用（V9） |
|---|---:|---:|
| 单次请求超时 | 15s | **5s** |
| 传输重试次数 | 1 | 1 |
| 重试退避 | 0.5s | 0.3s |
| 最坏等待估算 | 约 30.5s | **约 10.3s** |
| 用途 | 简历/JD 抽取等长任务 | 在线意图路由兜底 |

实现：

- `Settings` 新增：
  - `AGENT_LLM_ROUTER_TIMEOUT_SECONDS=5`
  - `AGENT_LLM_ROUTER_MAX_RETRIES=1`
  - `AGENT_LLM_ROUTER_RETRY_BACKOFF_SECONDS=0.3`
- `get_default_llm_client()` 支持覆盖 timeout/retries/backoff，并按配置值进入独立缓存键；
- `intent_router.build_default_llm_router()` 使用路由专用预算；
- FastAPI lifespan 同时预热抽取客户端与路由客户端（只建连接池，不发付费请求）；
- 简历/JD 抽取仍使用原有 15s 预算，不受路由 5s 配置影响。

## 2. 真实 DeepSeek 结果

| 指标 | V8 真实（3 轮） | V9 真实（1 轮） |
|---|---:|---:|
| 会话通过 | 18/18 | 6/6 |
| 轮次通过 | 60/60 | 20/20 |
| 模型调用 | 9 | 3 |
| Prompt Tokens | 6627 | 2209 |
| Completion Tokens | 501 | 163 |
| Total Tokens | 7128 | 2372 |
| LLM 平均耗时 | 599.29 ms | 799.87 ms |
| LLM P50 | 500.93 ms | 560.67 ms |
| LLM P95 | 1478.41 ms | 1300.41 ms |
| LLM P99 / Max | 1478.41 ms | 1300.41 ms |
| 全量分类平均 | 90.08 ms | 120.18 ms |
| 全量分类 P95 | 523.98 ms | 560.67 ms |
| 全量分类 P99 | 1478.41 ms | 1300.41 ms |
| `estimated_cost` | 0.0（费率 0） | 0.0（费率 0） |

说明：V9 只做了 1 轮真实验证（3 次调用），用于确认路由专用预算与启动预热链路正常；V8 是 3 轮 9 次样本，二者统计样本数不同，不能直接用单轮均值判断性能升降。V9 的核心收益是把最坏等待从约 30.5s 收窄到约 10.3s，并避免在线路由继承抽取任务的 15s 超时。

## 3. 自动化与回归

- 后端全量：`241 passed in 81.11s`
- V9 网关/路由定向测试：`28 passed in 4.32s`
- Ruff/Mypy：通过
- V9 脚本化多轮：`6/6` 序列、`20/20` 轮，模型调用 0、Token 0
- V9 单轮路由：`20/20`
- 53 条 Agent 回归：`53/53`
- 33 条困难集：`33/33`
- 5 条对象引用：`5/5`
- V4 工具可靠性故障注入：`10/10`

## 4. 口径与剩余风险

1. 5s 路由超时对当前真实 P50/P95（约 0.5–1.5s）有充足余量，但 V7 曾出现 14s 长尾；若未来真实服务出现 5s 以上延迟，V9 会在最多约 10.3s 后超时回退 `unknown`，而不是无限等待。
2. 路由专用预算与抽取预算必须分别观测；配置变更需要重启服务或清理客户端缓存。
3. 当前仍为单进程熔断器；多 worker/多实例部署时需迁移 Redis 共享状态。
4. 真实评测样本仍小，V9 目标是工程边界收敛，不宣称稳定 SLA。

## 5. 报告索引

- V8 多轮真实：`evaluation/reports/agent_multiturn_v8_real.*`
- V9 多轮真实：`evaluation/reports/agent_multiturn_v9_real.*`
- V9 脚本化：`evaluation/reports/agent_multiturn_v9.*`
- V9 回归：`agent_routing_v9.*`、`agent_regression_v9.*`、`agent_optimization_v9.*`、`agent_entity_v9.*`、`tool_resilience_v9.*`